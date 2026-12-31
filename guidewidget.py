"""Widget de guía: navegador integrado para el Modo IA de Google y la wiki de Warframe.

El navegador solo existe mientras hay una guía abierta: ocupa bastante memoria.
"""
import os

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QPushButton

import config
from ui import HubWidget, label


class GuideWidget(HubWidget):
    HAS_BACKGROUND = False  # la página es opaca: se atenúa la ventana entera
    MINIMUM = QSize(380, 360)
    HINT = ("Aquí se abren el «Resumen con IA» de un logro y la wiki de los objetos de "
            "Warframe.")
    closed = Signal()
    launched = Signal()
    started = Signal()  # ya hay navegador; Qt puede haber rehecho la ventana

    def __init__(self, overlay):
        super().__init__(overlay, "guia", "Guía", QSize(520, 620))
        self.setWindowFlag(Qt.WindowDoesNotAcceptFocus, False)  # hay que poder escribirle
        self.overlay = overlay
        self.view = self._profile = None
        self._pending = None  # dirección que espera al navegador
        self.title.setMinimumWidth(1)
        header = self.box.itemAt(0).layout()
        self.back = QPushButton("Atrás")
        self.back.clicked.connect(lambda: self.view and self.view.back())
        self.external = QPushButton("Navegador", toolTip="Abrir esta página en tu navegador")
        self.external.clicked.connect(self._open_outside)
        self.finish = QPushButton("Cerrar", toolTip="Cerrar la guía y liberar su memoria")
        self.finish.clicked.connect(self.closed)
        self.controls = self.back, self.external, self.finish
        for button in self.controls[:2]:
            header.insertWidget(header.count() - 2, button)
        header.addWidget(self.finish)
        for button in self.controls:
            button.setCursor(Qt.ArrowCursor)
        self.note = label(self.HINT, "muted")
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setWordWrap(True)
        self.box.addWidget(self.note, 1)
        QShortcut(QKeySequence(Qt.Key_Escape), self, overlay.close_requested.emit)
        self._show_controls()

    # --- Página ---
    def open(self, title, url):
        self.full_title = title
        self._show_title()
        if self.view:
            self.view.load(QUrl(url))
            return
        waiting, self._pending = self._pending, url
        if not waiting:
            self.note.setText("Abriendo la página…")
            # La primera vez tarda uno o varios segundos: antes se muestra el aviso
            QTimer.singleShot(60, self._start)

    def _start(self):
        url, self._pending = self._pending, None
        if url is None:  # se cerró mientras tanto
            return
        self._create()
        self.note.hide()
        self.view.load(QUrl(url))
        self._show_controls()
        self.started.emit()

    def _create(self):
        # La página se dibuja sin la GPU, para no quitársela al juego
        os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
        # Se importa aquí para no cargar el navegador hasta que haga falta
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        from PySide6.QtWebEngineWidgets import QWebEngineView

        if self._profile is None:
            folder = config.PATH.parent / "web"
            self._profile = QWebEngineProfile("guia", self)
            self._profile.setPersistentStoragePath(str(folder))
            self._profile.setCachePath(str(folder / "cache"))
            self._profile.setHttpCacheMaximumSize(50 * 2 ** 20)
        self.view = QWebEngineView()
        self.view.setPage(QWebEnginePage(self._profile, self.view))
        self.view.page().newWindowRequested.connect(self._stay_here)
        self.view.page().renderProcessTerminated.connect(lambda *_: self.closed.emit())
        self.view.loadFinished.connect(self._finished)
        self.view.urlChanged.connect(lambda _: self._show_controls())
        self.view.setCursor(Qt.ArrowCursor)
        self.box.addWidget(self.view, 1)

    def _stay_here(self, request):
        """Los enlaces que piden otra pestaña se abren en la misma."""
        self.view.load(request.requestedUrl())

    def _finished(self, loaded):
        self._show_controls()
        if not loaded and self.isVisible():
            self.overlay.say("No se pudo cargar la página. Comprueba la conexión a internet.")

    def unload(self):
        """Cierra el navegador y devuelve su memoria."""
        if self.view:
            view, self.view = self.view, None
            self.box.removeWidget(view)
            view.hide()
            page = view.page()
            view.setPage(None)
            page.deleteLater()
            view.deleteLater()
        self._pending = None
        self.full_title = "Guía"
        self.note.setText(self.HINT)
        self.note.show()
        self._show_controls()

    def _open_outside(self):
        url = self.view.url() if self.view else QUrl()
        if url.scheme() not in ("http", "https"):
            return
        try:
            os.startfile(bytes(url.toEncoded()).decode())
        except OSError:
            self.overlay.say("No se pudo abrir el navegador.")
            return
        self.launched.emit()

    # --- Ventana ---
    full_title = "Guía"

    def _show_title(self):
        taken = sum(button.sizeHint().width() + 10 for button in (*self.controls, self.gear, self.pin)
                    if button.isVisibleTo(self) or button in (self.gear, self.pin))
        room = max(50, self.width() - 40 - taken)
        self.title.setText(self.title.fontMetrics().elidedText(
            self.full_title, Qt.ElideRight, room))
        self.title.setToolTip(self.full_title)

    def _show_controls(self):
        for button in self.controls:
            button.setVisible(self.editing and self.view is not None)
        if self.view and not self.view.history().canGoBack():
            self.back.hide()
        self._show_title()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "controls"):  # aún no, al construirse
            self._show_title()

    def set_editing(self, editing):
        super().set_editing(editing)
        self._show_controls()

    def apply(self, visible, editing, click_through):
        # Fijado pero sin guía no hay nada que enseñar sobre el juego
        wanted = editing or self.view is not None or self._pending is not None
        super().apply(visible and wanted, editing, click_through)

    def set_opacities(self, _background, content):
        """El navegador no admite el efecto de opacidad de los demás widgets."""
        super().set_opacities(1, 1)
        self.setWindowOpacity(content)
