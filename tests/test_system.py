"""The checkup that says what this computer is and how to install what it's missing."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import programs  # noqa: E402
import system  # noqa: E402


def test_the_checkup_names_this_system_and_each_optional_program():
    check = system.checkup()
    assert check["system"] and check["family"] in ("linux", "macos", "windows")
    assert [tool["id"] for tool in check["tools"]] == ["pdftotext", "soffice"]
    for tool in check["tools"]:
        assert bool(tool["found"]) != bool(tool["install"] or tool["download"])
    assert check["missing"] == [tool["name"] for tool in check["tools"] if not tool["found"]]


def test_a_missing_program_gets_this_package_managers_install_command(monkeypatch):
    monkeypatch.setattr(system, "find", lambda name: None)
    for manager, wanted in (("apt", "sudo apt install poppler-utils"), ("brew", "brew install poppler"),
                            ("winget", "winget install oschwartz10612.Poppler"), ("pacman", "sudo pacman -S poppler")):
        monkeypatch.setattr(system, "manager", lambda manager=manager: manager)
        assert system.checkup()["tools"][0]["install"] == wanted
    monkeypatch.setattr(system, "manager", lambda: None)
    assert system.checkup()["tools"][0]["download"].startswith("https://")


def test_wsl_is_recognised_from_its_environment(monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    assert system.is_wsl()


def test_programs_are_found_beside_python_and_by_another_name(tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "python3").write_text("")
    for name in ("pdftotext", "libreoffice"):
        (folder / name).write_text("#!/bin/sh\n")
        (folder / name).chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(folder / "python3"))
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(programs, "EXTRA_FOLDERS", ())
    monkeypatch.setattr(programs, "APP_BUNDLES", {})
    assert programs.find("pdftotext") == str(folder / "pdftotext")
    assert programs.find("soffice") == str(folder / "libreoffice")
    assert programs.find("no-such-program") is None
    assert programs.program("no-such-program") == "no-such-program"
