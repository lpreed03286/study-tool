"""The Update button's check: what it reports for each answer from `claude plugin update`."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import updates  # noqa: E402


def installed(tmp_path, version="0.19.0"):
    root = tmp_path / "cache" / "study-tool" / "math-worksheet" / version
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(f'{{"name": "math-worksheet", "version": "{version}"}}')
    return root


def answering(text, code=0):
    return lambda args, **kw: subprocess.CompletedProcess(args, code, text, "")


def test_updated_latest_failed_and_not_installed(tmp_path):
    root = installed(tmp_path)
    assert updates.update(root, answering("✔ Plugin updated from 0.19.0 to 0.20.0"))["latest"] == "0.20.0"
    assert updates.update(root, answering("✔ already at the latest version (0.19.0)."))["status"] == "latest"
    assert updates.update(root, answering("boom", 1))["status"] == "failed"
    loose = tmp_path / "dev"
    (loose / ".claude-plugin").mkdir(parents=True)
    (loose / ".claude-plugin" / "plugin.json").write_text('{"name": "math-worksheet", "version": "1"}')
    assert updates.update(loose)["status"] == "manual"
