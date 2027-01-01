"""Container packaging invariants for the sidecar (issue #1318).

Docker is not guaranteed to be available in every contributor or CI
environment, so these tests pin the static contract the Dockerfile, compose
example, and ``.dockerignore`` must keep: non-root runtime user, the
``snagline serve --host 0.0.0.0 --port 8787`` entrypoint, an explicit port, a
``GET /health`` healthcheck, no secrets baked into the image or committed in
the compose file, and a build context that excludes local secrets and bulky
directories.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = REPO_ROOT / "Dockerfile"
DOCKERIGNORE = REPO_ROOT / ".dockerignore"
COMPOSE = REPO_ROOT / "docker-compose.yml"
OPERATIONS_DOC = REPO_ROOT / "docs" / "OPERATIONS.md"

# Literal-looking secret values that must never be baked into packaging files.
_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"hooks\.slack\.com/services/"),
    re.compile(r"pagerduty.*(?:routing[_-]?key|service[_-]?key)", re.IGNORECASE),
    re.compile(r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY"),
)

# A hardcoded bearer token in a RUN/ENV/ARG line or compose environment block
# would ship a credential in the image or the committed file.
_HARDCODED_TOKEN = re.compile(
    r"(?:auth[_-]?token|password|secret)\s*[:=]\s*['\"]?(?!\$\{?)([A-Za-z0-9_\-./]{6,})",
    re.IGNORECASE,
)


def _dockerfile_lines() -> list[str]:
    text = DOCKERFILE.read_text(encoding="utf-8")
    # Join backslash continuations so instructions are checked as one unit.
    joined = re.sub(r"\\\s*\n\s*", " ", text)
    return [line.strip() for line in joined.splitlines() if line.strip()]


def _instruction(name: str) -> list[str]:
    prefix = name.upper() + " "
    return [
        line
        for line in _dockerfile_lines()
        if line.upper().startswith(prefix) and not line.startswith("#")
    ]


def _compose() -> dict:
    yaml = pytest.importorskip("yaml")
    parsed = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict), "docker-compose.yml must parse as a mapping"
    return parsed


def test_dockerfile_installs_from_repository() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY pyproject.toml" in text
    assert "COPY src ./src" in text
    installs = _instruction("RUN")
    assert any("pip install" in line and "." in line for line in installs), (
        "Dockerfile must install the package from the repository context"
    )


def test_dockerfile_serves_sidecar_on_all_interfaces_and_explicit_port() -> None:
    cmds = _instruction("CMD")
    assert len(cmds) == 1, f"expected one CMD instruction, found {cmds!r}"
    cmd = cmds[0]
    assert "snagline" in cmd
    assert "serve" in cmd
    assert "--host" in cmd and "0.0.0.0" in cmd
    assert "--port" in cmd and "8787" in cmd
    assert "EXPOSE 8787" in DOCKERFILE.read_text(encoding="utf-8")


def test_dockerfile_runs_as_non_root_user() -> None:
    users = _instruction("USER")
    assert users, "Dockerfile must declare a non-root USER"
    final_user = users[-1].split(None, 1)[1].strip()
    assert final_user not in {"root", "0", "0:0"}, (
        f"final container user must be non-root, got {final_user!r}"
    )
    assert not any(
        line.split(None, 1)[1].strip() in {"root", "0", "0:0"}
        for line in users
        if " " in line
    ), "Dockerfile must not switch back to root"
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "useradd" in text and "groupadd" in text, (
        "Dockerfile must create the dedicated non-root user"
    )


def test_dockerfile_healthcheck_targets_health_endpoint() -> None:
    checks = _instruction("HEALTHCHECK")
    assert len(checks) == 1, "Dockerfile must declare exactly one HEALTHCHECK"
    check = checks[0]
    assert "/health" in check
    assert "urllib.request" in check or "curl" in check
    assert "8787" in check


def test_no_secrets_baked_into_image_or_compose() -> None:
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    compose_text = COMPOSE.read_text(encoding="utf-8")
    for name, text in (
        ("Dockerfile", dockerfile),
        ("docker-compose.yml", compose_text),
    ):
        for pattern in _SECRET_PATTERNS:
            assert not pattern.search(text), (
                f"{name} contains a secret-looking literal: {pattern.pattern}"
            )
        assert not _HARDCODED_TOKEN.search(text), (
            f"{name} appears to hardcode a credential instead of using an env reference"
        )
    # The image must not COPY the whole context (which could pull in .env files).
    assert not re.search(r"^\s*COPY\s+\.\s+", dockerfile, re.MULTILINE)
    # Compose must read the auth token from the caller's environment, not a literal.
    compose = _compose()
    env = compose["services"]["snagline"].get("environment", {})
    if isinstance(env, dict):
        token = env.get("SNAGLINE_SERVE_AUTH_TOKEN")
        if token is not None:
            assert (
                isinstance(token, str) and token.startswith("${") and ":-" in token
            ), "compose auth token must be an env reference with an empty default"


def test_dockerignore_keeps_context_small_and_secret_free() -> None:
    patterns = [
        line.strip()
        for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    for required in (".git", "tests", "docs", ".venv", "__pycache__", ".env"):
        assert required in patterns, f".dockerignore must exclude {required!r}"
    assert "README.md" not in patterns, "README.md is required by pyproject.toml"
    assert "src" not in patterns, "src/ is required to build the package"
    assert "pyproject.toml" not in patterns, "pyproject.toml is required to build"


def test_compose_defines_minimal_sidecar_service() -> None:
    compose = _compose()
    assert "services" in compose and isinstance(compose["services"], dict)
    service = compose["services"].get("snagline")
    assert isinstance(service, dict), "compose must define a 'snagline' service"
    assert service.get("build", {}).get("context") == "."
    ports = service.get("ports", [])
    assert any(str(port).endswith("8787") for port in ports), (
        f"compose service must publish port 8787, got {ports!r}"
    )
    assert "environment" in service, "compose must show env configuration"
    healthcheck = service.get("healthcheck", {})
    check_text = " ".join(str(part) for part in healthcheck.get("test", []))
    assert "/health" in check_text and "8787" in check_text
    assert service.get("restart") in {"unless-stopped", "on-failure", "always"}


def test_operations_doc_documents_build_run_and_sample_event() -> None:
    doc = OPERATIONS_DOC.read_text(encoding="utf-8")
    assert "docker build" in doc
    assert "docker run" in doc
    assert "docker compose up" in doc
    assert "/health" in doc
    assert "POST" in doc and "/events" in doc
    assert "SNAGLINE_SERVE_AUTH_TOKEN" in doc
