"""Widgets que buscan por nombre: la wiki del juego en marcha y builds de armas de Warframe.

El nombre se escribe, o se lee de un recorte de la pantalla.
"""
import threading
from urllib.parse import quote_plus

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton

import gamewiki
import screentext
import warframe
from achievementswidget import MUTED, RowList, _RowDelegate
from ui import HubWidget, SearchField, label


class ItemRow(_RowDelegate):
    HEIGHT = 56

    def draw(self, painter, rect, item, _hover):
        left, width = rect.x() + 12, rect.width() - 24
        self.line(painter, QRect(left, rect.y() + 6, width, 18), item.name, bold=True)
        note = item.kind if item.name == item.english else f"{item.english} · {item.kind}"
        self.line(painter, QRect(left, rect.y() + 26, width, 17), note, MUTED)


class TextSearch:
    """Última fila: buscar el texto tal cual."""

    def __init__(self, text, kind, url=""):
        self.name = self.english = f"Buscar «{text}»"
        self.text, self.kind, self.url = text, kind, url


class NameWidget(HubWidget):
    """Buscador por nombre, escrito o leído de la pantalla, con su lista de resultados."""
    MINIMUM = QSize(340, 230)
    page_requested = Signal(str)  # dirección
    capture_requested = Signal()
    # Juego para el que se pidió (número) y resultado: una tupla, un OSError o None si falló
    _answered = Signal(int, object)
    _read = Signal(int, object)

    def __init__(self, overlay, key, title, size):
        super().__init__(overlay, key, title, size)
        self.overlay = overlay
        self.title.setMinimumWidth(1)
        self._reading = False
        self._captured = None  # (mensaje, resultados) de la última captura
        self._epoch = 0  # cambia con el juego: descarta las respuestas del anterior
        self.shortcut = ""
        self.search = SearchField(overlay)
        self.search.setAccessibleName(title)
        self.search.textChanged.connect(self._typed)
        self.capture = QPushButton("Capturar")
        self.capture.setCursor(Qt.ArrowCursor)
        self.capture.clicked.connect(self.capture_requested)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.search, 1)
        row.addWidget(self.capture)
        self.box.addLayout(row)
        self._add_options()
        self.heard = label("", "muted")  # qué se leyó en la captura
        self.box.addWidget(self.heard)
        self.list = RowList(ItemRow(self))
        self.list.chosen.connect(lambda item, _: self._open(item))
        self.box.addWidget(self.list, 1)
        self.note = label("", "muted")
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setWordWrap(True)
        self.box.addWidget(self.note, 1)
        self._answered.connect(self._receive)
        self._read.connect(self._recognised)

    # --- Lo que cambia en cada widget ---
    def _add_options(self):
        pass

    def _results(self, text):
        """(resultados, aviso si no hay ninguno); sin texto, lo que se ve al empezar."""
        raise NotImplementedError

    def _matches(self, readings):
        """[(parecido, resultado)] de una captura. Se llama desde otro hilo."""
        raise NotImplementedError

    def _fallback(self, text):
        """Resultados cuando la captura no se parece a nada."""
        return []

    def _receive(self, epoch, result):
        pass

    def _open(self, item):
        raise NotImplementedError

    # --- Común ---
    def set_shortcut(self, keys):
        if keys != self.shortcut or not self.capture.toolTip():
            self.shortcut = keys
            self.capture.setToolTip("Marcar un nombre en la pantalla del juego"
                                    + (f" ({keys})" if keys else ""))
            self._show()

    def _in_thread(self, signal, work):
        """Hace `work` en otro hilo y emite su resultado."""
        epoch = self._epoch

        def run():
            result = None
            try:
                result = work()
            except OSError as error:
                result = error
            finally:
                try:
                    signal.emit(epoch, result)
                except RuntimeError:
                    pass  # la aplicación se está cerrando
        threading.Thread(target=run, daemon=True).start()

    def _typed(self):
        self._captured = None
        self._show()

    def _show(self):
        heard = ""
        if self._reading:
            items, note = [], "Leyendo la captura…"
        elif self._captured:
            heard, items = self._captured
            note = heard
        else:
            items, note = self._results(self.search.text().strip())
        self.heard.setText(self.heard.fontMetrics().elidedText(
            heard, Qt.ElideRight, self.width() - 30))
        self.heard.setVisible(bool(heard and items))
        self.list.show_items(items)
        self.list.setVisible(bool(items))
        self.note.setText(note)
        self.note.setVisible(not items)

    def type_key(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.list.model().items:
                self._open(self.list.model().items[0])
        else:
            self.search.type_key(event)

    def read(self, image):
        """Busca en otro hilo qué nombra el recorte."""
        if self._reading:
            return
        self.search.clear()
        self._reading = True
        self._show()

        def work():
            readings = screentext.read_lines(image)
            try:
                return readings, self._matches(readings) if readings else []
            except OSError:
                return readings, []
        self._in_thread(self._read, work)

    def _recognised(self, _epoch, result):
        self._reading = False
        readings, matches = result if isinstance(result, tuple) else (None, [])
        text = " ".join(readings[0]) if readings else ""
        items = [item for _, item in matches]
        if readings is None:
            message = "Windows no pudo leer la captura. Escribe el nombre."
        elif not text:
            message = "No se encontró texto. Prueba a marcar solo el nombre, con algo de margen."
        elif items:
            message = f"Leído: {text}"
        else:
            message = f"Nada se parece a «{text[:80]}». Marca solo el nombre o escríbelo."
            items = self._fallback(text[:80])
        self._captured = message, items
        self._show()
        if warframe.is_clear(matches):
            self._open(items[0])


class Objects:
    """Nombres de los objetos de Warframe, compartidos por los dos widgets."""

    def __init__(self):
        self.catalogue = warframe.Catalogue()
        self.loading = self.failed = False
        self.listeners = []

    def load(self, widget):
        """Prepara la lista en otro hilo; la descarga la primera vez y cuando cambia."""
        if not self.loading:
            self.loading = True
            widget._in_thread(widget.loaded, self.catalogue.load)

    def ready(self, loaded):
        self.loading = False
        self.failed = loaded is not True
        for show in self.listeners:
            show()

    def notice(self):
        """Aviso mientras no hay lista, o vacío."""
        if self.loading and not self.catalogue.items:
            return "Descargando los nombres de los objetos…"
        if self.failed:
            return ("No se pudo descargar la lista de objetos. Puedes buscar por el nombre en "
                    "inglés; se reintenta al abrir Game Hub.")
        return ""


class WikiWidget(NameWidget):
    """Wiki del juego en marcha. Con Warframe usa la lista de objetos, en español e inglés."""
    loaded = Signal(int, object)
    DELAY = 350  # milisegundos sin escribir antes de preguntar a la wiki

    def __init__(self, overlay, objects):
        super().__init__(overlay, "warframe", "Wiki del juego", QSize(390, 290))
        self.objects = objects
        self.wikis = gamewiki.Wikis()
        self.game = None
        self.wiki = None
        self.current_page = lambda: ""  # página abierta en el navegador
        self._state = ""  # "buscando", "sin wiki", "sin conexión" o vacío
        self._pages = {}  # texto -> resultados
        self._delay = QTimer(self, singleShot=True, interval=self.DELAY)
        self._delay.timeout.connect(self._ask)
        self.loaded.connect(lambda _, loaded: objects.ready(loaded))
        objects.listeners.append(self._show)
        self._show()

    def _add_options(self):
        row = QHBoxLayout()
        row.setSpacing(6)
        self.home = QPushButton("Portada")
        self.home.clicked.connect(lambda: self.page_requested.emit(
            "https://wiki.warframe.com/" if self.game.warframe else self.wiki.home))
        self.choose = QPushButton("Usar la página abierta")
        self.choose.setToolTip("Tomar como wiki de este juego la página que se ve en el Navegador")
        self.choose.clicked.connect(self._choose)
        for button in (self.home, self.choose):
            button.setCursor(Qt.ArrowCursor)
            row.addWidget(button)
        row.addStretch()
        self.box.addLayout(row)

    def set_game(self, game):
        self.game, self.wiki = game, None
        self._pages, self._captured, self._state = {}, None, ""
        self._reading = False
        self._epoch += 1
        self.search.clear()
        self.title.setText(f"Wiki de {game.title}" if game else "Wiki del juego")
        self.title.setToolTip(self.title.text())
        self._show()

    def load(self):
        """Se llama al mostrarlo: no se pregunta a internet por un juego si no se usa."""
        if self.game is None:
            return
        if self.game.warframe:
            self.objects.load(self)
        elif self.wiki is None and self._state in ("", "sin conexión"):
            self._state = "buscando"
            game = self.game
            self._in_thread(self._answered, lambda: (self, self.wikis.get(game)))
            self._show()

    def _choose(self):
        url = self.current_page()
        if not url.startswith("https://"):
            self.overlay.say("Abre primero la wiki del juego en el widget Navegador.")
            return
        self._state = "buscando"
        game = self.game
        self._in_thread(self._answered, lambda: (self, self.wikis.choose(game, url)))
        self._show()

    def _receive(self, epoch, result):
        """La wiki encontrada, o («texto», páginas) de una búsqueda."""
        if epoch != self._epoch:
            return
        if not isinstance(result, tuple):
            self._state = "sin conexión"
        elif result[0] is self:
            self.wiki = result[1]
            self._state = "" if self.wiki else "sin wiki"
            self._pages = {}
        else:
            self._pages[result[0]] = result[1]
        self._show()

    # --- Resultados ---
    def _show(self):
        other = self.game is not None and not self.game.warframe
        self.home.setVisible(self.game is not None and (not other or self.wiki is not None))
        self.choose.setVisible(other)
        super()._show()

    def _results(self, text):
        if self.game is None:
            return [], "Abre un juego para buscar en su wiki."
        keys = f" ({self.shortcut})" if self.shortcut else ""
        if self.game.warframe:
            if text:
                return self.objects.catalogue.search(text) + [
                    TextSearch(text, "Resultados de la wiki", warframe.wiki_link(text))], ""
            return [], self.objects.notice() or (
                "Escribe el nombre de un mod, arma u objeto, en español o inglés.\n"
                f"O pulsa «Capturar» y marca su nombre en el juego{keys}.")
        if self._state:
            return [], {
                "buscando": f"Buscando la wiki de {self.game.title}…",
                "sin wiki": "No se encontró su wiki. Si conoces una, ábrela en el widget Navegador "
                            "y pulsa «Usar la página abierta».",
                "sin conexión": "No se pudo buscar la wiki. Se reintenta al abrir Game Hub."
            }[self._state]
        if self.wiki is None:
            return [], ""
        if not text:
            return [], (f"{self.wiki.name}. Escribe qué buscar, o pulsa «Capturar» y marca un "
                        f"nombre en el juego{keys}."
                        + ("" if len(self.wiki.apis) > 1 else
                           "\nEsta wiki está en inglés: usa los nombres en ese idioma."
                           if self.wiki.apis else ""))
        if text not in self._pages and self.wiki.apis:
            self._delay.start()
        return (self._pages.get(text) or []) + [
            TextSearch(text, f"Resultados de {self.wiki.name}", self.wiki.link(text))], ""

    def _ask(self):
        text, wiki = self.search.text().strip(), self.wiki

        def work():
            try:
                return text, wiki.search(text)
            except OSError:
                return text, []  # queda la fila que abre los resultados en la página
        if text and wiki and text not in self._pages:
            self._in_thread(self._answered, work)

    def _matches(self, readings):
        game, wiki = self.game, self.wiki
        if game and game.warframe:
            return self.objects.catalogue.recognise(readings) \
                if self.objects.catalogue.load() else []
        if game and wiki is None:  # el atajo se usó antes de ver el widget
            wiki = self.wikis.get(game)
        return [match for match in wiki.recognise(readings) if match[0] >= .5] if wiki else []

    def _recognised(self, epoch, result):
        if epoch != self._epoch:
            return
        if self.wiki is None and self.game and not self.game.warframe:
            self._state = ""
            QTimer.singleShot(0, self.load)  # ya está guardada
        super()._recognised(epoch, result)

    def _fallback(self, text):
        if self.game and self.game.warframe:
            return [TextSearch(text, "Resultados de la wiki", warframe.wiki_link(text))]
        return [TextSearch(text, f"Resultados de {self.wiki.name}", self.wiki.link(text))] \
            if self.wiki else []

    def _open(self, item):
        self.page_requested.emit(item.url)


SOURCES = {"ai": "Resumen con IA", "youtube": "YouTube", "guides": "Guías",
           "overframe": "Overframe"}


def build_link(source, weapon):
    """Dirección donde buscar builds de un arma, por su nombre en inglés."""
    if source == "ai":
        return "https://www.google.com/search?udm=50&hl=es&q=" + quote_plus(
            f"Mejor build actual para el arma {weapon} de Warframe: mods con su nombre en español "
            "e inglés, arcanos, evoluciones Incarnon si las tiene, y una alternativa barata. "
            "Indica las fuentes y su fecha.")
    if source == "youtube":
        return "https://www.youtube.com/results?search_query=" + quote_plus(
            f"warframe {weapon} build")
    extra = " site:overframe.gg" if source == "overframe" else " guide"
    return "https://www.google.com/search?q=" + quote_plus(f"warframe {weapon} build{extra}")


class BuildsWidget(NameWidget):
    """Builds de armas de Warframe."""
    MINIMUM = QSize(400, 250)
    RECENT = 8
    loaded = Signal(int, object)
    outside_requested = Signal(str)  # Overframe no admite el navegador de Game Hub
    remembered = Signal(str, object)

    def __init__(self, overlay, objects, source, recent):
        self.source = source if source in SOURCES else "ai"
        self.recent = [name for name in recent if isinstance(name, str)][:self.RECENT]
        super().__init__(overlay, "builds", "Builds de armas", QSize(430, 330))
        self.objects = objects
        self.loaded.connect(lambda _, loaded: objects.ready(loaded))
        objects.listeners.append(self._show)
        self._show()

    def _add_options(self):
        row = QHBoxLayout()
        row.setSpacing(6)
        for key, name in SOURCES.items():
            button = QPushButton(name, checkable=True, autoExclusive=True,
                                 checked=key == self.source)
            button.setCursor(Qt.ArrowCursor)
            button.clicked.connect(lambda _=False, k=key: self._set_source(k))
            if key == "overframe":
                button.setToolTip("Se abre en tu navegador: Overframe no admite el de Game Hub")
            row.addWidget(button)
        row.addStretch()
        self.box.addLayout(row)

    def _set_source(self, source):
        self.source = source
        self.remembered.emit("builds_source", source)

    def load(self):
        self.objects.load(self)

    def _weapons(self):
        return [item for item in self.objects.catalogue.items if item.kind == "Arma"]

    def _results(self, text):
        if text:
            # El buscador da los más parecidos de toda la lista: se piden de sobra
            found = [item for item in self.objects.catalogue.search(text, 400)
                     if item.kind == "Arma"][:40]
            return found + [TextSearch(text, "Builds con este nombre")], ""
        if self.recent:
            known = {item.english: item for item in self._weapons()}
            found = [known[name] for name in self.recent if name in known]
            if found:
                return found, ""
        keys = f" ({self.shortcut})" if self.shortcut else ""
        return [], self.objects.notice() or (
            "Escribe el nombre de un arma, en español o inglés.\n"
            f"O pulsa «Capturar» y marca su nombre en el juego{keys}.")

    def _matches(self, readings):
        if not self.objects.catalogue.load():
            return []
        return [(score, item) for score, item in
                self.objects.catalogue.recognise(readings, 40) if item.kind == "Arma"][:8]

    def _fallback(self, text):
        return [TextSearch(text, "Builds con este nombre")]

    def _open(self, item):
        name = getattr(item, "text", item.english)
        if not isinstance(item, TextSearch):
            self.recent = [name, *(n for n in self.recent if n != name)][:self.RECENT]
            self.remembered.emit("recent_builds", self.recent)
        url = build_link(self.source, name)
        (self.outside_requested if self.source == "overframe" else self.page_requested).emit(url)
