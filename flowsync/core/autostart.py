"""Windows 开机自启动（当前用户注册表 Run 项）。"""

from __future__ import annotations

import sys
from pathlib import Path

from ..paths import is_frozen

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "FlowSync"


class AutostartError(Exception):
    pass


def build_autostart_command() -> str:
    """生成写入 Run 项的命令。打包后为 FlowSync.exe --autostart。"""
    if is_frozen():
        return f'"{sys.executable}" --autostart'
    script = Path(__file__).resolve().parents[2] / "app.py"
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    if pythonw.exists():
        python = pythonw
    return f'"{python}" "{script}" --autostart'


def _winreg():
    if sys.platform != "win32":
        raise AutostartError("开机自启动仅支持 Windows 系统")
    import winreg  # 延迟导入，便于在非 Windows 环境运行测试
    return winreg


def is_autostart_enabled() -> bool:
    try:
        winreg = _winreg()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(str(value).strip())
    except FileNotFoundError:
        return False
    except OSError:
        return False
    except AutostartError:
        return False


def current_autostart_command() -> str:
    try:
        winreg = _winreg()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, VALUE_NAME)
            return str(value)
    except Exception:
        return ""


def enable_autostart() -> None:
    try:
        winreg = _winreg()
        command = build_autostart_command()
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command)
    except AutostartError:
        raise
    except OSError as exc:
        raise AutostartError(f"写入开机启动项失败：{exc}") from exc


def disable_autostart() -> None:
    try:
        winreg = _winreg()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
    except AutostartError:
        raise
    except OSError as exc:
        raise AutostartError(f"移除开机启动项失败：{exc}") from exc
