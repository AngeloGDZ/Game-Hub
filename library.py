"""Juegos de todas las bibliotecas, leídos de archivos locales y sin conexión.

GOG Galaxy aporta las bibliotecas que tenga conectadas; lo instalado sale de cada launcher.
Los archivos de otros programas solo se leen.
"""
import json
import os
import re
import sqlite3
import subprocess
import winreg
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import accounts as switcher

STORES = {"steam": "Steam", "epic": "Epic", "gog": "GOG", "amazon": "Amazon", "ea": "EA",
          "ubisoft": "Ubisoft", "riot": "Riot"}
GALAXY_NAMES = {"origin": "ea", "uplay": "ubisoft"}  # Galaxy usa los nombres antiguos
NOT_GAMES = {"228980"}  # Steamworks Common Redistributables
STEAM_COVERS = ("library_600x900.jpg", "library_capsule.jpg")
STEAM_ID_BASE = 76561197960265728
PROGRAM_DATA = Path(os.environ["PROGRAMDATA"])
GALAXY = PROGRAM_DATA / "GOG.com" / "Galaxy"
EPIC_INSTALLED = PROGRAM_DATA / "Epic" / "UnrealEngineLauncher" / "LauncherInstalled.dat"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"


@dataclass
class Copy:
    """Un juego en una tienda."""
    store: str
    id: str
    title: str = ""
    folder: str = ""  # vacía si no está instalado
    galaxy_key: str = ""
    cover: str = ""
    minutes: int = 0
    played: float = 0  # última vez, en segundos desde 1970
    owners: dict = field(default_factory=dict)  # cuenta -> minutos jugados
    command: list = field(default_factory=list)
    related: tuple = ()

    @property
    def key(self):
        return f"{self.store}_{self.id}".lower()

    @property
    def installed(self):
        return bool(self.folder)

    def open(self):
        """Juega, o muestra su ficha si no está instalado. Con la sesión que haya."""
        if self.command:
            subprocess.Popen(self.command)
        elif self.store == "steam":
            os.startfile(f"steam://rungameid/{self.id}" if self.installed
                         else f"steam://nav/games/details/{self.id}")
        elif self.store == "epic" and self.installed:
            os.startfile(f"com.epicgames.launcher://apps/{self.id}?action=launch&silent=true")
        else:
            os.startfile(f"goggalaxy://openGameView/{self.galaxy_key}")


@dataclass
class Game:
    """El mismo juego en todas las tiendas donde está."""
    copies: list

    def __post_init__(self):
        order = list(STORES)
        self.copies.sort(key=lambda c: (not c.installed, order.index(c.store), len(c.title)))
        self.title = self.copies[0].title
        self.cover = next((c.cover for c in self.copies if c.cover), "")
        self.installed = self.copies[0].installed
        self.minutes = sum(c.minutes for c in self.copies)
        self.played = max(c.played for c in self.copies)
        self.search = simplify(self.title)
        self.genres = self.themes = self.developers = self.publishers = ()
        self.year = self.score = 0

    def describe(self, facts):
        """Añade lo que Galaxy sabe del juego, en cualquiera de sus tiendas."""
        found = [facts[key] for c in self.copies
                 for key in (c.galaxy_key.lower(), c.key, *map(str.lower, c.related)) if key in facts]

        def first(name):
            return next((fact[name] for fact in found if fact.get(name)), None)
        for name in ("genres", "themes", "developers", "publishers"):
            setattr(self, name, tuple(first(name) or ()))
        self.score = first("criticsScore") or 0
        released = first("releaseDate")
        if released:  # puede ser anterior a 1970
            self.year = (datetime(1970, 1, 1) + timedelta(seconds=released)).year


def simplify(title):
    return re.sub(r"[^\w]|_", "", title.lower().replace("™", "").replace("®", ""))


def _read(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def parse_vdf(text):
    """Formato de texto de Valve. Las claves quedan en minúsculas."""
    root = {}
    stack, key = [root], None
    for word, brace in re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text):
        if brace == "{":
            child = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif key is None:
            key = word.lower()
        else:
            stack[-1][key] = word.replace("\\\\", "\\")
            key = None
    return root


def _number(text):
    return int(text) if str(text).isdigit() else 0


def _subkeys(root, path):
    try:
        with winreg.OpenKey(root, path) as key:
            names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return
    for name in names:
        try:
            with winreg.OpenKey(root, f"{path}\\{name}") as key:
                yield name, dict(winreg.EnumValue(key, i)[:2]
                                 for i in range(winreg.QueryInfoKey(key)[1]))
        except OSError:
            continue


# --- GOG Galaxy ---
def read_galaxy(query):
    """Resultado de `query(base de datos)`, o None si Galaxy no está o no se puede leer."""
    path = (GALAXY / "storage" / "galaxy-2.0.db").as_posix()
    if not os.path.isfile(path):
        return None
    for mode in ("mode=ro", "mode=ro&immutable=1"):  # la segunda, si Galaxy está cerrado
        try:
            database = sqlite3.connect(f"file:{path}?{mode}", uri=True, timeout=2)
            try:
                return query(database)
            finally:
                database.close()
        except sqlite3.Error:
            continue
    return None


def _query_galaxy(database):
    def query(text):
        return database.execute(text).fetchall()

    hidden = {key for key, in query(
        "SELECT releaseKey FROM ReleaseProperties WHERE isDlc = 1 OR isVisibleInLibrary = 0 "
        "UNION SELECT releaseKey FROM UserReleaseProperties WHERE isHidden = 1")}
    owned = {key for key, in query("SELECT releaseKey FROM LibraryReleases")}
    pieces = {}
    for key, kind, value in query(
            "SELECT p.releaseKey, t.type, p.value FROM GamePieces p "
            "JOIN GamePieceTypes t ON t.id = p.gamePieceTypeId "
            "WHERE t.type IN ('title', 'allGameReleases', 'meta')"):
        pieces.setdefault(key, {})[kind] = json.loads(value)
    minutes = dict(query("SELECT releaseKey, max(minutesInGame) FROM GameTimes GROUP BY 1"))
    played = dict(query("SELECT gameReleaseKey, max(lastPlayedDate) FROM LastPlayedDates GROUP BY 1"))
    installed = dict(query("SELECT productId, installationPath FROM InstalledBaseProducts"))
    return owned, hidden, pieces, minutes, played, installed


def _timestamp(text):
    try:
        return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0


def _galaxy_covers():
    covers = {}
    for path in (GALAXY / "webcache").glob("*/*/*/*_glx_vertical_cover.webp"):
        covers.setdefault(f"{path.parent.parent.name}_{path.parent.name}".lower(), str(path))
    return covers


def _galaxy():
    """(juegos por clave, títulos de Steam conocidos, género y demás datos por clave)"""
    rows = read_galaxy(_query_galaxy)
    if rows is None:
        return {}, {}, {}
    owned, hidden, pieces, minutes, played, installed = rows
    covers = _galaxy_covers()
    client = str(_galaxy_client() or "")
    copies, titles = {}, {}
    for key, piece in pieces.items():
        title = (piece.get("title") or {}).get("title")
        platform, _, game_id = key.partition("_")
        if title and platform == "steam":
            titles[game_id] = title, covers.get(key.lower(), "")
        store = GALAXY_NAMES.get(platform, platform)
        if key not in owned or not title or store not in STORES:
            continue
        folder = str(installed.get(_number(game_id), "")) if store == "gog" else ""
        if key in hidden and not folder:
            continue
        copy = Copy(store, game_id, title, folder, key, covers.get(key.lower(), ""),
                    minutes.get(key) or 0, _timestamp(played.get(key)),
                    related=tuple((piece.get("allGameReleases") or {}).get("releases") or ()))
        if folder and client:
            copy.command = [client, "/command=runGame", f"/gameId={game_id}", f"/path={folder}"]
        copies[copy.key] = copy
    facts = {key.lower(): piece["meta"] for key, piece in pieces.items() if piece.get("meta")}
    return copies, titles, facts


def _galaxy_client():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\WOW6432Node\GOG.com\GalaxyClient\paths") as key:
            path = Path(winreg.QueryValueEx(key, "client")[0]) / "GalaxyClient.exe"
            return path if path.is_file() else None
    except OSError:
        return None


# --- Steam ---
def _steam_cover(steam, appid):
    folder = steam / "appcache" / "librarycache" / appid
    for name in STEAM_COVERS:
        for match in (folder / name, *folder.glob(f"*/{name}")):
            if match.is_file():
                return str(match)
    return ""


def _add_steam(copies, titles, known):
    path = switcher.steam_value("SteamPath")
    if not path:
        return
    steam = Path(path)
    accounts = {a.steam_id: a for a in known.of("steam")}
    folders = parse_vdf(_read(steam / "steamapps" / "libraryfolders.vdf")).get("libraryfolders", {})
    libraries = {os.path.normcase(os.path.normpath(p)): Path(p) for p in [
        str(steam), *(f["path"] for f in folders.values() if isinstance(f, dict) and "path" in f)]}
    for library in libraries.values():
        for manifest in (library / "steamapps").glob("appmanifest_*.acf"):
            app = parse_vdf(_read(manifest)).get("appstate", {})
            appid, name = app.get("appid"), app.get("name")
            if not appid or not name or appid in NOT_GAMES:
                continue
            copy = copies.setdefault(f"steam_{appid}", Copy("steam", appid, name))
            copy.folder = str(library / "steamapps" / "common" / app.get("installdir", ""))
            copy.cover = _steam_cover(steam, appid) or copy.cover
            if app.get("lastowner") in accounts:
                copy.owners.setdefault(accounts[app["lastowner"]].id, 0)

    played = {}
    for steam_id, account in accounts.items():
        user = steam / "userdata" / str(_number(steam_id) - STEAM_ID_BASE)
        node = parse_vdf(_read(user / "config" / "localconfig.vdf"))
        for name in ("userlocalconfigstore", "software", "valve", "steam", "apps"):
            node = node.get(name, {}) if isinstance(node, dict) else {}
        played[account.id] = {
            appid: (_number(app.get("playtime")), _number(app.get("lastplayed")))
            for appid, app in node.items()
            if isinstance(app, dict) and ("playtime" in app or "lastplayed" in app)}

    # Galaxy solo conecta una cuenta de Steam: la que más juegos tenga en común
    from_galaxy = {c.id for c in copies.values() if c.store == "steam" and c.galaxy_key}
    connected = max(played, key=lambda a: len(from_galaxy & played[a].keys()), default=None)
    if connected and from_galaxy & played[connected].keys():
        for appid in from_galaxy:
            copies[f"steam_{appid}"].owners.setdefault(connected, 0)
            copies[f"steam_{appid}"].minutes = 0  # se suma abajo, por cuenta

    for account_id, apps in played.items():
        for appid, (minutes, last) in apps.items():
            key = f"steam_{appid}"
            if key not in copies:
                if appid not in titles or appid in NOT_GAMES:
                    continue
                title, cover = titles[appid]
                copies[key] = Copy("steam", appid, title,
                                   cover=_steam_cover(steam, appid) or cover)
            copy = copies[key]
            copy.owners[account_id] = minutes
            copy.minutes = sum(copy.owners.values())
            copy.played = max(copy.played, last)


# --- Resto de launchers ---
def _add_epic(copies):
    try:
        entries = json.loads(_read(EPIC_INSTALLED) or "{}").get("InstallationList") or []
    except ValueError:
        return
    main = {}  # los complementos comparten carpeta con su juego
    for entry in entries:
        folder, name = entry.get("InstallLocation"), entry.get("AppName")
        if not folder or not name or not os.path.isdir(folder):
            continue
        known = f"epic_{name}".lower() in copies
        if known or folder not in main:
            main[folder] = name
    for folder, name in main.items():
        copy = copies.setdefault(
            f"epic_{name}".lower(), Copy("epic", name, os.path.basename(folder)))
        copy.id, copy.folder = name, folder


def _add_ubisoft(copies):
    for game_id, values in _subkeys(winreg.HKEY_LOCAL_MACHINE,
                                    r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"):
        folder = str(values.get("InstallDir") or "").rstrip("/\\")
        if os.path.isdir(folder):
            copy = copies.setdefault(f"ubisoft_{game_id}", Copy(
                "ubisoft", game_id, os.path.basename(folder)))
            copy.folder = folder
            copy.command = ["explorer.exe", f"uplay://launch/{game_id}/0"]


def _add_riot(copies):
    for name, values in _subkeys(winreg.HKEY_CURRENT_USER, UNINSTALL):
        match = re.fullmatch(r"Riot Game (.+)\.(\w+)", name)
        client = re.match(r'"([^"]+RiotClientServices\.exe)"', str(values.get("UninstallString")))
        folder = str(values.get("InstallLocation") or "")
        if match and client and os.path.isdir(folder):
            product, line = match.groups()
            copy = Copy("riot", f"{product}.{line}", values.get("DisplayName") or product, folder,
                        command=[client[1], f"--launch-product={product}",
                                 f"--launch-patchline={line}"])
            copies[copy.key] = copy


def _merge(copies):
    """Junta las copias de un mismo juego: las que Galaxy relaciona o tienen igual título."""
    parent = {key: key for key in copies}

    def find(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    by_title = {}
    for key, copy in copies.items():
        name = simplify(copy.title)
        same = [by_title.setdefault(name, key)] if name else []
        for other in same + [release.lower() for release in copy.related]:
            platform, _, rest = other.partition("_")
            other = f"{GALAXY_NAMES.get(platform, platform)}_{rest}"
            if other in parent:
                parent[find(other)] = find(key)
    groups = {}
    for key, copy in copies.items():
        groups.setdefault(find(key), []).append(copy)
    return [Game(group) for group in groups.values()]


def scan(known):
    """Lista de juegos. Tarda unas décimas: conviene llamarla desde otro hilo."""
    copies, titles, facts = _galaxy()
    _add_steam(copies, titles, known)
    _add_epic(copies)
    _add_ubisoft(copies)
    _add_riot(copies)
    games = _merge(copies)
    for game in games:
        game.describe(facts)
    return games
