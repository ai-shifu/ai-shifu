"""Optionally send synthetic speech through the ordinary learner upload API."""

import argparse
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

import httpx


def _synthetic_speech() -> bytes:
    with TemporaryDirectory(prefix="dictation-smoke-") as work_dir:
        wav = Path(work_dir) / "generated.wav"
        subprocess.run(
            [
                "espeak-ng",
                "-w",
                str(wav),
                "The quick brown fox jumps over the lazy dog.",
            ],
            check=True,
        )
        return subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(wav),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "pipe:1",
            ],
            check=True,
            capture_output=True,
        ).stdout


def main() -> int:
    """Require explicit opt-in and upload synthesized speech once."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Allow one paid provider invocation"
    )
    parser.add_argument(
        "--origin", required=True, help="HTTPS test origin (HTTP only on loopback)"
    )
    parser.add_argument("--course", required=True)
    parser.add_argument("--lesson", required=True)
    parser.add_argument("--anchor", required=True)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument(
        "--input", choices=["follow_up", "interaction"], default="follow_up"
    )
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to use the configured provider.")
    token = os.environ.get("DICTATION_SMOKE_LEARNER_TOKEN")
    if not token:
        parser.error(
            "Set DICTATION_SMOKE_LEARNER_TOKEN to the test learner session token."
        )
    try:
        url = httpx.URL(args.origin)
    except httpx.InvalidURL:
        parser.error("--origin must be a test deployment origin.")
    if (
        url.scheme not in {"http", "https"}
        or not url.host
        or url.raw_path != b"/"
        or "#" in args.origin
        or url.userinfo
    ):
        parser.error("--origin must be a test deployment origin.")
    if url.scheme == "http" and url.host not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("--origin requires HTTPS for remote deployments.")
    origin = str(url).rstrip("/")
    course, lesson = (quote(value, safe="") for value in (args.course, args.lesson))
    path = f"/api/learn/shifu/{course}/follow-up/{lesson}/transcription"
    try:
        response = httpx.post(
            url.copy_with(path=path),
            headers={"Origin": origin, "Token": token},
            files={"file": ("synthetic.pcm", _synthetic_speech(), "audio/pcm")},
            data={
                "anchor_element_bid": args.anchor,
                "preview_mode": str(args.preview).lower(),
                "input_kind": args.input,
            },
            timeout=45,
            follow_redirects=False,
            # Keep loopback tokens off any HTTP proxy set in the environment.
            trust_env=url.scheme == "https",
        )
        response.raise_for_status()
        payload = response.json()
        transcript = payload.get("data", {}).get("text")
        if (
            payload.get("code") != 0
            or not isinstance(transcript, str)
            or not transcript.strip()
        ):
            print("Dictation smoke did not receive usable text.")
            return 1
        if response.headers.get("Cache-Control") != "no-store":
            print("Dictation smoke did not receive the expected cache policy.")
            return 1
    except (OSError, subprocess.SubprocessError, httpx.HTTPError, ValueError):
        print("Dictation smoke could not complete.")
        return 1
    print("Dictation smoke received usable text.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
