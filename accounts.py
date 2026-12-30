"""Cuentas de Steam y Epic, y cómo abrir juegos con ellas.

Las de Steam son las que han iniciado sesión en este PC; AccountSwitcher, si está, añade las suyas.
Game Hub solo lee esos archivos. El cambio de cuenta lo hace siempre AccSwitch.exe.
"""
import json
import os
import re
import subprocess
import threading
import winreg
from dataclasses import dataclass, field
from pathlib import Path

import psutil

CONFIG = Path(os.environ["APPDATA"]) / "AccountSwitcher" / "config.json"
EXE = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "AccountSwitcher" / "AccSwitch.exe"
STEAM_KEY = r"Software\Valve\Steam"
# Una cuenta en loginusers.vdf. Los nombres entre comillas pueden llevar llaves
STEAM_USER = re.compile(r'"(\d+)"\s*\{((?:"(?:[^"\\]|\\.)*"|\s)*)\}')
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


def steam_users():
    """Cuentas que han iniciado sesión en Steam en este PC."""
    path = Path(steam_value("SteamPath") or "") / "config" / "loginusers.vdf"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found = []
    for steam_id, body in STEAM_USER.findall(text):
        values = {key.lower(): re.sub(r"\\(.)", r"\1", value) for key, value in
                  re.findall(r'"(\w+)"\s+"((?:[^"\\]|\\.)*)"', body)}
        login = values.get("accountname")
        if login:  # el mismo id que les da AccountSwitcher
            found.append(Account(f"steam-{steam_id}", "steam", values.get("personaname") or login,
                                 login, steam_id))
    return found


def _saved():
    """(cuentas, juegos asignados, cuentas en uso) de AccountSwitcher; vacíos si no está."""
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
        if not EXE.is_file():
            return [], {}, {}
        found = [Account(a["id"], a["launcher"].lower(), a.get("displayName") or "Cuenta",
                         a.get("login") or "", a.get("externalId") or "")
                 for a in data.get("accounts") or []]
        profiles = {f"{g['launcher']}_{g['gameId']}".lower(): g["accountId"]
                    for g in data.get("games") or []}
        active = {store.lower(): account
                  for store, account in (data.get("activeAccountIds") or {}).items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return [], {}, {}
    return found, profiles, active


def load():
    found, profiles, active = _saved()
    logins = {a.login.lower() for a in found if a.store == "steam"}
    found += [user for user in steam_users() if user.login.lower() not in logins]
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
