"""What computer this is, and what it's missing, so a problem says how to fix it here.

Nothing here changes the computer. The page and Claude show the checkup, with the
install command for this system's own package manager.
"""
from __future__ import annotations

import os
import platform
import shutil
import ssl
import sys
from pathlib import Path

from programs import find

# What each optional program is for, and its package's name in each package manager.
TOOLS = [
    {"id": "pdftotext", "name": "Poppler", "for": "Reading PDFs in your library and checking quotes from them",
     "packages": {"brew": "poppler", "apt": "poppler-utils", "dnf": "poppler-utils", "pacman": "poppler",
                  "zypper": "poppler-tools", "nix": "poppler-utils", "winget": "oschwartz10612.Poppler",
                  "scoop": "poppler", "choco": "poppler"}},
    {"id": "soffice", "name": "LibreOffice", "for": "Reading Word and PowerPoint files in your library",
     "packages": {"brew": "--cask libreoffice", "apt": "libreoffice", "dnf": "libreoffice", "pacman": "libreoffice-fresh",
                  "zypper": "libreoffice", "nix": "libreoffice", "winget": "TheDocumentFoundation.LibreOffice",
                  "scoop": "extras/libreoffice", "choco": "libreoffice-fresh"}},
]
INSTALL = {"brew": "brew install {}", "apt": "sudo apt install {}", "dnf": "sudo dnf install {}",
           "pacman": "sudo pacman -S {}", "zypper": "sudo zypper install {}", "nix": "nix profile install nixpkgs#{}",
           "winget": "winget install {}", "scoop": "scoop install {}", "choco": "choco install {}"}
# Tried in this order, so a system's own manager comes before an add-on one.
MANAGERS = {"macos": ("brew",), "windows": ("winget", "scoop", "choco"),
            "linux": ("apt", "dnf", "pacman", "zypper", "nix", "brew")}


def _os_release() -> dict:
    try:
        lines = Path("/etc/os-release").read_text().splitlines()
    except OSError:
        return {}
    pairs = (line.split("=", 1) for line in lines if "=" in line)
    return {key: value.strip().strip('"') for key, value in pairs}


def is_wsl() -> bool:
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def family() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("win"):
        return "windows"
    return "linux"


def describe() -> str:
    kind = family()
    if kind == "macos":
        return f"macOS {platform.mac_ver()[0] or ''}".strip()
    if kind == "windows":
        return f"Windows {platform.release()}"
    name = _os_release().get("PRETTY_NAME") or "Linux"
    return f"{name} on WSL" if is_wsl() else name


def manager() -> str | None:
    if Path("/etc/NIXOS").exists():
        return "nix"
    for name in MANAGERS[family()]:
        if shutil.which(name) or find(name):
            return name
    return None


def _certificates() -> bool:
    paths = ssl.get_default_verify_paths()
    if any(path and os.path.exists(path) for path in (paths.cafile, paths.capath)):
        return True
    try:
        import certifi  # noqa: F401
        return True
    except ImportError:
        return family() == "windows"  # Windows Python reads the system's own store.


def checkup() -> dict:
    kind, using = family(), manager()
    tools = []
    for tool in TOOLS:
        path = find(tool["id"])
        package = tool["packages"].get(using or "")
        tools.append({"id": tool["id"], "name": tool["name"], "for": tool["for"], "found": path or "",
                      "install": INSTALL[using].format(package) if not path and package else "",
                      "download": "" if path or package else _download(tool["id"])})
    missing = [t for t in tools if not t["found"]]
    notes = []
    if not _certificates():
        notes.append("Python has no web certificates, so web sources can't be checked. On a Mac, run "
                     "'Install Certificates.command' in the Python folder in Applications.")
    if kind == "linux" and not is_wsl() and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        notes.append("There's no desktop here, so open the worksheet's address in a browser yourself.")
    return {"system": describe(), "family": kind, "wsl": is_wsl(), "python": platform.python_version(),
            "package_manager": using or "", "tools": tools, "missing": [t["name"] for t in missing], "notes": notes}


def _download(tool_id: str) -> str:
    return {"pdftotext": "https://poppler.freedesktop.org", "soffice": "https://www.libreoffice.org/download/"}[tool_id]
