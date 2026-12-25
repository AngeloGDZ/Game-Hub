"""Cuentas de Steam y Epic guardadas en AccountSwitcher, y cómo abrir juegos con ellas.

Game Hub solo lee su configuración. El cambio de cuenta lo hace siempre AccSwitch.exe.
"""
import json
import os
import subprocess
import threading
import winreg
from dataclasses import dataclass, field
from pathlib import Path

import psutil

CONFIG = Path(os.environ["APPDATA"]) / "AccountSwitcher" / "config.json"
EXE = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "AccountSwitcher" / "AccSwitch.exe"
STEAM_KEY = r"Software\Valve\Steam"
LAUNCHERS = {"steam": "steam.exe", "epic": "EpicGamesLauncher.exe"}


@dataclass
class Account:
    id: str
    store: str
    name: str
    login: str = field(repr=False, default="")
    steam_id: str = field(repr=False, default="")


@dataclass
class Accounts:
    all: list = field(default_factory=list)
    profiles: dict = field(default_factory=dict)  # "steam_730" -> cuenta asignada
    active: dict = field(default_factory=dict)  # tienda -> cuenta en uso

    def of(self, store):
        return [account for account in self.all if account.store == store]

    def get(self, account_id):
        return next((a for a in self.all if a.id == account_id), None)


def steam_value(name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STEAM_KEY) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def avatar(account):
    """Foto de perfil que Steam guarda en el equipo; vacía si no la tiene."""
    path = Path(steam_value("SteamPath") or "") / "config" / "avatarcache" / f"{account.steam_id}.png"
    return str(path) if account.steam_id and path.is_file() else ""


def load():
    """Sin AccountSwitcher no hay cuentas: los juegos se abren con la sesión que haya."""
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
        if not EXE.is_file():
            return Accounts()
        found = [Account(a["id"], a["launcher"].lower(), a.get("displayName") or "Cuenta",
                         a.get("login") or "", a.get("externalId") or "")
                 for a in data.get("accounts") or []]
        profiles = {f"{g['launcher']}_{g['gameId']}".lower(): g["accountId"]
                    for g in data.get("games") or []}
        active = {store.lower(): account
                  for store, account in (data.get("activeAccountIds") or {}).items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return Accounts()
    # Igual que AccSwitch: en Steam manda la sesión real, no la última que él cambió
    login = str(steam_value("AutoLoginUser") or "").lower()
    current = next((a.id for a in found if a.store == "steam" and a.login.lower() == login), None)
    if login:
        active["steam"] = current
    return Accounts(found, profiles, active)


def running_game(folders):
    """Carpeta de `folders` con un programa en marcha, o None."""
    roots = {os.path.normcase(os.path.normpath(folder)) + os.sep: folder for folder in folders}
    for process in psutil.process_iter(["exe"]):
        exe = os.path.normcase(process.info["exe"] or "")
        for root, folder in roots.items():
            if exe.startswith(root):
                return folder
    return None


def steam_game_running():
    return bool(steam_value("RunningAppID"))


def _run(*arguments):
    return subprocess.Popen([str(EXE), *arguments], cwd=EXE.parent,
                            creationflags=subprocess.CREATE_NO_WINDOW)


def launch(store, game_id, account):
    """Abre el juego; AccSwitch solo reinicia el launcher si la cuenta es otra."""
    _run("launch", f"{store}:{game_id}", "--account", account.id)


def switch(account):
    process = _run("switch", account.store, account.id)
    if account.store == "epic":  # AccSwitch no siempre encuentra Epic para volver a abrirlo
        threading.Thread(target=_reopen_epic, args=(process,), daemon=True).start()


def _reopen_epic(process):
    if process.wait() == 0 and not any(
            p.info["name"] == LAUNCHERS["epic"] for p in psutil.process_iter(["name"])):
        os.startfile("com.epicgames.launcher://")
