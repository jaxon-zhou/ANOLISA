# Copyright 2026 Alibaba Cloud
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Regression tests for deeply nested ClawEval config and manifest readers."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"
SRC = REPO_ROOT / "src"
for path in (SCRIPTS, SRC):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import report_evidence  # noqa: E402
from ce_runner import _common, infra  # noqa: E402

DEEP_DEPTH = max(10000, sys.getrecursionlimit() * 2 + 100)


def _deep_json(depth: int = DEEP_DEPTH) -> bytes:
    return ('{"nested":' + "[" * depth + "]" * depth + "}").encode("utf-8")


def _deep_yaml(depth: int = DEEP_DEPTH) -> str:
    return "nested: " + "[" * depth + "]" * depth + "\n"


def _deep_list(depth: int = DEEP_DEPTH) -> list:
    value: list = []
    for _ in range(depth):
        value = [value]
    return value


def _run_script(
    script: Path, args: list[str], *, cwd: Path, home: Path
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "HOME": str(home),
        "USERPROFILE": str(home),
    }
    if os.environ.get("SYSTEMROOT"):
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )


@pytest.mark.parametrize("fix", [False, True], ids=["check", "fix"])
def test_check_openclaw_env_reports_deep_config_without_traceback(
    tmp_path: Path, fix: bool
) -> None:
    config_path = tmp_path / "openclaw.json"
    original = _deep_json()
    config_path.write_bytes(original)
    home = tmp_path / "home"
    home.mkdir()

    args = ["--config", str(config_path)] + (["--fix"] if fix else [])
    result = _run_script(SCRIPTS / "check_openclaw_env.py", args, cwd=tmp_path, home=home)

    assert "Traceback" not in result.stderr
    assert "Traceback" not in result.stdout
    assert "nested too deeply" in result.stdout
    assert config_path.read_bytes() == original
    assert sorted(path.name for path in tmp_path.iterdir()) == ["home", "openclaw.json"]
    if fix:
        assert "skipping config cleanup" in result.stdout
    else:
        assert result.returncode == 1
        assert "Config issues:" in result.stdout


def test_load_yaml_mapping_reports_deep_yaml(tmp_path: Path) -> None:
    config_path = tmp_path / "task.yaml"
    config_path.write_text(_deep_yaml(), encoding="utf-8")

    with pytest.raises(ValueError, match="nested too deeply") as raised:
        _common._load_yaml_mapping(str(config_path))

    assert str(config_path) in str(raised.value)


def test_load_config_for_update_reports_deep_json(tmp_path: Path) -> None:
    config_path = tmp_path / "openclaw.json"
    config_path.write_bytes(_deep_json())

    with pytest.raises(ValueError, match="nested too deeply") as raised:
        _common.load_config_for_update(str(config_path))

    assert str(config_path) in str(raised.value)


def test_atomic_write_config_rejects_deep_config_before_touching_files(
    tmp_path: Path,
) -> None:
    deep_config = {"nested": _deep_list()}
    missing_path = tmp_path / "missing" / "openclaw.json"

    with pytest.raises(ValueError, match="nested too deeply"):
        _common.atomic_write_config(str(missing_path), deep_config)
    assert not missing_path.parent.exists()

    existing_path = tmp_path / "openclaw.json"
    original = b'{"gateway": {"port": 18789}}\n'
    existing_path.write_bytes(original)
    with pytest.raises(ValueError, match="nested too deeply"):
        _common.atomic_write_config(str(existing_path), deep_config)

    assert existing_path.read_bytes() == original
    assert sorted(path.name for path in tmp_path.iterdir()) == ["openclaw.json"]


def test_restart_gateway_rejects_deep_config_before_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = tmp_path / "openclaw.json"
    original = _deep_json()
    config_path.write_bytes(original)
    restart = Mock()
    user_bus = Mock()
    get = Mock()
    write = Mock()
    monkeypatch.setattr(infra.subprocess, "run", restart)
    monkeypatch.setattr(infra, "_check_user_bus", user_bus)
    monkeypatch.setattr(infra.httpx, "get", get)
    monkeypatch.setattr(infra, "atomic_write_config", write)

    with pytest.raises(ValueError, match="nested too deeply") as raised:
        infra.restart_gateway(str(config_path), 18789)

    assert str(config_path) in str(raised.value)
    restart.assert_not_called()
    user_bus.assert_not_called()
    get.assert_not_called()
    write.assert_not_called()
    assert config_path.read_bytes() == original


def test_summarize_results_reports_deep_config(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(_deep_yaml(), encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()

    result = _run_script(
        SCRIPTS / "summarize_results.py",
        ["--config", str(config_path)],
        cwd=tmp_path,
        home=home,
    )

    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert f"Error reading {config_path}" in result.stderr


def test_load_task_info_reports_deep_manifest(tmp_path: Path) -> None:
    task_dir = tmp_path / "deep"
    task_dir.mkdir()
    manifest = task_dir / "task.yaml"
    manifest.write_text(_deep_yaml(), encoding="utf-8")

    with pytest.raises(ValueError, match="nested too deeply") as raised:
        report_evidence.load_task_info("deep", str(tmp_path))

    assert str(manifest) in str(raised.value)


def test_index_report_tasks_reports_deep_selected_manifest(tmp_path: Path) -> None:
    task_dir = tmp_path / "deep"
    task_dir.mkdir()
    manifest = task_dir / "task.yaml"
    manifest.write_text(_deep_yaml(), encoding="utf-8")

    with pytest.raises(ValueError, match="nested too deeply") as raised:
        report_evidence.index_report_tasks(str(tmp_path), {"deep"})

    assert str(manifest) in str(raised.value)


def test_index_report_tasks_skips_deep_unselected_manifest(tmp_path: Path) -> None:
    selected_dir = tmp_path / "keep"
    selected_dir.mkdir()
    (selected_dir / "task.yaml").write_text(
        "task_id: keep\ntask_name: Valid\n", encoding="utf-8"
    )
    deep_dir = tmp_path / "deep"
    deep_dir.mkdir()
    (deep_dir / "task.yaml").write_text(_deep_yaml(), encoding="utf-8")

    indexed = report_evidence.index_report_tasks(str(tmp_path), {"keep"})

    assert indexed["keep"]["task_id"] == "keep"
    assert indexed["keep"]["task_name"] == "Valid"
