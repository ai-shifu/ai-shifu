# ruff: noqa: INP001 -- This test is a standalone repository script.
"""Protect production image coverage while avoiding duplicate PR image builds."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow(name: str) -> dict:
    """Read the configured workflow, including YAML's Boolean-key spelling of on."""
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


@pytest.mark.parametrize(
    ("filename", "frontend", "nginx_config"),
    [
        ("docker-compose.dev.yml", "ai-shifu-web-dev", "nginx.dev.conf"),
        ("docker-compose.runtime-harness.yml", "ai-shifu-web-dev", "nginx.dev.conf"),
        ("docker-compose.latest.yml", "ai-shifu-web", "nginx.conf"),
        ("docker-compose.yml", "ai-shifu-web", "nginx.conf"),
    ],
)
def test_nginx_frontend_upstreams_match_the_compose_service(
    filename: str, frontend: str, nginx_config: str
) -> None:
    """Keep all active frontend proxy destinations aligned with Compose."""
    docker = ROOT / "docker"
    services = yaml.safe_load((docker / filename).read_text())["services"]
    assert frontend in services

    mount = f"./{nginx_config}:/etc/nginx/nginx.conf"
    gateway = next(
        service
        for service in services.values()
        if any(volume.startswith(mount) for volume in service.get("volumes", []))
    )
    assert frontend in gateway["depends_on"]
    if filename != "docker-compose.runtime-harness.yml":
        # A changed bind-mounted config alone does not recreate a running gateway.
        assert gateway["labels"]["ai-shifu.forwarded-host"] == "site-host"

    upstreams = re.findall(
        r"^\s*proxy_pass http://([^;]+);",
        (docker / nginx_config).read_text(),
        re.MULTILINE,
    )
    assert {upstream for upstream in upstreams if upstream.endswith(":5000")} == {
        f"{frontend}:5000"
    }


@pytest.mark.parametrize("filename", ["nginx.conf", "nginx.dev.conf"])
def test_nginx_replaces_forwarded_host_on_all_proxy_routes(filename: str) -> None:
    """Both checkout and frontend discovery must receive the same public site."""
    config = (ROOT / "docker" / filename).read_text()
    locations = re.findall(r"(?m)^\s*location\s+([^{}]+?)\s*\{([^{}]*)\}", config)
    proxies = {path: body for path, body in locations if "proxy_pass" in body}
    assert {"/", "/api/config", "/api/"} <= proxies.keys()
    assert len(proxies) == config.count("proxy_pass ")
    for path, body in proxies.items():
        headers = re.findall(r"(?m)^\s*proxy_set_header\s+(\S+)\s+([^;]+);", body)
        for header, expected in (
            ("host", "$host"),
            ("x-forwarded-host", "$host"),
            ("forwarded", '""'),
        ):
            assert [v for k, v in headers if k.lower() == header] == [expected], path


@pytest.mark.parametrize(
    ("filename", "job_name"),
    [
        ("build-docker-image.yml", "build"),
        ("runtime-harness.yml", "runtime-harness"),
    ],
)
def test_frontend_build_revision_uses_checked_out_source_before_all_builds(
    tmp_path: Path,
    filename: str,
    job_name: str,
) -> None:
    """A workflow event SHA must not replace the source revision copied into images."""
    steps = workflow(filename)["jobs"][job_name]["steps"]
    generators = [
        step for step in steps if step.get("name") == "Record frontend build revision"
    ]
    assert len(generators) == 1
    generator = generators[0]
    checkout_index = next(
        index
        for index, step in enumerate(steps)
        if step.get("uses", "").startswith("actions/checkout@")
    )
    build_indices = [
        index
        for index, step in enumerate(steps)
        if step.get("uses", "").startswith(
            ("docker/build-push-action@", "docker/bake-action@")
        )
    ]
    assert build_indices
    assert checkout_index < steps.index(generator) < min(build_indices)
    if filename == "build-docker-image.yml":
        assert generator["if"] == "inputs.service == 'web'"

    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Build metadata test",
            "-c",
            "user.email=build-metadata@example.test",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--allow-empty",
            "--quiet",
            "-m",
            "fixture",
        ],
        cwd=tmp_path,
        check=True,
    )
    source_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True
    ).strip()
    app_directory = tmp_path / "src/web"
    app_directory.mkdir(parents=True)
    marker = app_directory / ".app-build-sha"
    marker.write_text("stale revision\n")
    subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", generator["run"]],
        cwd=tmp_path,
        env={**os.environ, "GITHUB_SHA": "f" * 40},
        check=True,
    )

    assert marker.read_text().strip() == source_sha
    assert source_sha != "f" * 40


def test_frontend_build_marker_is_git_ignored_but_available_to_docker() -> None:
    """Local metadata is excluded from commits, while both Docker contexts keep it."""
    marker = "src/web/.app-build-sha"
    ignored = subprocess.run(
        ["git", "check-ignore", marker],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert ignored.stdout.strip() == marker
    for ignore_file, relative_marker in [
        (ROOT / ".dockerignore", marker),
        (ROOT / "src/web/.dockerignore", ".app-build-sha"),
    ]:
        for line in ignore_file.read_text().splitlines():
            pattern = line.strip()
            if pattern and not pattern.startswith(("#", "!")):
                assert not path_matches(pattern, relative_marker)


def dev_metadata_fixture(
    tmp_path: Path, *, with_git: bool
) -> tuple[Path, Path, dict[str, str], list[str]]:
    """Create a checkout or source archive with a recording Docker executable."""
    checkout = tmp_path / "checkout with spaces"
    (checkout / "docker").mkdir(parents=True)
    (checkout / "src/web").mkdir(parents=True)
    (checkout / "scripts").mkdir()
    shutil.copy2(ROOT / "docker/dev_in_docker.sh", checkout / "docker")
    shutil.copy2(ROOT / "scripts/prepare_env.py", checkout / "scripts")
    shutil.copy2(ROOT / "docker/.env.example.full", checkout / "docker")
    subprocess.run(
        [sys.executable, str(checkout / "scripts/prepare_env.py")],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        check=True,
    )
    commits = []
    if with_git:
        subprocess.run(["git", "init", "--quiet", str(checkout)], check=True)
        for message in ["initial fixture", "current fixture"]:
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Build metadata test",
                    "-c",
                    "user.email=build-metadata@example.test",
                    "-c",
                    "commit.gpgsign=false",
                    "commit",
                    "--allow-empty",
                    "--quiet",
                    "-m",
                    message,
                ],
                cwd=checkout,
                check=True,
            )
            commits.append(
                subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=checkout, text=True
                ).strip()
            )

    bin_directory = tmp_path / "bin"
    bin_directory.mkdir()
    docker_log = tmp_path / "docker-calls.jsonl"
    docker = bin_directory / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        "import json, os, pathlib, sys\n"
        "marker = pathlib.Path(os.environ['TEST_DEV_MARKER'])\n"
        "configuration = marker.parents[2] / 'docker/.env'\n"
        "if configuration.is_file():\n"
        "    assert 'SECRET_KEY=\\\"\\\"' not in configuration.read_text().splitlines()\n"
        "call = {'args': sys.argv[1:], "
        "'marker': marker.read_text().strip() if marker.is_file() else None}\n"
        "with open(os.environ['TEST_DEV_DOCKER_LOG'], 'a') as output:\n"
        "    output.write(json.dumps(call) + '\\n')\n"
    )
    docker.chmod(0o755)
    environment = {
        **os.environ,
        "PATH": f"{bin_directory}{os.pathsep}{os.environ['PATH']}",
        "TEST_DEV_MARKER": str(checkout / "src/web/.app-build-sha"),
        "TEST_DEV_DOCKER_LOG": str(docker_log),
    }
    environment.pop("SECRET_KEY", None)
    return checkout, docker_log, environment, commits


def test_dev_startup_never_recreates_missing_saved_configuration(
    tmp_path: Path,
) -> None:
    """A lost configuration must not be mistaken for a fresh installation."""
    checkout, docker_log, environment, _ = dev_metadata_fixture(
        tmp_path, with_git=False
    )
    configuration = checkout / "docker/.env"
    configuration.unlink()
    result = subprocess.run(
        ["bash", str(checkout / "docker/dev_in_docker.sh")],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "restore the original configuration" in result.stderr
    assert not configuration.exists()
    assert not docker_log.exists()


def test_dev_script_preserves_existing_interpolated_configuration(
    tmp_path: Path,
) -> None:
    """Provisioning must not reject working dotenv contracts on dev upgrades."""
    checkout, _, environment, _ = dev_metadata_fixture(tmp_path, with_git=False)
    configuration = checkout / "docker/.env"
    original = "DEPLOY_KEY=existing-fixture-value\nSECRET_KEY=${DEPLOY_KEY}\n"
    configuration.write_text(original)
    subprocess.run(
        ["bash", str(checkout / "docker/dev_in_docker.sh")],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        check=True,
    )
    assert configuration.read_text() == original


@pytest.mark.parametrize("with_git", [True, False])
@pytest.mark.parametrize("stale_marker", [True, False])
def test_docker_dev_script_prepares_revision_before_web_build(
    tmp_path: Path, *, with_git: bool, stale_marker: bool
) -> None:
    """Fresh and stale dev images receive HEAD; archives cannot reuse stale metadata."""
    checkout, docker_log, environment, commits = dev_metadata_fixture(
        tmp_path, with_git=with_git
    )
    marker = checkout / "src/web/.app-build-sha"
    previous_sha = commits[0] if commits else "a" * 40
    if stale_marker:
        marker.write_text(previous_sha)

    subprocess.run(
        ["bash", str(checkout / "docker/dev_in_docker.sh")],
        cwd=tmp_path,
        env=environment,
        check=True,
    )

    calls = [json.loads(line) for line in docker_log.read_text().splitlines()]
    assert [call["args"][0] for call in calls] == ["build", "build", "compose"]
    assert calls[0]["marker"] == (previous_sha if stale_marker else None)
    assert "ai-shifu-api-dev" in calls[0]["args"]
    assert "ai-shifu-web-dev" in calls[1]["args"]
    assert Path(calls[1]["args"][1]).resolve() == checkout / "src/web"
    assert calls[2]["args"][-1] == "up"
    expected_sha = commits[-1] if commits else None
    assert calls[1]["marker"] == expected_sha
    assert calls[2]["marker"] == expected_sha
    assert marker.is_file() is with_git


@pytest.mark.parametrize("with_git", [True, False])
def test_docker_dev_script_stops_when_marker_cannot_be_written_or_removed(
    tmp_path: Path, *, with_git: bool
) -> None:
    """A failed metadata update cannot continue into a build with stale source data."""
    checkout, docker_log, environment, _ = dev_metadata_fixture(
        tmp_path, with_git=with_git
    )
    (checkout / "src/web/.app-build-sha").mkdir()

    result = subprocess.run(
        ["bash", str(checkout / "docker/dev_in_docker.sh")],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    calls = [json.loads(line) for line in docker_log.read_text().splitlines()]
    assert len(calls) == 1
    assert "ai-shifu-api-dev" in calls[0]["args"]


@pytest.mark.parametrize("readme", ["README.md", "README_ZH-CN.md"])
@pytest.mark.parametrize("with_git", [True, False])
def test_documented_direct_dev_compose_prepares_marker_and_rebuilds(
    tmp_path: Path, readme: str, *, with_git: bool
) -> None:
    """Execute both README entry points with checkout and archive fixtures."""
    checkout, docker_log, environment, commits = dev_metadata_fixture(
        tmp_path, with_git=with_git
    )
    (checkout / "src/web/.app-build-sha").write_text("stale revision\n")
    blocks = re.findall(r"```bash\n(.*?)```", (ROOT / readme).read_text(), re.DOTALL)
    commands = next(
        block
        for block in blocks
        if ".app-build-sha" in block and "docker-compose.dev.yml" in block
    )
    subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", commands],
        cwd=checkout / "docker",
        env=environment,
        check=True,
    )

    calls = [json.loads(line) for line in docker_log.read_text().splitlines()]
    assert len(calls) == 1
    assert calls[0]["args"] == [
        "compose",
        "-f",
        "docker-compose.dev.yml",
        "up",
        "--build",
        "-d",
    ]
    assert calls[0]["marker"] == (commits[-1] if commits else None)


def path_matches(pattern: str, filename: str) -> bool:
    """Match the *, ** and ? path globs used by these GitHub workflow filters."""
    expression = ""
    index = 0
    while index < len(pattern):
        if pattern[index : index + 3] == "**/":
            expression += "(?:.*/)?"
            index += 3
        elif pattern[index : index + 2] == "**":
            expression += ".*"
            index += 2
        elif pattern[index] == "*":
            expression += "[^/]*"
            index += 1
        elif pattern[index] == "?":
            expression += "[^/]"
            index += 1
        else:
            expression += re.escape(pattern[index])
            index += 1
    return re.fullmatch(expression, filename) is not None


def triggers(name: str, filename: str) -> bool:
    """Apply ordered positive and negative filters to one changed PR path."""
    configured = workflow(name)
    events = configured.get("on", configured.get(True))
    included = False
    for pattern in events["pull_request"]["paths"]:
        if path_matches(pattern.removeprefix("!"), filename):
            included = not pattern.startswith("!")
    return included


@pytest.mark.parametrize(
    "filename",
    [
        "src/api/prompts/ask.md",
        "src/web/src/components/legals/EnAgreement.mdx",
        "src/i18n/en-US/common/core.json",
        "src/api/flaskr/service/shifu/route.py",
        "src/web/src/components/shifu-setting/ShifuSetting.tsx",
    ],
)
def test_application_changes_keep_production_coverage_without_arm64(
    filename: str,
) -> None:
    """Prompts, compiled Markdown and shared translations keep the runtime gate."""
    assert (ROOT / filename).is_file()
    assert triggers("runtime-harness.yml", filename)
    assert not triggers("docker-build-check.yml", filename)


@pytest.mark.parametrize(
    "filename",
    [
        "src/api/Dockerfile",
        "src/api/requirements.txt",
        "src/web/Dockerfile",
        "src/web/package.json",
        "src/web/package-lock.json",
        "src/web/scripts/check-production-dependencies.mjs",
        ".dockerignore",
        ".github/workflows/build-docker-image.yml",
        ".github/actions/docker-image-metadata/action.yml",
    ],
)
def test_packaging_inputs_receive_both_architecture_gates(filename: str) -> None:
    """Changes that can break packaging retain AMD64 runtime and ARM64 checks."""
    assert (ROOT / filename).is_file()
    assert triggers("runtime-harness.yml", filename)
    assert triggers("docker-build-check.yml", filename)


@pytest.mark.parametrize(
    "filename",
    [
        "src/api/tests/service/test_sample.py",
        "src/web/src/components/__tests__/sample.tsx",
        "src/web/src/components/sample.test.tsx",
        "docs/design-docs/sample.md",
    ],
)
def test_non_runtime_files_do_not_start_production_builds(filename: str) -> None:
    """Unit-test-only or external documentation changes do not create image jobs."""
    assert not triggers("runtime-harness.yml", filename)
    assert not triggers("docker-build-check.yml", filename)


def test_browser_harness_changes_still_run_runtime_checks() -> None:
    """Changes to the consuming browser tests must verify the production stack."""
    assert triggers("runtime-harness.yml", "src/web/e2e/fast-value.spec.ts")
    assert not triggers("docker-build-check.yml", "src/web/e2e/fast-value.spec.ts")


def test_runtime_build_smoke_and_browser_use_same_production_images() -> None:
    """The browser stack reuses the loaded images whose default startup was checked."""
    runtime = workflow("runtime-harness.yml")["jobs"]["runtime-harness"]
    steps = runtime["steps"]
    compose = yaml.safe_load(
        (ROOT / "docker/docker-compose.runtime-harness.yml").read_text()
    )["services"]
    builds = [
        step for step in steps if step.get("uses", "").startswith("docker/bake-action@")
    ]
    assert len(builds) == 1
    build = builds[0]["with"]
    assert build["load"] is True
    targets = build["targets"].split(",")
    assert set(targets) == {"ai-shifu-api-dev", "ai-shifu-web-dev"}

    commands = [
        shlex.split(line)
        for step in steps
        for line in step.get("run", "").replace("\\\n", " ").splitlines()
        if "check_docker_image.py smoke" in line
    ]
    assert len(commands) == 2
    for service, target in [
        ("api", "ai-shifu-api-dev"),
        ("web", "ai-shifu-web-dev"),
    ]:
        final_image = compose[target]
        assert final_image["build"] == {
            "context": "..",
            "dockerfile": f"src/{service}/Dockerfile",
        }
        assert not final_image.get("volumes"), (
            "Source mounts would replace the tested image contents"
        )
        invocation = next(
            command
            for command in commands
            if command[command.index("smoke") + 1] == service
        )
        smoke_arguments = invocation[invocation.index("smoke") + 1 :]
        assert smoke_arguments[:3] == [service, final_image["image"], "linux/amd64"]
        assert "--record" in smoke_arguments
        # Bake's CLI override uses singular "platform", unlike the JSON field.
        assert f"{target}.platform=linux/amd64" in build["set"]
        assert f"scope=ai-shifu-{service}-amd64" in build["set"]
    assert compose["ai-shifu-web-dev"]["environment"]["I18N_ROOT"] == "/app/i18n"
    assert str(compose["ai-shifu-web-dev"]["environment"]["PORT"]) == "5000"

    build_index = steps.index(builds[0])
    smoke_indices = [
        index
        for index, step in enumerate(steps)
        if "check_docker_image.py smoke" in step.get("run", "")
    ]
    starts = [
        (index, step["run"].replace("\\\n", " "))
        for index, step in enumerate(steps)
        if re.search(
            r"docker compose .*\bup\b", step.get("run", "").replace("\\\n", " ")
        )
    ]
    assert len(starts) == 1
    start_index, command = starts[0]
    assert build_index < min(smoke_indices) <= max(smoke_indices) < start_index
    assert "--no-build" in command
    assert "--pull never" in command
    assert not any("docker compose build" in step.get("run", "") for step in steps)

    loaded_images = {compose[target]["image"] for target in targets}
    # Test sidecars may reuse an image already built and loaded for an app target.
    local_services = {
        service
        for service, configuration in compose.items()
        if configuration.get("image") in loaded_images
    }
    infrastructure = set(compose) - local_services
    pulled = set()
    for step in steps[:start_index]:
        for line in step.get("run", "").replace("\\\n", " ").splitlines():
            if re.search(r"docker compose .*\bpull\b", line):
                arguments = shlex.split(line)
                pulled.update(arguments[arguments.index("pull") + 1 :])
    assert infrastructure <= pulled, (
        "A fresh runner needs infrastructure images before --pull never"
    )
    assert not pulled & local_services, (
        "Pulling app images would replace the production smoke artifacts"
    )


def test_runtime_pr_validation_never_receives_publication_permissions() -> None:
    """Fork PR runtime validation only loads local images and never logs in."""
    runtime = workflow("runtime-harness.yml")
    assert runtime["permissions"] == {"contents": "read"}
    for job in runtime["jobs"].values():
        assert "permissions" not in job
        assert "secrets" not in job
        for step in job["steps"]:
            assert not step.get("uses", "").startswith("docker/login-action@")
            assert "secrets." not in str(step)
            if step.get("uses", "").startswith("docker/bake-action@"):
                assert not step["with"].get("push", False)


def test_runtime_and_native_builds_share_pinned_buildkit() -> None:
    """Layer reuse must not depend on two different BuildKit image versions."""
    options = []
    for filename in ["runtime-harness.yml", "build-docker-image.yml"]:
        setup = next(
            step
            for job in workflow(filename)["jobs"].values()
            for step in job.get("steps", [])
            if step.get("uses", "").startswith("docker/setup-buildx-action@")
        )
        options.append(setup["with"]["driver-opts"])
    assert options[0] == options[1]
    assert re.fullmatch(r"image=moby/buildkit:v\d+\.\d+\.\d+", options[0])


def test_pr_native_matrix_is_selected_and_excludes_amd64() -> None:
    """The PR packaging caller adds only the selected services' missing architecture."""
    jobs = workflow("docker-build-check.yml")["jobs"]
    selection = jobs["select-platforms"]
    native = jobs["native-build"]
    assert {"run", "matrix"} <= set(selection["outputs"])
    assert "select-platforms" in native["needs"]
    assert "needs.select-platforms.outputs.run" in native["if"]
    assert "needs.select-platforms.outputs.matrix" in str(native["strategy"]["matrix"])
    architectures = native["with"]["architectures"]
    branches = re.fullmatch(
        r"\$\{\{ github.event_name == 'pull_request' && '(.*?)' \|\| '(.*?)' }}",
        architectures,
    )
    assert branches is not None
    assert json.loads(branches[1]) == ["arm64"]
    assert json.loads(branches[2]) == ["amd64", "arm64"]


@pytest.mark.parametrize(
    ("filename", "job_name"),
    [
        ("build-latest.yml", "build-latest"),
        ("build-on-release.yml", "build-docker"),
        ("docker-build-check.yml", "candidate-build"),
    ],
)
def test_publication_callers_keep_default_both_native_architectures(
    filename: str,
    job_name: str,
) -> None:
    """Latest, release and candidate publication continue to validate both platforms."""
    reusable = workflow("build-docker-image.yml")
    events = reusable.get("on", reusable.get(True))
    assert json.loads(
        events["workflow_call"]["inputs"]["architectures"]["default"]
    ) == ["amd64", "arm64"]
    assert "inputs.architectures" in str(
        reusable["jobs"]["build"]["strategy"]["matrix"]
    )
    caller = workflow(filename)["jobs"][job_name]
    assert caller["uses"] == "./.github/workflows/build-docker-image.yml"
    assert "architectures" not in caller["with"]
