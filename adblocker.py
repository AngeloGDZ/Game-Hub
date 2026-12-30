"""Bloqueador de anuncios del Navegador.

Usa el motor de Brave (paquete `adblock`) con las listas públicas EasyList y uBlock Origin, que se
guardan en %APPDATA%\\GameHub\\filtros y se renuevan cada pocos días. Corta las peticiones de
anuncios y oculta los huecos que dejan. Sin el paquete, el navegador funciona igual, con anuncios.

Importa Qt WebEngine: solo se carga al abrir la primera página.
"""
import json
import re
import threading
import time
import urllib.request
from urllib.parse import urljoin

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineScript, QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor)

import config

try:
    import adblock
except ImportError:  # no se han instalado las dependencias nuevas
    adblock = None

SOURCE = "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/"
LISTS = ("thirdparties/easylist/easylist.txt", "filters/filters.txt", "filters/unbreak.txt")
FOLDER = config.PATH.parent / "filtros"
RENEW = 4 * 24 * 3600  # segundos
TIMEOUT = 20
LATE = 2500  # milisegundos tras cargar: algunos huecos aparecen después
WORLD = QWebEngineScript.ScriptWorldId.ApplicationWorld

Kind = QWebEngineUrlRequestInfo.ResourceType
KINDS = {
    Kind.ResourceTypeSubFrame: "sub_frame", Kind.ResourceTypeStylesheet: "stylesheet",
    Kind.ResourceTypeScript: "script", Kind.ResourceTypeImage: "image",
    Kind.ResourceTypeFontResource: "font", Kind.ResourceTypeObject: "object",
    Kind.ResourceTypeMedia: "media", Kind.ResourceTypeXhr: "xmlhttprequest",
    Kind.ResourceTypePing: "ping", Kind.ResourceTypeWebSocket: "websocket"}

# Una regla por selector: si la página no entiende uno, los demás siguen valiendo
HIDE = """(css => {
  const sheet = globalThis.hubSheet ||= new CSSStyleSheet();
  sheet.replaceSync(css);
  if (!document.adoptedStyleSheets.includes(sheet))
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
})(%s)"""
READ_NAMES = """JSON.stringify([
  [...new Set([...document.querySelectorAll('[class]')].flatMap(e => [...e.classList]))],
  [...document.querySelectorAll('[id]')].map(e => e.id)])"""
# Fandom vuelve a poner anuncios si nota que faltan; esto apaga ese aviso en su configuración
FANDOM = """(() => {
  if (!/(^|\\.)fandom\\.com$/.test(location.hostname)) return;
  let settings = window.RLCONF;
  Object.defineProperty(window, 'RLCONF', {configurable: true, get: () => settings, set: value => {
    if (value) Object.assign(value, {wgAdShieldActive: false, wgAffiliateEnabled: false});
    settings = value;
  }});
})()"""


# Bloques de las listas que son para otros navegadores
OTHERS = re.compile(r"^!#if env_(?:mobile|firefox|safari)\b.*?^!#endif", re.M | re.S)

# Reglas que mezclan sitios incluidos y excluidos: este motor las aplicaría en todas partes
MIXED = re.compile(r"^.*[$,]domain=(?=[^,\n]*~)(?:[^,\n]*\|)?[^~|,\n][^\n]*$", re.M)


def _download(name):
    with urllib.request.urlopen(urllib.request.Request(
            SOURCE + name, headers={"User-Agent": "GameHub/1.0"}), timeout=TIMEOUT) as response:
        return MIXED.sub("", OTHERS.sub("", response.read().decode("utf-8")))


def _fetch():
    """Baja las listas y las que ellas incluyen. Lanza OSError si falta una principal."""
    texts = []
    for name in LISTS:
        text = _download(name)
        texts.append(text)
        for part in re.findall(r"^!#include (\S+)", text, re.M):
            try:
                texts.append(_download(urljoin(name, part)))
            except (OSError, ValueError):
                pass
    return "\n".join(texts)


class AdBlocker(QObject):
    """Decide qué se bloquea. `allowed` son los sitios donde se dejan los anuncios."""
    _built = Signal(object)

    def __init__(self, parent, allowed):
        super().__init__(parent)
        self.allowed = allowed  # la misma lista del widget
        self.engine = None
        self._built.connect(self._use)
        if adblock:
            threading.Thread(target=self._prepare, daemon=True).start()

    def _use(self, engine):
        self.engine = engine

    def _prepare(self):
        path = FOLDER / "listas.txt"
        try:
            old = time.time() - path.stat().st_mtime > RENEW
            self._build(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = True
        if not old:
            return
        try:
            text = _fetch()
            self._build(text)
            FOLDER.mkdir(parents=True, exist_ok=True)
            fresh = path.with_suffix(".nuevo")
            fresh.write_text(text, encoding="utf-8")
            fresh.replace(path)
        except (OSError, ValueError):
            pass  # sin conexión: se sigue con las guardadas y se reintenta la próxima vez

    def _build(self, text):
        filters = adblock.FilterSet()
        filters.add_filter_list(text)
        try:
            self._built.emit(adblock.Engine(filters))
        except RuntimeError:
            pass  # se cerró Game Hub mientras tanto

    def active(self, url):
        return bool(self.engine and url.scheme() in ("http", "https")
                    and not site_allowed(self.allowed, url.host()))

    def blocks(self, info):
        kind = info.resourceType()
        page = info.firstPartyUrl()
        if kind == Kind.ResourceTypeMainFrame or not self.active(page):
            return False
        try:
            return self.engine.check_network_urls(
                info.requestUrl().toString(), page.toString(), KINDS.get(kind, "other")).matched
        except Exception:  # el motor no entiende la dirección
            return False

    def css(self, url, names=None):
        """Estilo que oculta los anuncios de `url`; con `names`, también por clases e id."""
        if not self.active(url):
            return ""
        found = self.engine.url_cosmetic_resources(url.toString())
        hidden = set(found.hide_selectors)
        if names and not found.generichide:
            hidden.update(self.engine.hidden_class_id_selectors(*names, found.exceptions))
        rules = [f"{selector} {{ display: none !important }}" for selector in hidden]
        rules += [f"{selector} {{ {'; '.join(styles)} }}"
                  for selector, styles in found.style_selectors.items()]
        return "\n".join(rules)


def site(host):
    return host.removeprefix("www.")


def site_allowed(allowed, host):
    """Entradas de `allowed` que cubren ese sitio; youtube.com cubre music.youtube.com."""
    return [entry for entry in allowed if host == entry or host.endswith("." + entry)]


def install(profile, blocker):
    """Pone el bloqueador en el perfil. Hay que guardar lo que devuelve: Qt no lo conserva."""
    script = QWebEngineScript()
    script.setSourceCode(FANDOM)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    profile.scripts().insert(script)
    interceptor = Interceptor(blocker)
    profile.setUrlRequestInterceptor(interceptor)
    return interceptor


class Interceptor(QWebEngineUrlRequestInterceptor):
    def __init__(self, blocker):
        super().__init__(blocker)
        self.blocker = blocker

    def interceptRequest(self, info):
        if self.blocker.blocks(info):
            info.block(True)


class Page(QWebEnginePage):
    """Página que oculta los huecos de los anuncios mientras se carga."""

    def __init__(self, profile, parent, blocker):
        super().__init__(profile, parent)
        self.blocker = blocker
        self._styled = None  # (dirección, estilo) ya calculados
        self._late = QTimer(self, singleShot=True, interval=LATE)
        self._late.timeout.connect(self._read_names)
        # Con cada avance, porque al volver a cargar no cambia la dirección. Cambiar `scripts()`
        # al empezar a navegar sería más directo, pero cierra Qt al pasar a otro sitio.
        self.urlChanged.connect(lambda _: self._hide())
        self.loadProgress.connect(lambda _: self._hide())
        self.loadFinished.connect(self._loaded)

    def _hide(self):
        url = self.url()
        if not self.blocker.active(url):
            return
        if not self._styled or self._styled[0] != url:
            self._styled = url, self.blocker.css(url)
        self.runJavaScript(HIDE % json.dumps(self._styled[1]), WORLD)

    def _loaded(self, _):
        self._read_names()
        self._late.start()

    def _read_names(self):
        url = self.url()
        if self.blocker.active(url):
            self.runJavaScript(READ_NAMES, WORLD, lambda text: self._got_names(url, text))

    def _got_names(self, url, text):
        if text and url == self.url():
            self._styled = url, self.blocker.css(url, json.loads(text))
            self._hide()
