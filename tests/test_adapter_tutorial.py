"""The adapter tutorial's snippets run and its links point at real files.

``docs/ADAPTER_TUTORIAL.md`` promises a contributor can copy the adapter and
test snippets and get a passing test without reading internal source first.
A prose-only doc drifts the moment an API changes, so extract the two Python
blocks exactly as written and run them in a scratch directory against the
current tree (offline, stdlib only).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = REPO_ROOT / "docs" / "ADAPTER_TUTORIAL.md"


def _python_blocks() -> list[str]:
    text = TUTORIAL.read_text(encoding="utf-8")
    return re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)


def _run_snippet(tmp_path: Path, script: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(REPO_ROOT / "src"), str(tmp_path)])
    return subprocess.run(
        [sys.executable, "-m", "pytest", script, "-q", "--no-cov"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_tutorial_has_runnable_adapter_and_test_snippets(tmp_path: Path) -> None:
    blocks = _python_blocks()
    assert len(blocks) == 2, f"expected adapter + test snippets, got {len(blocks)}"

    adapter_src, test_src = blocks
    (tmp_path / "fake_host_adapter.py").write_text(adapter_src, encoding="utf-8")
    (tmp_path / "test_fake_host_adapter.py").write_text(test_src, encoding="utf-8")

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(REPO_ROOT / "src"), str(tmp_path)])
    demo = subprocess.run(
        [sys.executable, "fake_host_adapter.py"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert demo.returncode == 0, demo.stderr
    assert demo.stdout.strip() == "risks: ['loop']", demo.stdout

    result = _run_snippet(tmp_path, "test_fake_host_adapter.py")
    assert result.returncode == 0, result.stdout + result.stderr


def test_tutorial_referenced_files_and_links_exist() -> None:
    text = TUTORIAL.read_text(encoding="utf-8")
    for relative in re.findall(r"\]\(([^)#]+\.md)\)", text):
        target = (TUTORIAL.parent / relative).resolve()
        assert target.is_file(), f"broken tutorial link: {relative}"

    for path in (
        "src/snagline/adapters/raw.py",
        "tests/adapters/test_raw_adapter.py",
        "tests/test_raw_watch_teardown.py",
        "src/snagline/events.py",
        "src/snagline/monitor.py",
        "docs/ADAPTER_GUIDE.md",
        "docs/DETECTOR_GUIDE.md",
        "docs/FRAMEWORK_BRIDGES.md",
        "docs/INTEGRATION_MATRIX.md",
        "CONTRIBUTING.md",
        "README.md",
    ):
        assert (REPO_ROOT / path).is_file(), f"missing referenced file: {path}"


def test_readme_and_contributing_link_the_tutorial() -> None:
    for name in ("README.md", "CONTRIBUTING.md"):
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        assert "docs/ADAPTER_TUTORIAL.md" in text, f"{name} does not link the tutorial"
