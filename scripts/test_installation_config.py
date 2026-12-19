# ruff: noqa: INP001 -- Standalone repository integration tests.
"""Verify installation keys reach real Compose and manual dotenv consumers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def compose_command() -> list[str]:
    """Use an explicit standalone binary or the installed Docker CLI plugin."""
    if binary := os.environ.get("TEST_COMPOSE_BINARY"):
        return [binary]
    if docker := shutil.which("docker"):
        return [docker, "compose"]
    pytest.skip("Docker Compose is required for actual configuration rendering")


@pytest.mark.parametrize(
    ("files", "services"),
    [
        (
            ["docker-compose.latest.yml"],
            ["ai-shifu-api", "ai-shifu-celery-worker", "ai-shifu-celery-beat"],
        ),
        (
            ["docker-compose.dev.yml"],
            [
                "ai-shifu-api-dev",
                "ai-shifu-celery-worker-dev",
                "ai-shifu-celery-beat-dev",
            ],
        ),
        (
            ["docker-compose.yml", "docker-compose.secret-key.yml"],
            ["ai-shifu-api", "ai-shifu-celery-worker", "ai-shifu-celery-beat"],
        ),
    ],
)
def test_installation_key_reaches_all_backend_containers(
    tmp_path: Path, files: list[str], services: list[str]
) -> None:
    """New installations share one persisted value across container roles."""
    command = compose_command()
    for name in files:
        shutil.copy2(ROOT / "docker" / name, tmp_path)
    config = tmp_path / ".env"
    environment = {"PATH": os.environ["PATH"]}
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/prepare_env.py"), "--output", str(config)],
        env=environment,
        capture_output=True,
        check=True,
    )
    saved = config.read_bytes()
    key_line = next(
        line for line in saved.decode().splitlines() if line.startswith("SECRET_KEY=")
    )
    generated_key = key_line.split("=", 1)[1].strip("\"'")
    assert len(generated_key) >= 43
    # A shell left over from another deployment cannot replace the saved key.
    environment["SECRET_KEY"] = "unrelated-shell-fixture-value"  # noqa: S105 -- Synthetic conflicting shell configuration.
    for name in files:
        command.extend(["-f", str(tmp_path / name)])
    command.extend(["config", "--format", "json"])
    rendered = subprocess.run(
        command,
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    model = json.loads(rendered.stdout)
    for service in services:
        assert model["services"][service]["environment"]["SECRET_KEY"] == generated_key
    # Reinstall/restart consumes the exact same complete configuration.
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/prepare_env.py"), "--output", str(config)],
        env=environment,
        capture_output=True,
        check=True,
    )
    assert config.read_bytes() == saved


def test_pinned_legacy_command_preserves_historical_effective_key(
    tmp_path: Path,
) -> None:
    """The opt-in overlay must not silently migrate existing pinned sessions."""
    command = compose_command()
    compose = tmp_path / "docker-compose.yml"
    shutil.copy2(ROOT / "docker/docker-compose.yml", compose)
    (tmp_path / ".env").write_text("SECRET_KEY=previously-ignored-fixture-key\n")
    result = subprocess.run(
        [*command, "-f", str(compose), "config", "--format", "json"],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    model = json.loads(result.stdout)
    for role in ["ai-shifu-api", "ai-shifu-celery-worker", "ai-shifu-celery-beat"]:
        # Compatibility fixture for the public value historically forced by Compose.
        assert model["services"][role]["environment"]["SECRET_KEY"] == "ai-shifu"  # noqa: S105


@pytest.mark.parametrize("content", [None, "SECRET_KEY=\n", "OTHER=value\n"])
def test_fresh_pinned_overlay_has_no_public_fallback(
    tmp_path: Path, content: str | None
) -> None:
    """Missing files fail Compose; empty/missing keys remain invalid at runtime."""
    command = compose_command()
    for name in ["docker-compose.yml", "docker-compose.secret-key.yml"]:
        shutil.copy2(ROOT / "docker" / name, tmp_path)
        command.extend(["-f", str(tmp_path / name)])
    if content is not None:
        (tmp_path / ".env").write_text(content)
    result = subprocess.run(
        [*command, "config", "--format", "json"],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=False,
    )
    if content is None:
        assert result.returncode != 0
    else:
        assert result.returncode == 0
        model = json.loads(result.stdout)
        for service in [
            "ai-shifu-api",
            "ai-shifu-celery-worker",
            "ai-shifu-celery-beat",
        ]:
            assert not model["services"][service]["environment"].get("SECRET_KEY")


def test_explicit_dollar_key_has_stable_compose_roundtrip(tmp_path: Path) -> None:
    """Printed dollar escaping must not be mistaken for a mutated key value."""
    command = compose_command()
    configuration = tmp_path / ".env"
    explicit = "fixture$literal'key"
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/prepare_env.py"),
            "--output",
            str(configuration),
        ],
        env={"PATH": os.environ["PATH"], "SECRET_KEY": explicit},
        capture_output=True,
        check=True,
    )
    compose = tmp_path / "compose.yml"
    compose.write_text(
        "services:\n  app:\n    image: example.test/fixture:unused\n    env_file: .env\n"
    )
    rendered = subprocess.run(
        [*command, "-f", str(compose), "config", "--format", "json"],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    model = json.loads(rendered.stdout)
    # Compose escapes $ in config output so reloading that output preserves it.
    assert model["services"]["app"]["environment"]["SECRET_KEY"] == explicit.replace(
        "$", "$$"
    )
    roundtrip = tmp_path / "rendered.json"
    roundtrip.write_text(rendered.stdout)
    reloaded = subprocess.run(
        [*command, "-f", str(roundtrip), "config", "--format", "json"],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    assert (
        json.loads(reloaded.stdout)["services"]["app"]["environment"]
        == model["services"]["app"]["environment"]
    )


def test_template_has_no_public_authentication_key() -> None:
    """Installing by copying the template alone cannot enable a shared key."""
    template = (ROOT / "docker/.env.example.full").read_text()
    assert '\nSECRET_KEY=""\n' in template
    assert '\nSECRET_KEY="ai-shifu"\n' not in template


@pytest.mark.parametrize(
    "filename",
    ["docker-compose.latest.yml", "docker-compose.yml"],
)
def test_migrated_ghcr_override_selects_the_serving_frontend(
    tmp_path: Path, filename: str
) -> None:
    """Migrating an existing override keeps the published image on the live key."""
    compose_file = tmp_path / filename
    shutil.copy2(ROOT / "docker" / filename, compose_file)
    (tmp_path / ".env").touch()
    override = tmp_path / "compose.ghcr.yaml"
    current_key = "ai-shifu-web"
    bundle = yaml.safe_load(compose_file.read_text())
    tag = bundle["services"][current_key]["image"].rsplit(":", 1)[1]
    image = f"ghcr.io/ai-shifu/ai-shifu-web:{tag}"
    command = [*compose_command(), "-f", filename, "-f", override.name]

    def services_for(key: str) -> dict:
        override.write_text(yaml.safe_dump({"services": {key: {"image": image}}}))
        rendered = subprocess.check_output(
            [*command, "config", "--format", "json"], cwd=tmp_path, text=True
        )
        return json.loads(rendered)["services"]

    old_key = "ai-shifu-cook-web"
    original = services_for(old_key)
    assert original[old_key]["image"] == image
    assert original[current_key]["image"] != image

    migrated = services_for(current_key)
    assert old_key not in migrated
    assert migrated[current_key]["image"] == image
    assert current_key in migrated["ai-shifu-nginx"]["depends_on"]


@pytest.mark.skipif(
    os.environ.get("TEST_COMPOSE_UPGRADE_RUNTIME") != "1",
    reason="Opt in to starting temporary Docker containers",
)
@pytest.mark.parametrize(
    ("filename", "gateway_name", "frontend", "nginx_config"),
    [
        ("docker-compose.yml", "ai-shifu-nginx", "ai-shifu-web", "nginx.conf"),
        ("docker-compose.latest.yml", "ai-shifu-nginx", "ai-shifu-web", "nginx.conf"),
        (
            "docker-compose.dev.yml",
            "ai-shifu-nginx-dev-dev",
            "ai-shifu-web-dev",
            "nginx.dev.conf",
        ),
    ],
)
def test_running_compose_upgrade(
    tmp_path: Path, filename: str, gateway_name: str, frontend: str, nginx_config: str
) -> None:
    """Recreate a running gateway and serve the frontend at a different address."""
    docker_dir = ROOT / "docker"
    services = yaml.safe_load((docker_dir / filename).read_text())["services"]
    gateway = services[gateway_name]
    api_name = next(name for name in gateway["depends_on"] if name != frontend)
    image = gateway["image"]
    current_nginx = (docker_dir / nginx_config).read_text()
    previous_frontend = frontend.replace("ai-shifu-web", "ai-shifu-cook-web", 1)

    gateway.pop("container_name", None)
    gateway["networks"] = ["upgrade"]
    gateway["ports"] = ["127.0.0.1::8080"]

    compose_file = tmp_path / "compose.json"
    command = [
        *compose_command(),
        "-p",
        f"compose-web-upgrade-{uuid4().hex[:12]}",
        "-f",
        str(compose_file),
    ]

    def compose(*args: str) -> str:
        return subprocess.check_output(
            [*command, *args], cwd=tmp_path, text=True, timeout=180
        ).strip()

    def upstream(port: int, body: str) -> dict:
        return {
            "image": image,
            "command": [
                "/bin/sh",
                "-ec",
                f"""printf 'server {{ listen {port}; return 200 "{body}"; }}\\n' """
                """> /etc/nginx/conf.d/default.conf; exec nginx -g 'daemon off;'""",
            ],
        }

    def write_stack(*, upgrade: bool) -> None:
        target = frontend if upgrade else previous_frontend
        gateway_config = {**gateway, "depends_on": [api_name, target]}
        if not upgrade:
            gateway_config.pop("labels", None)
        nginx = (
            current_nginx
            if upgrade
            else current_nginx.replace(
                f"http://{frontend}:5000", f"http://{previous_frontend}:5000"
            )
        )
        (tmp_path / nginx_config).write_text(nginx)
        web = upstream(5000, "upgraded-web" if upgrade else "legacy-web")
        web["networks"] = {
            "upgrade": {"ipv4_address": "192.0.2.20" if upgrade else "192.0.2.10"}
        }
        compose_file.write_text(
            json.dumps(
                {
                    "services": {
                        api_name: {**upstream(5800, "api"), "networks": ["upgrade"]},
                        target: web,
                        gateway_name: gateway_config,
                    },
                    "networks": {
                        "upgrade": {"ipam": {"config": [{"subnet": "192.0.2.0/24"}]}}
                    },
                }
            )
        )

    def request_login() -> str:
        address = compose("port", gateway_name, "8080")
        return subprocess.check_output(
            [
                "curl",
                "--fail",
                "--silent",
                "--show-error",
                "--retry",
                "10",
                "--retry-connrefused",
                "--retry-delay",
                "1",
                "--max-time",
                "5",
                f"http://{address}/login",
            ],
            text=True,
            timeout=70,
        )

    write_stack(upgrade=False)
    try:
        compose("up", "-d", "--wait", "--wait-timeout", "35", "--remove-orphans")
        old_gateway = compose("ps", "-q", gateway_name)
        assert old_gateway
        assert request_login() == "legacy-web"

        write_stack(upgrade=True)
        compose("up", "-d", "--wait", "--wait-timeout", "35", "--remove-orphans")
        new_gateway = compose("ps", "-q", gateway_name)
        assert new_gateway
        assert new_gateway != old_gateway
        assert request_login() == "upgraded-web"
    finally:
        compose("down", "--remove-orphans")
