import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("uv") is None, reason="requires uv to check the Docker lock export")
def test_docker_requirements_match_runtime_lock():
    root = Path(__file__).resolve().parents[1]
    command = [
        "uv",
        "export",
        "--offline",
        "--locked",
        "--no-dev",
        "--no-emit-project",
        "--no-header",
        "--no-annotate",
    ]
    exported = subprocess.check_output(command, cwd=root, text=True, encoding="utf-8", timeout=30)
    assert (root / "requirements-runtime.txt").read_text(encoding="utf-8") == exported
