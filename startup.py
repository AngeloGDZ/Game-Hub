"""Inicio con Windows, solo para el usuario actual (clave Run del registro)."""
import sys
import winreg
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "GameHub"


def command():
    """pythonw no abre consola; --background arranca sin mostrar la capa."""
    python = Path(sys.executable).with_name("pythonw.exe")
    return f'"{python}" "{Path(__file__).resolve().with_name("main.py")}" --background'


def enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, VALUE)[0] == command()
    except OSError:
        return False


def set_enabled(on):
    """Devuelve si el cambio quedó aplicado."""
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if on:
                winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, command())
            else:
                winreg.DeleteValue(key, VALUE)
    except FileNotFoundError:
        pass  # ya estaba desactivado
    except OSError:
        return False
    return enabled() == on
