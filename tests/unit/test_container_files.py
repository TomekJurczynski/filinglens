"""What the container setup must keep true (ADR 0012); checked without Docker."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def rules(name: str) -> list[str]:
    return [line for line in read(name).splitlines() if line.strip() and not line.startswith("#")]


def test_the_build_context_is_an_allow_list_without_secrets_or_data() -> None:
    found = rules(".dockerignore")
    assert found[0] == "**"
    allowed = [rule[1:] for rule in found if rule.startswith("!")]
    assert not [a for a in allowed if a.startswith((".env", "data", "docs", ".git", "*"))]


def test_the_image_does_not_run_as_root_and_carries_no_key() -> None:
    dockerfile = read("Dockerfile")
    users = re.findall(r"^USER\s+(\S+)", dockerfile, re.MULTILINE)
    assert users and users[-1] not in {"root", "0"}
    assert "HEALTHCHECK" in dockerfile
    assert not re.search(r"API_KEY|SEC_USER_AGENT|\.env\b", dockerfile)


def test_compose_publishes_ports_on_this_machine_only() -> None:
    published = re.findall(r'^\s+- "(.+:\d+)"$', read("docker-compose.yml"), re.MULTILINE)
    assert len(published) == 2
    assert all(port.startswith("127.0.0.1:") for port in published)


def test_the_ui_container_gets_no_model_keys() -> None:
    ui = read("docker-compose.yml").split("\n  ui:\n")[1]
    assert "env_file" not in ui
    assert "GROQ_API_KEY" not in ui and "ANTHROPIC_API_KEY" not in ui


def test_the_image_scanner_is_pinned_to_a_commit_and_a_version() -> None:
    # Tags of this action were moved to malicious commits in 2026 (GHSA-69fq-xp46-6x23).
    workflow = read(".github/workflows/ci.yml")
    assert re.search(r"uses: aquasecurity/trivy-action@[0-9a-f]{40} ", workflow)
    assert re.search(r"^\s+version: v\d+\.\d+\.\d+", workflow, re.MULTILINE)
