"""Widget de Warframe: buscar un objeto, o leer su nombre en la pantalla, y abrir su wiki."""
import threading

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton

import screentext
import warframe
from achievementswidget import MUTED, RowList, _RowDelegate
from ui import HubWidget, SearchField, label

HINT = ("Escribe el nombre de un mod, arma u objeto, en español o inglés.\n"
        "O pulsa «Capturar» y marca su nombre en el juego{}.")


class ItemRow(_RowDelegate):
    HEIGHT = 56

    def draw(self, painter, rect, item, _hover):
        left, width = rect.x() + 12, rect.width() - 24
        self.line(painter, QRect(left, rect.y() + 6, width, 18), item.name, bold=True)
        note = item.kind if item.name == item.english else f"{item.english} · {item.kind}"
        self.line(painter, QRect(left, rect.y() + 26, width, 17), note, MUTED)


class WikiSearch:
    """Última fila: buscar en la wiki el texto tal cual."""
    kind = "Resultados de la wiki"

    def __init__(self, text):
        self.name = self.english = f"Buscar «{text}»"
        self.url = warframe.wiki_link(text)


class WarframeWidget(HubWidget):
    MINIMUM = QSize(340, 230)
    page_requested = Signal(str, str)  # título y dirección
    capture_requested = Signal()
    _loaded = Signal(bool)
    _read = Signal(object, object)  # lecturas (None si falló) y coincidencias

    def __init__(self, overlay):
        super().__init__(overlay, "warframe", "Warframe", QSize(390, 290))
        self.catalogue = warframe.Catalogue()
        self._loading = self._failed = False
        self._reading = False
        self._captured = None  # (mensaje, objetos) de la última captura
        self.shortcut = ""
        self.search = SearchField(overlay)
        self.search.setAccessibleName("Buscar objetos de Warframe")
        self.search.textChanged.connect(self._typed)
        self.capture = QPushButton("Capturar")
        self.capture.setCursor(Qt.ArrowCursor)
        self.capture.clicked.connect(self.capture_requested)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.search, 1)
        row.addWidget(self.capture)
        self.box.addLayout(row)
        self.heard = label("", "muted")  # qué se leyó en la captura
        self.box.addWidget(self.heard)
        self.list = RowList(ItemRow(self))
        self.list.chosen.connect(lambda item, _: self._open(item))
        self.box.addWidget(self.list, 1)
        self.note = label("", "muted")
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setWordWrap(True)
        self.box.addWidget(self.note, 1)
        self._loaded.connect(self._ready)
        self._read.connect(self._recognised)
        self._show()

    def set_shortcut(self, keys):
        self.shortcut = keys
        self.capture.setToolTip("Marcar un nombre en la pantalla del juego"
                                + (f" ({keys})" if keys else ""))
        self._show()

    # --- Lista de objetos ---
    def load(self):
        """Prepara la lista en otro hilo; la descarga la primera vez y cuando cambia."""
        if not self._loading:
            self._loading = True
            self._show()
            threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        loaded = False
        try:
            loaded = self.catalogue.load()
        finally:
            self._send(self._loaded, loaded)

    @staticmethod
    def _send(signal, *values):
        try:
            signal.emit(*values)
        except (RuntimeError, TypeError):
            pass  # la aplicación se está cerrando

    def _ready(self, loaded):
        self._loading = False
        self._failed = not loaded
        self._show()

    # --- Lo que se ve ---
    def _typed(self):
        self._captured = None
        self._show()

    def _show(self):
        text = self.search.text().strip()
        heard, items, note = "", [], ""
        if self._reading:
            note = "Leyendo la captura…"
        elif self._captured:
            heard, items = self._captured
            if not items:
                heard, note = "", heard
        elif text:
            items = self.catalogue.search(text) + [WikiSearch(text)]
        elif self._loading and not self.catalogue.items:
            note = "Descargando los nombres de los objetos…"
        elif self._failed:
            note = ("No se pudo descargar la lista de objetos. Puedes buscar en la wiki por su "
                    "nombre en inglés; se reintenta al abrir Game Hub.")
        else:
            note = HINT.format(f" ({self.shortcut})" if self.shortcut else "")
        self.heard.setText(self.heard.fontMetrics().elidedText(
            heard, Qt.ElideRight, self.width() - 30))
        self.heard.setVisible(bool(heard))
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

    def _open(self, item):
        self.page_requested.emit(f"{item.name} · Wiki", item.url)

    # --- Captura ---
    def read(self, image):
        """Busca en otro hilo qué objeto nombra el recorte."""
        if self._reading:
            return
        self._reading = True
        self.search.clear()
        self._show()
        threading.Thread(target=self._recognise, args=(image,), daemon=True).start()

    def _recognise(self, image):
        readings, matches = None, []
        try:
            readings = screentext.read_lines(image)
            if readings and self.catalogue.load():
                matches = self.catalogue.recognise(readings)
        finally:
            self._send(self._read, readings, matches)

    def _recognised(self, readings, matches):
        self._reading = False
        text = " ".join(readings[0]) if readings else ""
        items = [item for _, item in matches]
        if readings is None:
            message = "Windows no pudo leer la captura. Escribe el nombre del objeto."
        elif not text:
            message = "No se encontró texto. Prueba a marcar solo el nombre, con algo de margen."
        elif items:
            message = f"Leído: {text}"
        elif not self.catalogue.items:
            message = "No se pudo descargar la lista de objetos. Comprueba la conexión a internet."
        else:
            message = f"Ningún objeto se parece a «{text[:80]}». Marca solo el nombre o escríbelo."
        self._captured = message, items
        self._show()
        if warframe.is_clear(matches):
            self._open(items[0])
