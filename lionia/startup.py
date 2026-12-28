"""Windows startup registration helper for Lionia (HKCU Run key)."""

from __future__ import annotations

import sys
from pathlib import Path

_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_VALUE_NAME = "Lionia"


def _startup_command() -> str:
    """Return the quoted command line used to launch Lionia at Windows sign-in."""
    root = Path(__file__).resolve().parent.parent
    exe_path = root / "Lionia.exe"
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    if exe_path.exists():
        return f'"{exe_path.resolve()}"'
    main_py = root / "main.py"
    return f'"{Path(sys.executable).resolve()}" "{main_py.resolve()}"'


def is_windows_startup_enabled() -> bool:
    """Return True if Lionia is registered to launch on Windows startup."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_READ
        ) as key:
            val, _ = winreg.QueryValueEx(key, _APP_VALUE_NAME)
            return bool(val)
    except OSError:
        return False


def set_windows_startup(enabled: bool) -> bool:
    """Enable or disable automatic launch on Windows user sign-in."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(
                    key, _APP_VALUE_NAME, 0, winreg.REG_SZ, _startup_command()
                )
            else:
                try:
                    winreg.DeleteValue(key, _APP_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
