"""Widget Navegador: pestañas con Qt WebEngine (Chromium) dentro de Game Hub.

Las páginas siguen vivas al ocultar el widget, para que la música no se corte. Cerrarlas todas
libera su memoria. Con YouTube Music abierto, `now` dice qué suena, para la letra.
"""
import json
import os
import re
import time
from urllib.parse import quote_plus

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLineEdit, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout,
    QWidget)

import config
from media import NowPlaying, Track
from mediakeys import MediaKeys
from ui import HubWidget, Panel, clear, label

MUSIC_HOST = "music.youtube.com"
SEARCH = "https://www.google.com/search?q="
BACK, FORWARD, RELOAD, STAR, STARRED, ADD, CLOSE = (
    "\ue72b", "\ue72a", "\ue72c", "\ue734", "\ue735", "\ue710", "\ue711")
SHIELD = "\uea18"
PREVIOUS, PLAY, PAUSE, NEXT = "\ue892", "\ue768", "\ue769", "\ue893"
MAX_TABS = 8

# La página dice qué suena. Durante un anuncio no hay canción.
READ_MUSIC = """(() => {
  const video = document.querySelector('video');
  const data = navigator.mediaSession && navigator.mediaSession.metadata;
  if (!video || !data || document.querySelector('.ad-showing')) return '';
  return JSON.stringify([data.title, data.artist, isFinite(video.duration) ? video.duration : 0,
                         video.currentTime, !video.paused]);
})()"""
# YouTube Music tiene dos diseños de la barra de reproducción, según la cuenta
PRESS = """[...document.querySelectorAll('ytmusic-player-bar .%s, .ytmusicPlayerControls%s button')]
  .find(button => button.offsetWidth)?.click()"""
MUSIC_ACTIONS = {
    "previous": PRESS % ("previous-button", "PreviousButton"),
    "toggle": "(v => v && (v.paused ? v.play() : v.pause()))(document.querySelector('video'))",
    "next": PRESS % ("next-button", "NextButton"),
    "play": "document.querySelector('video')?.play()",
    "pause": "document.querySelector('video')?.pause()"}


def address(text):
    """Dirección que corresponde a lo escrito; si no lo parece, una búsqueda en Google."""
    text = text.strip()
    if re.match(r"https?://\S+$", text, re.I):
        return text
    if re.match(r"(localhost|[\w-]+(\.[\w-]+)+)(:\d+)?([/?#]\S*)?$", text):
        return "https://" + text
    return SEARCH + quote_plus(text) if text else ""


class BrowserWidget(HubWidget):
    HAS_BACKGROUND = False  # la página es opaca: se atenúa la ventana entera
    MINIMUM = QSize(480, 360)
    POLL = 400  # milisegundos entre lecturas de la canción
    started = Signal()  # ya hay navegador; Qt puede haber rehecho la ventana
    launched = Signal()
    favorites_changed = Signal(list)
    ads_changed = Signal(list)

    def __init__(self, overlay, favorites, ads_allowed):
        super().__init__(overlay, "navegador", "Navegador", QSize(900, 640))
        self.setWindowFlag(Qt.WindowDoesNotAcceptFocus, False)  # hay que poder escribirle
        self.overlay = overlay
        self.favorites = [list(entry) for entry in favorites]
        self.ads_allowed = list(ads_allowed)  # sitios donde no se bloquean los anuncios
        self.now = None
        self._profile = None
        self._blocker = self._interceptor = None
        self._views = []
        self._waiting = []  # direcciones que esperan a que arranque el navegador

        self.title.setMinimumWidth(1)
        header = self.box.itemAt(0).layout()
        self.music = [self._icon(PREVIOUS, "Canción anterior"),
                      self._icon(PLAY, "Reproducir o pausar"),
                      self._icon(NEXT, "Canción siguiente")]
        for button, action in zip(self.music, ("previous", "toggle", "next")):
            button.clicked.connect(lambda _=False, a=action: self._control(a))
            header.insertWidget(header.count() - 2, button)
        self.finish = QPushButton("Cerrar", toolTip="Cerrar todas las páginas y liberar su memoria")
        self.finish.setCursor(Qt.ArrowCursor)
        self.finish.clicked.connect(self.unload)
        header.addWidget(self.finish)

        self.bar = QWidget(objectName="plain")
        rows = QVBoxLayout(self.bar)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(7)
        self.tabs = QHBoxLayout()
        self.tabs.setSpacing(5)
        rows.addLayout(self.tabs)
        tools = QHBoxLayout()
        tools.setSpacing(5)
        self.back = self._icon(BACK, "Atrás")
        self.forward = self._icon(FORWARD, "Adelante")
        self.reload = self._icon(RELOAD, "Volver a cargar")
        self.star = self._icon(STAR, "")
        self.shield = self._icon(SHIELD, "")
        self.shield.setCheckable(True)
        self.outside = QPushButton("Abrir fuera", toolTip="Abrir esta página en tu navegador")
        self.outside.setCursor(Qt.ArrowCursor)
        self.address = QLineEdit(placeholderText="Dirección o búsqueda en Google")
        self.address.setAccessibleName("Dirección")
        for widget in (self.back, self.forward, self.reload):
            tools.addWidget(widget)
        tools.addWidget(self.address, 1)
        tools.addWidget(self.shield)
        tools.addWidget(self.star)
        tools.addWidget(self.outside)
        rows.addLayout(tools)
        self.back.clicked.connect(lambda: self.view.back())
        self.forward.clicked.connect(lambda: self.view.forward())
        self.reload.clicked.connect(lambda: self.view.reload())
        self.star.clicked.connect(self._toggle_favorite)
        self.shield.clicked.connect(self._toggle_ads)
        self.outside.clicked.connect(self._open_outside)
        self.address.returnPressed.connect(self._go)
        # Al cerrar la capa la página no se mueve de su sitio
        policy = self.bar.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.bar.setSizePolicy(policy)
        self.box.addWidget(self.bar)

        self.pages = QStackedWidget()
        self.pages.setStyleSheet("QStackedWidget { background: transparent; }")
        self.pages.setCursor(Qt.ArrowCursor)
        self.pages.addWidget(self._start_page())
        self.box.addWidget(self.pages, 1)
        self.new_menu = Panel(overlay, "Nueva pestaña")

        self.keys = MediaKeys(self)
        self.keys.pressed.connect(self._key_pressed)
        self._poll = QTimer(self, interval=self.POLL)
        self._poll.timeout.connect(self._read_music)
        QShortcut(QKeySequence(Qt.Key_Escape), self, overlay.close_requested.emit)
        QShortcut(QKeySequence("Ctrl+L"), self, self._edit_address)
        QShortcut(QKeySequence("Ctrl+W"), self, lambda: self.view and self._close(self.view))
        self._refresh()

    @staticmethod
    def _icon(glyph, name):
        button = QPushButton(glyph, objectName="gear", toolTip=name)
        button.setAccessibleName(name)
        button.setCursor(Qt.ArrowCursor)
        return button

    def _start_page(self):
        """Lo que se ve sin páginas abiertas: los favoritos."""
        page = QWidget(objectName="plain")
        box = QVBoxLayout(page)
        box.addStretch()
        self.note = label("Elige una página. El navegador ocupa memoria solo mientras está abierto.",
                          "muted")
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        box.addSpacing(8)
        self.shortcuts = QGridLayout()
        self.shortcuts.setSpacing(8)
        box.addLayout(self.shortcuts)
        box.addStretch()
        return page

    def _fill_shortcuts(self):
        clear(self.shortcuts)
        for index, (name, url) in enumerate(self.favorites):
            button = QPushButton(name.replace("&", "&&"), toolTip=url)
            button.setMinimumHeight(40)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            button.clicked.connect(lambda _=False, u=url: self.open(u))
            self.shortcuts.addWidget(button, index // 3, index % 3)

    # --- Pestañas ---
    @property
    def view(self):
        """Página que se está viendo, o None."""
        current = self.pages.currentWidget()
        return current if current in self._views else None

    def show_page(self, url, purpose):
        """Abre `url` en la pestaña de ese uso (guía, wiki…), para no llenarlas."""
        view = next((v for v in self._views if v.property("purpose") == purpose), None)
        if view is None and len(self._views) >= MAX_TABS:
            view = next((v for v in reversed(self._views) if v not in self._music_views()), None)
        if view:
            view.setProperty("purpose", purpose)
            view.load(QUrl(url))
            self._show(view)
        else:
            self.open(url, purpose)

    def open(self, url, purpose=""):
        """Abre `url` en otra pestaña."""
        if len(self._views) + len(self._waiting) >= MAX_TABS:
            self.overlay.say(f"Hay {MAX_TABS} pestañas abiertas. Cierra alguna para abrir otra.")
            return
        if self._views:
            self._load(url, purpose)
            return
        self._waiting.append((url, purpose))
        if len(self._waiting) == 1:
            self.note.setText("Abriendo la página…")
            # La primera vez tarda uno o varios segundos: antes se muestra el aviso
            QTimer.singleShot(60, self._start)

    def _start(self):
        waiting, self._waiting = self._waiting, []
        for url, purpose in waiting:
            self._load(url, purpose)
        if waiting:
            self.started.emit()

    def _load(self, url, purpose):
        view = self._add()
        view.setProperty("purpose", purpose)
        view.load(QUrl(url))

    def _add(self):
        # Las páginas se dibujan sin la GPU, para no quitársela al juego
        os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
        # Se importa aquí para no cargar el navegador hasta que haga falta
        from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView
        import adblocker

        if self._profile is None:
            folder = config.PATH.parent / "navegador"
            self._profile = QWebEngineProfile("navegador", self)
            self._profile.setPersistentStoragePath(str(folder))
            self._profile.setCachePath(str(folder / "cache"))
            self._profile.setHttpCacheMaximumSize(100 * 2 ** 20)
            self._blocker = adblocker.AdBlocker(self, self.ads_allowed)
            self._interceptor = adblocker.install(self._profile, self._blocker)
        view = QWebEngineView()
        page = adblocker.Page(self._profile, view, self._blocker)
        view.setPage(page)
        view.setCursor(Qt.ArrowCursor)
        settings = page.settings()
        settings.setAttribute(QWebEngineSettings.PlaybackRequiresUserGesture, False)
        settings.setAttribute(QWebEngineSettings.FullScreenSupportEnabled, True)
        page.fullScreenRequested.connect(lambda request: request.accept())  # llena el widget
        page.newWindowRequested.connect(self._new_window)
        # Se aplaza: no se puede borrar una página desde su propia señal
        page.windowCloseRequested.connect(
            lambda: QTimer.singleShot(0, lambda: self._close(view)))
        page.renderProcessTerminated.connect(
            lambda *_: QTimer.singleShot(0, lambda: self._crashed(view)))
        view.loadFinished.connect(lambda loaded: self._finished(view, loaded))
        view.urlChanged.connect(lambda _: self._refresh())
        view.titleChanged.connect(lambda _: self._refresh())
        self._views.append(view)
        self.pages.addWidget(view)
        self._show(view)
        return view

    def _new_window(self, request):
        """Los enlaces que piden otra ventana se abren en una pestaña."""
        if len(self._views) >= MAX_TABS:
            self.view.load(request.requestedUrl())
        else:
            request.openIn(self._add().page())

    def _show(self, view):
        self.address.clearFocus()
        self.pages.setCurrentWidget(view)
        self._refresh()

    def _close(self, view):
        if view not in self._views:
            return
        index = self._views.index(view)
        was_current = view is self.view
        self._views.remove(view)
        self.pages.removeWidget(view)
        view.hide()
        page = view.page()
        view.setPage(None)
        page.deleteLater()
        view.deleteLater()
        if self._views:
            if was_current:
                self.pages.setCurrentWidget(self._views[min(index, len(self._views) - 1)])
        else:
            self.pages.setCurrentIndex(0)
            self.note.setText("Elige una página. El navegador ocupa memoria solo mientras está "
                              "abierto.")
        self._refresh()

    def _crashed(self, view):
        if view in self._views:
            self._close(view)
            self.overlay.say("Una página del navegador dejó de funcionar y se cerró.")

    def unload(self):
        """Cierra todas las páginas y devuelve su memoria."""
        self._waiting = []
        for view in list(self._views):
            self._close(view)

    def _finished(self, view, loaded):
        self._refresh()
        if not loaded and view is self.view and self.isVisible():
            self.overlay.say("La página no terminó de cargar. Comprueba la dirección y la conexión.")

    # --- Barra ---
    def current_url(self):
        return self._url()

    def _url(self):
        return self.view.url().toString() if self.view else ""

    def _go(self):
        url = address(self.address.text())
        if not url:
            return
        self.address.clearFocus()
        if self.view:
            self.view.setFocus()
            self.view.load(QUrl(url))
        else:
            self.open(url)

    def _edit_address(self):
        self.address.setFocus()
        self.address.selectAll()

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

    def _is_favorite(self):
        current = self._url().rstrip("/")
        return next((entry for entry in self.favorites if entry[1].rstrip("/") == current), None)

    def _toggle_favorite(self):
        entry = self._is_favorite()
        if entry:
            self.favorites.remove(entry)
        elif self.view:
            self.favorites.append([self.view.title() or self.view.url().host(), self._url()])
        self.favorites_changed.emit(self.favorites)
        self._refresh()

    def _ads_allowed(self):
        """Entradas que dejan pasar los anuncios en la página que se ve."""
        import adblocker  # con una página abierta ya está cargado
        return adblocker.site_allowed(self.ads_allowed, self.view.url().host())

    def _toggle_ads(self):
        import adblocker
        host = self.view.url().host()
        entries = self._ads_allowed()
        for entry in entries:
            self.ads_allowed.remove(entry)
        if host and not entries:
            self.ads_allowed.append(adblocker.site(host))
        self.ads_changed.emit(self.ads_allowed)
        self._refresh()
        self.view.reload()

    def _refresh_shield(self):
        import adblocker
        ready = bool(self.view and adblocker.adblock and self.view.url().host())
        blocking = ready and not self._ads_allowed()
        self.shield.setEnabled(ready)
        self.shield.setChecked(blocking)
        self.shield.setToolTip(
            "Bloqueador de anuncios sin instalar: ejecuta pip install -r requirements.txt"
            if not adblocker.adblock else
            "Bloqueando anuncios. Permitirlos en este sitio" if blocking else
            "Anuncios permitidos en este sitio. Bloquearlos")
        self.shield.setAccessibleName(self.shield.toolTip())

    def _open_menu(self):
        self.new_menu.fill("Nueva pestaña")
        for name, url in self.favorites:
            self.new_menu.row(name, False, lambda u=url: self._from_menu(u))
        self.new_menu.row("Buscar en Google", False, lambda: self._from_menu("https://www.google.com/"))
        self.new_menu.open_below(self.add)

    def _from_menu(self, url):
        self.new_menu.hide()
        self.open(url)

    def _refresh(self):
        """Pone al día pestañas y botones con la página que se ve."""
        view = self.view
        clear(self.tabs)
        for each in self._views:
            name = each.title() or each.url().host() or "Cargando…"
            tab = QPushButton(checkable=True, checked=each is view, toolTip=name)
            tab.setAccessibleName(name)
            tab.setCursor(Qt.ArrowCursor)
            # Tras terminar el clic: al mostrarla se rehacen las pestañas
            tab.clicked.connect(lambda _=False, v=each: QTimer.singleShot(0, lambda: self._show(v)))
            self.tabs.addWidget(tab)
        self.add = self._icon(ADD, "Nueva pestaña")
        self.add.clicked.connect(self._open_menu)
        self.tabs.addWidget(self.add)
        self.tabs.addStretch()
        if view:
            shut = self._icon(CLOSE, "Cerrar esta pestaña")
            shut.clicked.connect(lambda: QTimer.singleShot(0, lambda: self._close(view)))
            self.tabs.addWidget(shut)
        else:
            self._fill_shortcuts()
        self._fit_tabs()
        self.back.setEnabled(bool(view and view.history().canGoBack()))
        self.forward.setEnabled(bool(view and view.history().canGoForward()))
        for button in (self.reload, self.star, self.outside):
            button.setEnabled(view is not None)
        if view:
            self._refresh_shield()
        else:  # sin páginas no hace falta cargar el navegador
            self.shield.setEnabled(False)
            self.shield.setChecked(False)
            self.shield.setToolTip("Bloqueador de anuncios")
        starred = bool(self._is_favorite())
        self.star.setText(STARRED if starred else STAR)
        self.star.setToolTip("Quitar de favoritos" if starred else "Añadir a favoritos")
        self.star.setAccessibleName(self.star.toolTip())
        if not self.address.hasFocus():
            self.address.setText(self._url())
            self.address.setCursorPosition(0)
        if self._music_views():
            self._poll.start()
        else:
            self._poll.stop()
            self.now = None
            self.keys.stop()
        self._show_header()

    def _fit_tabs(self):
        """Reparte el ancho entre las pestañas y recorta sus nombres."""
        count = len(self._views)
        room = min(120, (self.width() - 120) // max(1, count) - 31)
        for index in range(count):
            tab = self.tabs.itemAt(index).widget()
            tab.setText(tab.fontMetrics().elidedText(
                tab.toolTip(), Qt.ElideRight, max(12, room)).replace("&", "&&"))

    # --- Música ---
    def _music_views(self):
        return [view for view in self._views if view.url().host() == MUSIC_HOST]

    def _read_music(self):
        views = self._music_views()
        if views:
            # Con varias abiertas, la primera
            views[0].page().runJavaScript(READ_MUSIC, self._got_music)

    def _got_music(self, text):
        before = self.now
        try:
            title, artist, duration, position, playing = json.loads(text)
            self.now = NowPlaying(Track(str(title).strip(), str(artist).strip(), round(duration)),
                                  bool(playing), float(position), time.monotonic())
        except (TypeError, ValueError):
            self.now = None
        if not self._music_views():  # se cerró mientras respondía
            self.now = None
        if self.now and self.now.track.known:
            self.keys.show(self.now)
        if (before and (before.track, before.playing)) != (
                self.now and (self.now.track, self.now.playing)):
            self._show_header()

    def _control(self, action):
        for view in self._music_views()[:1]:
            view.page().runJavaScript(MUSIC_ACTIONS[action])

    def _key_pressed(self, name):
        # En un anuncio, Windows no sabe si está en pausa y la tecla solo puede alternar
        self._control("toggle" if self.now is None and name in ("play", "pause") else name)

    # --- Ventana ---
    def _show_header(self):
        music = self.editing and bool(self._music_views())
        for button in self.music:
            button.setVisible(music)
        playing = bool(self.now and self.now.playing)
        self.music[1].setText(PAUSE if playing else PLAY)
        self.finish.setVisible(self.editing and bool(self._views))
        shown = [*self.music * music, self.gear, self.pin, *[self.finish] * bool(self._views)]
        room = self.width() - 40 - sum(button.sizeHint().width() + 10 for button in shown)
        text = f"{self.now.track.title} · {self.now.track.artist}" if self.now else "Navegador"
        self.title.setText(self.title.fontMetrics().elidedText(text, Qt.ElideRight, max(50, room)))
        self.title.setToolTip(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_poll"):  # aún no, al construirse
            self._fit_tabs()
            self._show_header()

    def set_editing(self, editing):
        super().set_editing(editing)
        # Fijado solo queda la página
        self.title.setVisible(editing)
        self.bar.setVisible(editing)
        self._show_header()

    def apply(self, visible, editing, click_through):
        # Fijado pero sin páginas no hay nada que enseñar sobre el juego
        wanted = editing or bool(self._views or self._waiting)
        super().apply(visible and wanted, editing, click_through)

    def paintEvent(self, event):
        if self.editing:
            super().paintEvent(event)

    def set_opacities(self, _background, content):
        """El navegador no admite el efecto de opacidad de los demás widgets."""
        super().set_opacities(1, 1)
        self.setWindowOpacity(content)
