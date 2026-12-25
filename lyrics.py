"""Letras de LRCLIB (lrclib.net), guardadas en %APPDATA%\\GameHub\\lyrics.

Solo se envían a ese servicio el título, el artista y la duración de la canción.
"""
import hashlib
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field

import config

API = "https://lrclib.net/api/"
TIMEOUT = 15
MAX_DRIFT = 3  # segundos de diferencia de duración para fiarse de los tiempos
RETRY_MISSING = 7 * 24 * 3600
RETRY_ERROR = 30

_STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
_NOISE = re.compile(
    r"\s*[\(\[][^\)\]]*\b(official|oficial|video|audio|lyrics?|letra|visuali[sz]er|remaster(?:ed)?"
    r"|hd|4k|feat\.?|ft\.?)\b[^\)\]]*[\)\]]", re.IGNORECASE)


@dataclass
class Lyrics:
    synced: list = field(default_factory=list)  # [[segundos, texto]]
    plain: list = field(default_factory=list)
    instrumental: bool = False
    offset: float = 0.0  # ajuste manual; positivo adelanta la letra
    checked: float = 0.0

    @property
    def found(self):
        return bool(self.synced or self.plain or self.instrumental)


def parse_lrc(text):
    lines = []
    for row in (text or "").splitlines():
        stamps = _STAMP.findall(row)
        content = _STAMP.sub("", row).strip()
        for minutes, seconds in stamps:
            lines.append([int(minutes) * 60 + float(seconds.replace(":", ".")), content])
    return sorted(lines, key=lambda line: line[0])


def clean_title(title):
    return _NOISE.sub("", title).strip() or title


def _plain_key(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in text if c.isalnum())


def _same(a, b):
    a, b = _plain_key(a), _plain_key(b)
    return bool(a and b) and (a in b or b in a)


def _request(endpoint, **params):
    """JSON de la respuesta, o None si no existe. Otros fallos lanzan OSError o ValueError."""
    request = urllib.request.Request(
        API + endpoint + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": "GameHub/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def _attempts(track):
    """Combinaciones (título, artista) que probar, de más a menos exacta."""
    title = clean_title(track.title)
    pairs = [(title, track.artist)]
    first = re.split(r",| & | x | feat\.? | y ", track.artist, maxsplit=1)[0].strip()
    pairs.append((title, first))
    if " - " in title:  # videos subidos como «Artista - Título»
        artist, name = title.split(" - ", 1)
        pairs.append((name.strip(), artist.strip()))
    return [pair for pair in dict.fromkeys(pairs) if all(pair)]


def choose(candidates, title, artist, duration):
    """Mejor coincidencia. Si la duración no cuadra, los tiempos no sirven: solo texto."""
    matches = [c for c in candidates
               if _same(c.get("trackName") or "", title) and _same(c.get("artistName") or "", artist)]
    matches.sort(key=lambda c: abs((c.get("duration") or 0) - duration))
    for item in matches:
        if abs((item.get("duration") or 0) - duration) <= MAX_DRIFT:
            synced = parse_lrc(item.get("syncedLyrics"))
            if synced:
                return Lyrics(synced=synced)
    for item in matches:
        if item.get("plainLyrics"):
            return Lyrics(plain=item["plainLyrics"].splitlines())
    if matches and matches[0].get("instrumental"):
        return Lyrics(instrumental=True)
    return Lyrics()


def search(track):
    best = Lyrics()
    for title, artist in _attempts(track):
        exact = _request("get", track_name=title, artist_name=artist, duration=track.duration)
        found = choose([exact] if exact else [], title, artist, track.duration)
        if not found.synced:
            others = _request("search", track_name=title, artist_name=artist) or []
            wider = choose(others, title, artist, track.duration)
            found = wider if wider.synced or not found.found else found
        if found.synced:
            return found
        if not best.found:
            best = found
    return best


class LyricsStore:
    """Busca sin bloquear la interfaz: `get` devuelve lo que haya y pide lo que falte."""

    def __init__(self):
        self.folder = config.PATH.parent / "lyrics"
        self._memory = {}
        self._pending = set()
        self._errors = {}

    def _path(self, track):
        key = f"{track.title}\n{track.artist}\n{track.duration}"
        return self.folder / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")

    def get(self, track):
        """(letra o None, error)."""
        if track in self._memory:
            return self._memory[track], False
        if track in self._pending:
            return None, False
        if time.monotonic() - self._errors.get(track, -RETRY_ERROR) < RETRY_ERROR:
            return None, True
        saved = self._load(track)
        if saved and (saved.found or time.time() - saved.checked < RETRY_MISSING):
            self._memory[track] = saved
            return saved, False
        self._pending.add(track)
        threading.Thread(target=self._fetch, args=(track,), daemon=True).start()
        return None, False

    def _fetch(self, track):
        try:
            lyrics = search(track)
            lyrics.checked = time.time()
            self._memory[track] = lyrics
            self.save(track)
        except (OSError, ValueError):  # sin red o respuesta no válida: se reintenta
            self._errors[track] = time.monotonic()
        finally:
            self._pending.discard(track)

    def _load(self, track):
        try:
            return Lyrics(**json.loads(self._path(track).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None

    def save(self, track):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._path(track).write_text(
                json.dumps(asdict(self._memory[track]), ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass  # sin caché solo hay que volver a buscarla
