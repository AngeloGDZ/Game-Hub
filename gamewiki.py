"""Wiki de cada juego: encontrar la suya y buscar páginas en ella.

La dirección sale de Wikidata o de probar el nombre del juego en wiki.gg y Fandom. Las que se
encuentran se guardan en %APPDATA%\\GameHub\\wikis.json.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from difflib import SequenceMatcher
from urllib.parse import quote, quote_plus, urlencode, urlsplit

import config
from warframe import fold

WIKIDATA = "https://www.wikidata.org/w/api.php"
TIMEOUT = 8
KEEP, RETRY = 60 * 24 * 3600, 3 * 24 * 3600  # segundos: si se encontró, y si no
FEWEST = 40  # páginas mínimas para no tomar por buena una wiki abandonada
OFFICIAL, FANDOM_ID, WIKIGG_ID, STEAM_ID = "P12203", "P6262", "P11994", "P1733"
EDITIONS = re.compile(
    r"\b(game of the year|goty|definitive|ultimate|complete|enhanced|remastered|deluxe|special|"
    r"anniversary|legendary|gold|standard|director s cut|directors cut)\b( edition)?|\bedition\b")
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError)


def _get(url, **params):
    request = urllib.request.Request(url + ("?" + urlencode(params) if params else ""),
                                     headers={"User-Agent": "GameHub/1.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read(), response.url


def _json(url, **params):
    data, final = _get(url, **params, format="json")
    return json.loads(data), final


@dataclass(eq=False)
class Page:
    name: str
    url: str
    kind: str = "Página de la wiki"

    @property
    def english(self):
        return self.name

    @property
    def keys(self):
        return fold(self.name),


@dataclass
class Wiki:
    name: str
    home: str
    apis: list  # la española primero, si existe; vacía si la wiki no admite búsquedas

    def link(self, text):
        """Resultados de la wiki para un texto."""
        if not self.apis:
            return "https://www.google.com/search?q=" + quote_plus(
                f"site:{urlsplit(self.home).hostname} {text}")
        return self.apis[-1].replace("/api.php", "/index.php") + "?" + urlencode(
            {"title": "Special:Search", "search": text})

    def search(self, text, limit=12):
        """Páginas cuyo título empieza así, o que lo mencionan. Lanza OSError sin conexión."""
        found, failures = {}, []
        for api in self.apis:
            try:
                (_, names, _, links), _ = _json(api, action="opensearch", search=text,
                                                limit=limit, redirects="resolve")
                if not names:
                    hits, _ = _json(api, action="query", list="search", srsearch=text, srlimit=6)
                    names = [hit["title"] for hit in hits["query"]["search"]]
                    index = api.replace("/api.php", "/index.php?title=")
                    links = [index + quote(name.replace(" ", "_")) for name in names]
                for name, link in zip(names, links):
                    found.setdefault(fold(name), Page(name, link))
            except ERRORS as error:
                failures.append(error)
        if self.apis and len(failures) == len(self.apis):
            raise OSError("la wiki no responde")
        return list(found.values())

    def recognise(self, readings):
        """Páginas que nombra un texto leído de la pantalla: [(parecido, página)]."""
        pieces = list(dict.fromkeys(
            piece for lines in readings[:2]
            for piece in [" ".join(lines), *lines][:5] if 2 < len(piece) <= 70))[:6]
        if not pieces or not self.apis:
            return []
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda piece: self.search(piece, 6), pieces))
        best = {}
        for piece, pages in zip(pieces, results):
            text = fold(piece)
            for page in pages:
                key = page.keys[0]
                score = SequenceMatcher(None, text, key, autojunk=False).ratio()
                if score > best.get(key, (0,))[0]:
                    best[key] = score, page
        return sorted(best.values(), key=lambda entry: -entry[0])[:8]


# --- Encontrar la wiki ---
def slugs(title):
    """[(nombre, dirección posible)], de la más fiel a la más corta."""
    plain = title.replace("™", "").replace("®", "").replace("'", "").replace("’", "")
    names = [plain, *re.split(r":| [-–—] ", plain)[:1]]
    names = [" ".join(EDITIONS.sub(" ", fold(name)).split()) for name in names]
    names += [name.removeprefix("the ") for name in names]
    names += [re.sub(r" (\d+|[ivx]+)$", "", name) for name in names]  # la wiki de toda la saga
    found = {}
    for name in filter(None, dict.fromkeys(names)):
        found.setdefault(name.replace(" ", ""), name)
        found.setdefault(name.replace(" ", "-"), name)
    return [(name, slug) for slug, name in found.items()]


def _about(name, site):
    """¿El nombre de la wiki corresponde al del juego?"""
    site = fold(site)
    site = " ".join(word for word in site.split() if word not in ("wiki", "official", "the"))
    name = name.removeprefix("the ")
    a, b = site.replace(" ", ""), name.replace(" ", "")
    return bool(a) and (a == b or a.startswith(b) or
                        SequenceMatcher(None, a, b, autojunk=False).ratio() > .8)


def _probe(api):
    """(dirección real, nombre, portada, páginas, idioma) de una wiki, o None si no existe."""
    try:
        data, final = _json(api, action="query", meta="siteinfo", siprop="general|statistics")
        general, statistics = data["query"]["general"], data["query"]["statistics"]
        return (final.partition("?")[0], general["sitename"], general["base"],
                int(statistics["articles"]), general["lang"])
    except ERRORS:
        return None


def _wiki(probe):
    api, name, home, _, language = probe
    apis = [api]
    if not language.startswith("es") and re.search(r"\.(wiki\.gg|fandom\.com)/api\.php$", api):
        spanish = _probe(api.replace("/api.php", "/es/api.php"))
        if spanish and spanish[4].startswith("es") and spanish[3] >= FEWEST:
            apis.insert(0, spanish[0])
    return Wiki(name, home, apis)


def _official(url):
    """Wiki en su propia dirección. Las de MediaWiki dicen en la página dónde se busca."""
    page, final = _get(url)
    match = re.search(rb'rel="EditURI"[^>]*href="([^"?]+)', page)
    if match:
        api = match.group(1).decode()
        probe = _probe("https:" + api if api.startswith("//") else api)
        if probe:
            return _wiki(probe)
    return Wiki(urlsplit(final).hostname, final, [])


def _claims(steam):
    """Lo que Wikidata sabe de las wikis del juego: {propiedad: [valores]}."""
    data, _ = _json(WIKIDATA, action="query", list="search",
                    srsearch=f"haswbstatement:{STEAM_ID}={steam}", srlimit=1)
    hits = data["query"]["search"]
    if not hits:
        return {}
    entity = hits[0]["title"]
    data, _ = _json(WIKIDATA, action="wbgetentities", ids=entity, props="claims")
    claims = data["entities"][entity]["claims"]
    return {key: [claim["mainsnak"]["datavalue"]["value"] for claim in claims.get(key, ())
                  if "datavalue" in claim["mainsnak"]]
            for key in (OFFICIAL, WIKIGG_ID, FANDOM_ID)}


def find(title, steam=""):
    """Wiki del juego, o None si no se encuentra. Lanza OSError sin conexión."""
    claims = {}
    if steam:
        try:
            claims = _claims(steam)
        except urllib.error.HTTPError:
            pass  # Wikidata no responde ahora: se prueba por el nombre
        except (ValueError, KeyError, TypeError):
            pass
    official = claims.get(OFFICIAL) or []
    for url in official[:1]:
        try:
            return _official(url)
        except ERRORS:
            pass
    options = slugs(title)
    if not options:
        return None
    known = {value.partition(":")[0].replace("-", "") for value in claims.get(FANDOM_ID) or ()}
    # Una misma ficha puede enlazar también la wiki de los mods
    hosts = [(options[0][0], f"{name}.wiki.gg") for name in claims.get(WIKIGG_ID) or ()]
    known |= {name for name in claims.get(WIKIGG_ID) or () if name in dict(
        (slug, name) for name, slug in options)}
    hosts += [(name, f"{slug}.wiki.gg") for name, slug in options]
    hosts += [(name, f"{slug}.fandom.com") for name, slug in options]
    with ThreadPoolExecutor(8) as pool:
        probes = list(pool.map(lambda host: _probe(f"https://{host[1]}/api.php"), hosts))
    if not any(probes):
        _get("https://www.wiki.gg/")  # ¿no hay wiki, o no hay conexión?
    for (name, host), probe in zip(hosts, probes):
        if probe and probe[3] >= FEWEST and (
                _about(name, probe[1])
                or host.partition(".")[0].replace("-", "") in known):
            return _wiki(probe)
    return None


class Wikis:
    """Wikis ya encontradas. `get` puede preguntar a internet: va en otro hilo."""

    def __init__(self, path=None):
        self._path = path or config.PATH.parent / "wikis.json"
        self._lock = threading.Lock()
        try:
            self._saved = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._saved = {}
        if not isinstance(self._saved, dict):
            self._saved = {}

    def get(self, game):
        """Wiki o None. Lanza OSError sin conexión."""
        with self._lock:
            saved = self._saved.get(game.key)
            try:
                age = time.time() - saved["checked"]
                wiki = Wiki(*saved["wiki"]) if saved["wiki"] else None
                if age < (KEEP if wiki else RETRY) or saved.get("chosen"):
                    return wiki
            except (KeyError, TypeError):
                pass
            wiki = find(game.title, game.steam)
            self._save(game, wiki)
            return wiki

    def choose(self, game, url):
        """El usuario indica la wiki: la de la página que está viendo."""
        wiki = _official(url)
        if not wiki.apis:
            parts = urlsplit(url)
            probe = _probe(f"{parts.scheme}://{parts.netloc}/api.php")
            wiki = _wiki(probe) if probe else Wiki(
                parts.netloc, f"{parts.scheme}://{parts.netloc}/", [])
        with self._lock:
            self._save(game, wiki, chosen=True)
        return wiki

    def _save(self, game, wiki, chosen=False):
        self._saved[game.key] = {"checked": time.time(), "chosen": chosen,
                                 "wiki": [wiki.name, wiki.home, wiki.apis] if wiki else None}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._saved, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass  # se volverá a buscar
