"""Objetos de Warframe: nombres en español e inglés, y cómo encontrarlos en la wiki.

Los nombres salen de las listas públicas de Digital Extremes. No se lee nada del juego.
"""
import json
import lzma
import re
import threading
import time
import unicodedata
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from urllib.parse import quote_plus

import config

INDEX = "https://origin.warframe.com/PublicExport/index_{}.txt.lzma"
MANIFEST = "http://content.warframe.com/PublicExport/Manifest/"  # no responde por https
WIKI = "https://wiki.warframe.com/w/Special:Search?go=Go&search="
CHECK_EVERY = 24 * 3600
MOST_LINES = 8  # de cada recorte
FORMAT = 1  # cambiarlo descarta la lista guardada

# Lista -> tipo que se muestra. Con nombres repetidos gana la primera.
KINDS = {
    "ExportWarframes": "Warframe", "ExportUpgrades": "Mod", "ExportWeapons": "Arma",
    "ExportRailjackWeapons": "Arma de Railjack", "ExportSentinels": "Compañero",
    "ExportRelicArcane": "Arcano", "ExportAvionics": "Mod de Railjack",
    "ExportAbilities": "Habilidad", "ExportFocusUpgrades": "Enfoque", "ExportGear": "Equipo",
    "ExportDrones": "Dron", "ExportKeys": "Llave o misión", "ExportResources": "Recurso u objeto",
    "ExportCustoms": "Cosmético",
}
FILES = ("ExportWarframes", "ExportUpgrades", "ExportWeapons", "ExportSentinels",
         "ExportRelicArcane", "ExportGear", "ExportDrones", "ExportKeys", "ExportResources",
         "ExportCustoms")


def fold(text):
    """Minúsculas, sin acentos ni signos, con las palabras separadas por un espacio."""
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", plain))


@dataclass(eq=False)
class Item:
    name: str  # en español
    english: str
    kind: str
    keys: tuple = field(init=False)

    def __post_init__(self):
        self.keys = tuple(dict.fromkeys((fold(self.name), fold(self.english))))

    @property
    def url(self):
        return wiki_link(self.english)


def wiki_link(text):
    """Abre la página con ese nombre o, si no existe, los resultados de la búsqueda."""
    return WIKI + quote_plus(text)


# --- Descarga ---
def _get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "GameHub/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def _index(language):
    raw = _get(INDEX.format(language))
    # Trae bytes sobrantes que el lector normal rechaza: se interpreta la cabecera
    # aquí y se lee solo el tamaño que indica
    rest, lc = divmod(raw[0], 9)
    pb, lp = divmod(rest, 5)
    size = int.from_bytes(raw[5:13], "little")
    stream = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[
        {"id": lzma.FILTER_LZMA1, "dict_size": int.from_bytes(raw[1:5], "little"),
         "lc": lc, "lp": lp, "pb": pb}])
    text = stream.decompress(raw[13:], max_length=size).decode("utf-8")
    return [line for line in text.split() if line.split("_")[0] in FILES]


def _entries(data):
    """(lista, identificador, nombre) de cada objeto de un archivo."""
    for kind, items in data.items():
        for item in items if kind in KINDS else ():
            if not isinstance(item, dict):
                continue
            yield kind, item.get("uniqueName") or item.get("abilityUniqueName"), \
                item.get("name") or item.get("abilityName")
            for ability in item.get("abilities") or ():
                yield "ExportAbilities", ability.get("abilityUniqueName"), \
                    ability.get("abilityName")


def _clean(name):
    return " ".join(re.sub(r"<[^>]*>", "", name or "").split())


def _download(names):
    with ThreadPoolExecutor(6) as pool:
        files = list(pool.map(
            lambda name: json.loads(_get(MANIFEST + name).decode("utf-8"), strict=False), names))
    spanish, english = {}, []
    for name, data in zip(names, files):
        if name.split("!")[0].endswith("_es.json"):
            spanish.update({key: title for _, key, title in _entries(data)})
        else:
            english += _entries(data)
    order = {kind: i for i, kind in enumerate(KINDS)}
    found = {}
    for kind, key, title in sorted(english, key=lambda entry: order[entry[0]]):
        title = _clean(title)
        local = _clean(spanish.get(key)) or title
        label = KINDS[kind]
        if kind == "ExportRelicArcane" and title.endswith(" Relic"):
            title, label = title.removesuffix(" Relic"), "Reliquia"
        internal = re.fullmatch(r"/\S*|\S*[a-z][A-Z]\S*[a-z][A-Z]\S*", title)  # sin traducir
        if internal or not fold(title):
            continue
        found.setdefault((fold(local), fold(title)), (local, title, label))
    return list(found.values())


# --- Búsqueda ---
def _grams(text):
    text = f" {text} "
    return {text[i:i + 3] for i in range(len(text) - 2)}


class Catalogue:
    """Lista guardada en el PC. `load` descarga, así que va en otro hilo."""

    def __init__(self, path=None):
        self.path = path or config.PATH.parent / "warframe.json"
        self.items = []
        self._grams = {}
        self._lock = threading.Lock()
        self._checked = 0

    def load(self):
        """False si no hay ninguna lista que usar."""
        with self._lock:
            if self.items and time.time() - self._checked < CHECK_EVERY:
                return True
            saved = self._read()
            if saved and not self.items:
                self._use(saved["items"])
            if not saved or not 0 <= time.time() - saved["checked"] < CHECK_EVERY:
                self._update(saved)
            else:
                self._checked = saved["checked"]
            return bool(self.items)

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data["format"] == FORMAT and data["items"] and data["checked"] >= 0:
                return data
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _update(self, saved):
        try:
            names = _index("es") + _index("en")
            items = saved["items"] if saved and saved["names"] == names else _download(names)
            if not items:
                return
        except (OSError, ValueError, KeyError, IndexError, AttributeError, lzma.LZMAError):
            return  # sin conexión: vale la guardada y se reintenta otro día
        if not saved or items is not saved["items"]:
            self._use(items)
        self._checked = time.time()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(
                {"format": FORMAT, "checked": self._checked, "names": names, "items": items},
                ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass  # se volverá a descargar

    def _use(self, rows):
        items = [Item(*row) for row in rows]
        grams = defaultdict(list)
        for item in items:
            for key in item.keys:
                for gram in _grams(key):
                    grams[gram].append((item, key))
        self._grams = dict(grams)
        self.items = items

    def search(self, text, limit=40):
        """Lo que se va escribiendo, en español o inglés; tolera erratas si no hay nada exacto."""
        text = fold(text)
        if not text:
            return []
        words, found = text.split(), []
        for order, item in enumerate(self.items):
            best = min((self._rank(key, text, words) for key in item.keys))
            if best < 9:
                found.append((best, len(item.name), order, item))
        found.sort(key=lambda entry: entry[:3])
        return [entry[3] for entry in found[:limit]] or \
            [item for score, item in self._similar(text) if score >= .6][:8]

    @staticmethod
    def _rank(key, text, words):
        if key == text:
            return 0
        if key.startswith(text):
            return 1
        if f" {text}" in key:
            return 2
        if all(f" {word}" in f" {key}" for word in words):
            return 3
        return 4 if len(text) > 2 and text in key else 9

    def _similar(self, text, limit=30):
        """[(parecido de 0 a 1, objeto)], de mayor a menor."""
        shared = Counter()
        grams = _grams(text)
        for gram in grams:
            shared.update(self._grams.get(gram, ()))
        # Se compara a fondo solo lo que más partes comparte
        close = sorted(shared, key=lambda e: -shared[e] / (len(grams) + len(e[1])))[:limit]
        best = {}
        for item, key in close:
            score = SequenceMatcher(None, text, key, autojunk=False).ratio()
            best[item] = max(score, best.get(item, 0))
        return sorted(((score, item) for item, score in best.items()), key=lambda e: -e[0])

    def recognise(self, readings, limit=8):
        """Objetos que nombra un texto leído de la pantalla: [(parecido, objeto)].

        `readings`: varias lecturas de lo mismo, cada una como lista de líneas. El nombre
        puede ocupar varias líneas o ir entre otras palabras (cantidad, rango…).
        """
        best = {}
        for piece in self._pieces(readings):
            for score, item in self._similar(piece, 6):
                if score < .72:
                    break
                # Entre los que más se parecen, el que explica más texto
                weight = score + min(len(piece), 40) / 100
                if weight > best.get(item, (0,))[0]:
                    best[item] = weight, score
        ranked = sorted(best.items(), key=lambda entry: -entry[1][0])
        return [(score, item) for item, (_, score) in ranked[:limit]]

    @staticmethod
    def _pieces(readings):
        """Grupos de palabras seguidas que podrían ser un nombre."""
        found = {}
        for lines in readings:
            lines = [line.split() for line in map(fold, lines) if line][:MOST_LINES]
            for first in range(len(lines)):
                for last in range(first + 1, min(first + 4, len(lines) + 1)):
                    words = sum(lines[first:last], [])
                    if last > first + 1 and len(words) > 10:
                        break  # un párrafo, no un nombre partido
                    words = words[:16]
                    for start in range(len(words)):
                        for end in range(start + 1, min(start + 8, len(words)) + 1):
                            piece = " ".join(words[start:end])
                            if len(piece) > 2 and not piece.isdigit():
                                found[piece] = None
        return found


def is_clear(matches):
    """¿Hay un único candidato evidente?"""
    if not matches:
        return False
    best, top = matches[0]
    if best < (.92 if max(map(len, top.keys)) > 8 else 1):  # los cortos se confunden más
        return False
    # Un nombre contenido en el otro no compite: «Ash» dentro de «Ash Prime»
    return all(score < best - .03 or any(
        key != longer and f" {key} " in f" {longer} " for key in item.keys for longer in top.keys)
        for score, item in matches[1:])
