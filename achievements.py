"""Logros por juego y cuenta, leídos de los archivos de Steam y de GOG Galaxy, sin conexión.

Steam guarda qué logros tiene cada juego (esquema) y lo que lleva cada cuenta.
Galaxy aporta los de GOG y EA, y qué porcentaje de jugadores tiene cada logro.
"""
import json
import struct
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

import accounts as switcher
import config
import library

LANGUAGES = ("spanish", "latam", "english")
GALAXY_LANGUAGES = {17: 0, 18: 1, 16: 2}  # español, español de América, inglés


@dataclass
class Achievement:
    name: str
    english: str  # para buscar guías: casi todas usan el nombre en inglés
    description: str = ""
    done: bool = False
    rarity: float | None = None  # % de jugadores que lo tienen
    value: float = 0
    target: float = 0  # 0 si no lleva contador


@dataclass
class Progress:
    """Logros de un juego en una cuenta."""
    store: str
    id: str
    title: str
    done: int = 0
    total: int = 0
    account: object = None
    cover: str = ""
    search: str = field(init=False)

    def __post_init__(self):
        self.search = library.simplify(self.title)

    @property
    def key(self):
        return f"{self.store}_{self.id}".lower()

    @property
    def missing(self):
        return self.total - self.done

    @property
    def percent(self):
        """Entero, sin llegar a 100 si falta alguno ni a 0 si ya hay alguno."""
        if not self.done:
            return 0
        return max(1, self.done * 100 // self.total)


# --- Archivos de Steam ---
def parse_binary(data):
    """Formato binario de Valve. Las claves quedan en minúsculas."""
    position = 0

    def text():
        nonlocal position
        end = data.index(0, position)
        value = data[position:end].decode("utf-8", "replace")
        position = end + 1
        return value

    def number(kind, size):
        nonlocal position
        value, = struct.unpack_from(kind, data, position)
        position += size
        return value

    def node():
        nonlocal position
        result = {}
        while position < len(data):
            kind = data[position]
            position += 1
            if kind == 8:
                break
            key = text().lower()
            if kind == 0:
                result[key] = node()
            elif kind == 1:
                result[key] = text()
            elif kind in (2, 4, 6):
                result[key] = number("<i", 4)
            elif kind == 3:
                result[key] = number("<f", 4)
            elif kind in (7, 10):
                result[key] = number("<Q", 8)
            else:
                raise ValueError(f"tipo desconocido: {kind}")
        return result

    return node()


def _read(path):
    """Contenido de la primera entrada del archivo, o {}."""
    try:
        root = parse_binary(path.read_bytes())
    except (OSError, ValueError, struct.error):
        return {}
    first = next(iter(root.values()), {})
    return first if isinstance(first, dict) else {}


def _modified(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


def _stats_folder():
    return Path(switcher.steam_value("SteamPath") or "") / "appcache" / "stats"


def _user_file(app, account):
    user = int(account.steam_id) - library.STEAM_ID_BASE
    return _stats_folder() / f"UserGameStats_{user}_{app}.bin"


def _groups(schema):
    """(estadística, {bit: logro}) de cada grupo de logros."""
    for key, stat in (schema.get("stats") or {}).items():
        if isinstance(stat, dict) and isinstance(stat.get("bits"), dict) and stat["bits"]:
            yield key, stat["bits"]


def _bits(stats, key):
    value = stats.get(key)
    value = value.get("data", 0) if isinstance(value, dict) else 0
    return value if isinstance(value, int) else 0


class Schemas:
    """Nombre y máscaras de logros de cada juego. Leer todos los esquemas tarda unos segundos,
    así que el resumen se guarda y solo se releen los que cambian."""

    def __init__(self):
        self.path = config.PATH.parent / "achievements.json"
        try:
            self.known = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.known = {}
        self._changed = False

    def get(self, app):
        path = _stats_folder() / f"UserGameStatsSchema_{app}.bin"
        modified = _modified(path)
        entry = self.known.get(app)
        if not entry or entry["modified"] != modified:
            schema = _read(path)
            masks = {key: sum(1 << int(bit) for bit in bits) for key, bits in _groups(schema)}
            entry = {"modified": modified, "name": str(schema.get("gamename") or ""),
                     "masks": masks}
            self.known[app] = entry
            self._changed = True
            time.sleep(.001)  # deja respirar a la interfaz
        return entry

    def save(self):
        if self._changed:
            self._changed = False
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(self.known), encoding="utf-8")
            except OSError:
                pass


def steam_progress(schemas, app, account, copy=None):
    """Progreso en un juego de Steam, o None si no tiene logros."""
    schema = schemas.get(app)
    title = copy.title if copy else schema["name"]
    if not schema["masks"] or not title:
        return None
    stats = _read(_user_file(app, account))
    done = sum((_bits(stats, key) & mask).bit_count() for key, mask in schema["masks"].items())
    return Progress("steam", app, title, done,
                    sum(mask.bit_count() for mask in schema["masks"].values()),
                    account, copy.cover if copy else "")


def _steam(schemas, known, copies):
    accounts = {int(a.steam_id) - library.STEAM_ID_BASE: a
                for a in known.of("steam") if a.steam_id.isdigit()}
    for path in _stats_folder().glob("UserGameStats_*_*.bin"):
        _, user, app = path.stem.split("_")
        account = accounts.get(int(user)) if user.isdigit() else None
        if account is None:
            continue
        copy = copies.get(f"steam_{app}")
        progress = steam_progress(schemas, app, account, copy)
        # Steam también guarda juegos que nunca se abrieron
        if progress and (progress.done or (copy and copy.owners.get(account.id))):
            yield progress


# --- GOG Galaxy ---
def _galaxy(copies):
    rows = library.read_galaxy(lambda database: database.execute(
        "SELECT gameReleaseKey, sum(isUnlocked), count(*) FROM UserAchievements "
        "WHERE gameReleaseKey NOT LIKE 'steam%' GROUP BY 1").fetchall()) or []
    by_key = {copy.galaxy_key: copy for copy in copies.values() if copy.galaxy_key}
    for key, done, total in rows:
        copy = by_key.get(key)
        if copy and (done or copy.minutes):
            yield Progress(copy.store, copy.id, copy.title, done, total, None, copy.cover)


def _galaxy_details(key):
    def query(database):
        names = {}
        for api, name, description, language in database.execute(
                "SELECT apikey, name, description, languageId FROM LocalizedAchievements "
                "WHERE gameReleaseKey = ?", (key,)):
            if language in GALAXY_LANGUAGES:
                names.setdefault(api, {})[GALAXY_LANGUAGES[language]] = name, description or ""
        rows = database.execute(
            "SELECT a.apikey, a.rarity, u.isUnlocked FROM Achievements a "
            "JOIN UserAchievements u USING (gameReleaseKey, apikey) WHERE gameReleaseKey = ?",
            (key,)).fetchall()
        return names, rows

    found = library.read_galaxy(query)
    if not found:
        return []
    names, rows = found
    result = []
    for api, rarity, done in rows:
        languages = names.get(api) or {2: (api, "")}
        name, description = languages[min(languages)]
        result.append(Achievement(name, languages[max(languages)][0], description,
                                  bool(done), rarity))
    return result


# --- Uso ---
def by_copy(games):
    return {copy.key: copy for game in games for copy in game.copies}


def nearest_first(progress):
    return -progress.done / progress.total, progress.missing, progress.title.lower()


def scan(schemas, known, games):
    """Progreso de todos los juegos, del más cercano al 100 % al más lejano."""
    copies = by_copy(games)
    found = [*_steam(schemas, known, copies), *_galaxy(copies)]
    schemas.save()
    return sorted(found, key=nearest_first)


def _localized(value):
    """(texto en español si lo hay, texto en inglés)"""
    if not isinstance(value, dict):
        return str(value or ""), str(value or "")
    texts = [value[language] for language in LANGUAGES if value.get(language)]
    return (texts[0], value.get("english") or texts[0]) if texts else ("", "")


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def details(progress, galaxy_key=""):
    """Todos los logros de un juego: primero los que faltan, del más común al más raro."""
    if progress.store == "steam" and progress.account:
        result = _steam_details(progress)
    else:
        result = _galaxy_details(galaxy_key or progress.key)
    return sorted(result, key=lambda a: (a.done, -(a.rarity or 0)))


def _steam_rarities(progress):
    """Lo que Steam muestra en su biblioteca; no incluye todos los logros."""
    user = int(progress.account.steam_id) - library.STEAM_ID_BASE
    path = (Path(switcher.steam_value("SteamPath") or "") / "userdata" / str(user) / "config"
            / "librarycache" / f"{progress.id}.json")
    try:
        data = dict(json.loads(path.read_text(encoding="utf-8")))["achievements"]["data"]
        return {entry["strID"]: entry["flAchieved"] for part in data.values()
                if isinstance(part, list) for entry in part if entry.get("flAchieved")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _steam_details(progress):
    schema = _read(_stats_folder() / f"UserGameStatsSchema_{progress.id}.bin")
    stats = _read(_user_file(progress.id, progress.account))
    rarities = _steam_rarities(progress)
    rarities.update(library.read_galaxy(lambda database: database.execute(
        "SELECT apikey, rarity FROM Achievements WHERE gameReleaseKey = ?",
        (f"steam_{progress.id}",)).fetchall()) or ())
    counters = {str(stat.get("name")): key for key, stat in (schema.get("stats") or {}).items()
                if isinstance(stat, dict)}
    result = []
    for key, bits in _groups(schema):
        unlocked = _bits(stats, key)
        for bit, entry in bits.items():
            display = entry.get("display") or {}
            name, english = _localized(display.get("name"))
            api = str(entry.get("name") or "")
            counter = entry.get("progress") or {}
            target = _number(counter.get("max_val"))
            stat = stats.get(counters.get(str((counter.get("value") or {}).get("operand1"))))
            value = _number(stat.get("data")) if target and isinstance(stat, dict) else 0
            result.append(Achievement(
                name or api, english or api, _localized(display.get("desc"))[0],
                bool(unlocked >> int(bit) & 1),
                rarities.get(api), value, target))
    return result


def modified(progress):
    """Cambia cuando Steam anota un logro o un avance de esa cuenta."""
    if progress.store == "steam" and progress.account:
        return _modified(_user_file(progress.id, progress.account))
    return 0


def _plain(text):
    """Sin símbolos de marca, que estorban al buscar."""
    return "".join(c for c in text if unicodedata.category(c) != "So").strip()


def assistant_link(progress, achievement=None):
    """Modo IA de Google (Gemini), con la pregunta ya hecha."""
    game = _plain(progress.title)
    if achievement:
        name = _plain(achievement.name)
        if achievement.english != achievement.name:
            name += f" ({_plain(achievement.english)})"
        question = f'Cómo conseguir el logro "{name}" del juego {game}.'
        if achievement.description:
            question += f" Descripción: {achievement.description}"
    else:
        question = f"Guía para conseguir todos los logros del juego {game}"
    return f"https://www.google.com/search?udm=50&hl=es&q={quote_plus(question)}"


def guide_links(progress, achievement=None):
    """(nombre, dirección) de cada sitio donde buscar una guía."""
    game = _plain(progress.title)
    if achievement:
        query = quote_plus(f'{game} "{_plain(achievement.english)}" achievement guide')
    else:
        query = quote_plus(f"{game} guía logros 100%")
    links = [("Buscar en Google", f"https://www.google.com/search?q={query}"),
             ("Buscar en YouTube", f"https://www.youtube.com/results?search_query={query}")]
    if progress.store == "steam":
        links.append(("Guías de logros en Steam",
                      f"https://steamcommunity.com/app/{progress.id}/guides/"
                      "?browsefilter=trend&requiredtags%5B%5D=Achievements"))
    return links
