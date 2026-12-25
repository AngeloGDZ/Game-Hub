"""Launcher: ventana propia con los juegos de todas las bibliotecas, su ficha y las cuentas."""
import os
import threading
import time
from datetime import datetime

from PySide6.QtCore import (
    QAbstractListModel, QByteArray, QEvent, QModelIndex, QRect, QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (
    QColor, QGuiApplication, QKeySequence, QPainter, QPainterPath, QPen, QShortcut)
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListView, QProgressBar, QPushButton,
    QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

import accounts
import library
import winpin
from covers import ACCENT, AVATAR, Avatars, Covers
from filters import FilterPanel, spanish, traits
from ui import BACKGROUND, STYLE, Panel, clear, label, row_button, scroll_column

COVER = QSize(150, 225)
CARD = QSize(166, 262)
BIG_COVER = QSize(200, 300)
VIEWS = {"installed": "Instalados", "missing": "No instalados", "favorites": "Favoritos",
         "all": "Todos", "excluded": "Excluidos"}
SORTS = {"recent": "Recientes", "name": "Nombre", "played": "Más jugados",
         "newest": "Más nuevos", "score": "Mejor nota"}
ROOMY = 1180  # ancho desde el que caben a la vez los filtros y la ficha
REREAD = 30  # segundos mínimos entre lecturas al volver a la ventana

LAUNCHER_STYLE = STYLE + f"""
QWidget#launcher {{ background: {BACKGROUND}; }}
QWidget#side {{ background: #171f23; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item:hover {{ background: #28333a; border-radius: 5px; }}
QPushButton#play {{ background: {ACCENT}; color: #17130a; font-size: 15px; font-weight: 600; padding: 10px; }}
QPushButton#play:hover {{ background: #ffc861; }}
"""


def hours(minutes):
    return f"{max(1, round(minutes / 60))} h"


class GameModel(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.games = []

    def show(self, games):
        self.beginResetModel()
        self.games = games
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.games)

    def data(self, index, role=Qt.DisplayRole):
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole, Qt.ToolTipRole):
            return self.games[index.row()].title
        return None


class CardDelegate(QStyledItemDelegate):
    def __init__(self, launcher):
        super().__init__(launcher)
        self.launcher = launcher
        self.width = CARD.width()  # crece para repartir el espacio que sobra
        self.covers = Covers(COVER)
        self.avatars = Avatars()

    def sizeHint(self, _option, _index):
        return QSize(self.width, CARD.height())

    def paint(self, painter, option, index):
        game = index.model().games[index.row()]
        cover = QRect(option.rect.x() + (option.rect.width() - COVER.width()) // 2,
                      option.rect.y() + 6, COVER.width(), COVER.height())
        hover = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)
        bright = game.installed or hover or selected
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        image = self.covers.get(game.cover, painter.device().devicePixelRatioF()) \
            if game.cover else None
        if image:
            painter.setOpacity(1 if bright else .5)
            painter.drawPixmap(cover, image)
            painter.setOpacity(1)
        else:
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(cover), 8, 8)
            painter.fillPath(shape, QColor("#28333a"))
        if not game.cover:
            painter.setPen(QColor("#e6ecea"))
            painter.drawText(cover.adjusted(8, 34, -8, -34),
                             Qt.AlignCenter | Qt.TextWordWrap, game.title)

        stores = list(dict.fromkeys(library.STORES[c.store] for c in game.copies))
        text = stores[0] + (f" +{len(stores) - 1}" if len(stores) > 1 else "")
        self._badge(painter, cover.left() + 5, cover.bottom() - 25, text)
        account = self.launcher.steam_account(game)
        if account:
            self.avatars.draw(painter, cover.right() - AVATAR - 4, cover.bottom() - AVATAR - 4,
                              account)
        if self.launcher.is_favorite(game):
            self._badge(painter, cover.left() + 5, cover.top() + 5, "★", ACCENT)
        if hover or selected:
            painter.setPen(QPen(QColor(ACCENT if selected else "#b4c0be"), 3 if selected else 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(cover), 8, 8)
        painter.setPen(QColor("#e6ecea" if bright else "#b4c0be"))
        line = QRect(cover.x(), cover.bottom() + 6, cover.width(), 20)
        painter.drawText(line, Qt.AlignCenter,
                         painter.fontMetrics().elidedText(game.title, Qt.ElideRight, line.width()))
        painter.restore()

    @staticmethod
    def _badge(painter, x, y, text, color="#ffffff"):
        rect = QRect(x, y, painter.fontMetrics().horizontalAdvance(text) + 12, 20)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(18, 24, 27, 225))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QColor(color))
        painter.drawText(rect, Qt.AlignCenter, text)


class GameGrid(QListView):
    typed = Signal(object)  # tecla que va al buscador
    picked = Signal(object)  # juego seleccionado
    options = Signal(object, QRect)  # clic derecho: juego y su tarjeta en pantalla

    def __init__(self, model, delegate):
        super().__init__(objectName="plain")
        self.setModel(model)
        self.setItemDelegate(delegate)
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)  # las columnas no bailan
        self.setFrameShape(QListView.NoFrame)
        self.verticalScrollBar().setSingleStep(40)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_Hover)
        self.viewport().setAutoFillBackground(False)
        delegate.covers.loaded.connect(self.viewport().update)

    def resizeEvent(self, event):
        width = event.size().width() - 1
        self.itemDelegate().width = max(CARD.width(), width // max(1, width // CARD.width()))
        self.scheduleDelayedItemsLayout()
        super().resizeEvent(event)

    def currentChanged(self, current, previous):
        super().currentChanged(current, previous)
        if current.isValid():
            self.picked.emit(self.model().games[current.row()])

    def contextMenuEvent(self, event):
        index = self.indexAt(event.pos())
        if index.isValid():
            self.setCurrentIndex(index)
            rect = self.visualRect(index)
            self.options.emit(self.model().games[index.row()],
                              QRect(self.viewport().mapToGlobal(rect.topLeft()), rect.size()))

    def keyPressEvent(self, event):
        plain = not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier)
        if event.key() == Qt.Key_Backspace or (
                plain and event.text().strip() and event.text().isprintable()):
            self.typed.emit(event)
        else:
            super().keyPressEvent(event)


class SearchBox(QLineEdit):
    leave = Signal()

    def __init__(self):
        super().__init__(placeholderText="Buscar en todas tus bibliotecas", clearButtonEnabled=True)
        self.setAccessibleName("Buscar juegos")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Down:
            self.leave.emit()
        elif event.key() == Qt.Key_Escape and self.text():
            self.clear()
        else:
            super().keyPressEvent(event)


class Launcher(QWidget):
    remembered = Signal(str, object)  # preferencia y valor
    library_read = Signal(object, object)  # cuentas y juegos
    achievements_requested = Signal(object)  # progreso del juego
    _scanned = Signal(object, object)

    def __init__(self, config):
        super().__init__(None, Qt.Window)
        self.setObjectName("launcher")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("Game Hub · Juegos")
        self.setStyleSheet(LAUNCHER_STYLE)
        self.setMinimumSize(900, 560)
        self.favorites = set(config["favorites"])  # claves de copias: "steam_730"
        self.excluded = set(config["excluded"])  # como los favoritos
        self.choices = dict(config["choices"])  # copia elegida para un juego -> cuenta, o ""
        self.sort = config["launcher_sort"] if config["launcher_sort"] in SORTS else "recent"
        self._geometry = config["launcher_geometry"]
        self.games = []
        self.traits = {}  # juego (por identidad) -> lo que miran los filtros
        self.progress = {}  # clave de copia -> progresos, uno por cuenta
        self.known = accounts.Accounts()
        self.view, self.source = "installed", ("", "")  # tienda y cuenta del filtro
        self.selected = None
        self._scanning = False
        self._read_at = 0.0

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._sidebar())
        self.filters = FilterPanel()
        self.filters.changed.connect(lambda: self._show())
        self.filters.hide()
        root.addWidget(self.filters)
        root.addWidget(self._main(), 1)
        root.addWidget(self._details())
        self.popup = Panel(self, "Juegos")
        self._message_timer = QTimer(self, singleShot=True, interval=8000)
        self._message_timer.timeout.connect(self.message_bar.hide)
        self._scanned.connect(self._loaded)
        QShortcut(QKeySequence.Find, self, self.search.setFocus)
        QShortcut(QKeySequence.Refresh, self, self.reload)

    # --- Construcción ---
    def _sidebar(self):
        side = QWidget(objectName="side")
        side.setAttribute(Qt.WA_StyledBackground)
        side.setFixedWidth(220)
        box = QVBoxLayout(side)
        box.setContentsMargins(14, 16, 14, 16)
        box.setSpacing(8)
        box.addWidget(label("Juegos", "title"))
        views = QWidget(objectName="plain")
        column = QVBoxLayout(views)
        column.setContentsMargins(0, 0, 0, 6)
        column.setSpacing(6)
        self.view_buttons = {}
        for key, name in VIEWS.items():
            button = row_button(name, key == self.view)
            button.setAutoExclusive(True)
            button.clicked.connect(lambda _=False, k=key: self._set_view(k))
            self.view_buttons[key] = button
            column.addWidget(button)
        box.addWidget(views)
        box.addWidget(label("Bibliotecas", "muted"))
        area, self.sources = scroll_column()
        box.addWidget(area, 1)
        self.accounts_box = QVBoxLayout()
        self.accounts_box.setSpacing(6)
        box.addLayout(self.accounts_box)
        return side

    def _main(self):
        page = QWidget(objectName="plain")
        box = QVBoxLayout(page)
        box.setContentsMargins(16, 16, 6, 8)
        box.setSpacing(10)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 10, 0)
        self.search = SearchBox()
        self.search.textChanged.connect(lambda: self._show())
        self.search.returnPressed.connect(self._play_found)
        self.search.leave.connect(lambda: self.grid.setFocus())
        self.count = label("", "muted")
        self.sort_button = QPushButton(toolTip="Orden de los juegos")
        self.sort_button.clicked.connect(self._open_sorts)
        self.filter_button = QPushButton("Filtros", checkable=True)
        self.filter_button.toggled.connect(self._show_filters)
        self.unfilter = QPushButton("Quitar filtros")
        self.unfilter.clicked.connect(self.filters.clear)
        self.unfilter.hide()
        bar.addWidget(self.search, 1)
        bar.addWidget(self.filter_button)
        bar.addWidget(self.unfilter)
        bar.addWidget(self.count)
        bar.addWidget(self.sort_button)
        box.addLayout(bar)
        self.model = GameModel(self)
        self.grid = GameGrid(self.model, CardDelegate(self))
        self.grid.typed.connect(self._type)
        self.grid.picked.connect(self._pick)
        self.grid.options.connect(self._open_options)
        self.grid.activated.connect(lambda index: self.play(self.model.games[index.row()]))
        box.addWidget(self.grid, 1)
        self.empty = label("Buscando tus juegos…", "muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        box.addWidget(self.empty, 1)
        self.grid.hide()
        self.message = label("", "status")
        self.message.setWordWrap(True)
        self.undo = QPushButton("Deshacer")
        self.undo.clicked.connect(self._undo)
        self.message_bar = QWidget(objectName="plain")
        row = QHBoxLayout(self.message_bar)
        row.setContentsMargins(0, 0, 10, 0)
        row.addWidget(self.message, 1)
        row.addWidget(self.undo)
        self.message_bar.hide()
        box.addWidget(self.message_bar)
        return page

    def _details(self):
        area, self.details = scroll_column()
        self.details_area = area
        area.setFixedWidth(280)
        area.setObjectName("side")
        self.details.setContentsMargins(16, 16, 12, 16)
        self.details.setSpacing(8)
        self.big_covers = Covers(BIG_COVER, 10)
        self.big_covers.loaded.connect(self._paint_cover)
        self.picture = None
        return area

    # --- Ventana ---
    def open(self):
        if not self.isVisible():
            self._restore_place()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        winpin.dark_title(int(self.winId()))
        self.show()
        self.raise_()
        self.activateWindow()
        self.grid.setFocus()
        self.reload()

    def _restore_place(self):
        if self._geometry and self.restoreGeometry(
                QByteArray.fromBase64(self._geometry.encode())):
            return
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(QSize(1320, 820).boundedTo(area.size() * .92))
        self.move(area.center() - self.rect().center())

    def place(self):
        """Tamaño y posición, para guardarlos."""
        if self.isVisible():
            self._geometry = bytes(self.saveGeometry().toBase64()).decode()
        return self._geometry

    def closeEvent(self, event):
        """Cerrar la ventana no cierra Game Hub: libera las portadas y se queda en segundo plano."""
        self.remembered.emit("launcher_geometry", self.place())
        self.grid.itemDelegate().covers.clear()
        self.big_covers.clear()
        super().closeEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow() and self._read_at:
            if time.monotonic() - self._read_at > REREAD:
                self.reload()  # puede haberse instalado algo mientras tanto
            else:
                self._refresh_accounts()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _show_filters(self, shown):
        self.filters.setVisible(shown)
        self.unfilter.setVisible(bool(self.filters.active) and not shown)
        self._fit()

    def _fit(self):
        self.details_area.setVisible(self.filters.isHidden() or self.width() >= ROOMY)

    def say(self, text, undo=None):
        self.message.setText(text)
        self._undo_action = undo
        self.undo.setVisible(undo is not None)
        self.message_bar.show()
        self._message_timer.start()

    def _undo(self):
        self.message_bar.hide()
        self._undo_action()

    # --- Datos ---
    def reload(self):
        """Vuelve a leer las bibliotecas sin detener la interfaz."""
        if not self._scanning:
            self._scanning = True
            threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self):
        known, games = accounts.Accounts(), None
        try:
            known = accounts.load()
            games = library.scan(known)
        finally:
            try:
                self._scanned.emit(known, games)
            except (RuntimeError, TypeError):
                pass  # la aplicación se está cerrando

    def _loaded(self, known, games):
        self._scanning = False
        self._read_at = time.monotonic()
        if games is None:
            if not self.games:
                self.empty.setText("No se pudieron leer tus bibliotecas.")
            return
        self.known, self.games = known, games
        self.grid.itemDelegate().avatars.clear()
        self._read_traits()
        self._fill_sources()
        self._fill_accounts()
        self._show(keep_place=True)
        self.library_read.emit(known, games)

    def set_progress(self, found):
        """Progreso de los logros, para la ficha de cada juego."""
        self.progress = {}
        for item in found:
            self.progress.setdefault(item.key, []).append(item)
        self._read_traits()
        self._show(keep_place=True)
        self._fill_details()

    def _read_traits(self):
        self.traits = {id(game): traits(game, [
            p for c in game.copies for p in self.progress.get(c.key, [])]) for game in self.games}
        self.filters.set_library(list(self.traits.values()))

    # --- Lista ---
    def _matches(self, game):
        store, account = self.source
        return not store or any(
            c.store == store and (not account or account in c.owners) for c in game.copies)

    def _show(self, keep_place=False):
        text = library.simplify(self.search.text())
        games = [g for g in self.games if self._matches(g)
                 and self.is_excluded(g) == (self.view == "excluded")]
        if text:  # la búsqueda mira en todos, no solo en los instalados
            games = [g for g in games if text in g.search]
        elif self.view == "installed":
            games = [g for g in games if g.installed]
        elif self.view == "missing":
            games = [g for g in games if not g.installed]
        elif self.view == "favorites":
            games = [g for g in games if self.is_favorite(g)]
        self.filters.show_counts([self.traits[id(g)] for g in games])
        games = [g for g in games if self.filters.matches(self.traits[id(g)])]
        active = self.filters.active
        self.filter_button.setText(f"Filtros ({active})" if active else "Filtros")
        self.unfilter.setVisible(bool(active) and self.filters.isHidden())
        order = {"recent": lambda g: (not g.installed, not self.is_favorite(g), -g.played),
                 "name": lambda g: (), "played": lambda g: (-g.minutes,),
                 "newest": lambda g: (-g.year,), "score": lambda g: (-g.score,)}[self.sort]
        games.sort(key=lambda g: (
            not (text and g.search.startswith(text)), *order(g), g.title.lower()))
        self.count.setText(f"{len(games)} juego{'' if len(games) == 1 else 's'}")
        self.sort_button.setText(f"Orden: {SORTS[self.sort]}")
        place = self.grid.verticalScrollBar().value() if keep_place else 0
        self.model.show(games)
        self.grid.setVisible(bool(games))
        self.empty.setVisible(not games)
        self.grid.doItemsLayout()
        self._restore_selection(games, first=bool(text) and not keep_place)
        self.grid.verticalScrollBar().setValue(place)
        if not games:
            self.empty.setText(
                "Buscando tus juegos…" if self._scanning and not self.games
                else "Ningún juego cumple todos los filtros." if active
                else "Ningún juego coincide con la búsqueda." if text
                else "Aún no tienes favoritos. Añádelos desde la ficha de un juego."
                if self.view == "favorites"
                else "No has excluido ningún juego." if self.view == "excluded" else "No hay juegos que mostrar con este filtro.")

    def _restore_selection(self, games, first):
        """Sigue en el mismo juego aunque la lista se haya rehecho."""
        keys = {copy.key for copy in self.selected.copies} if self.selected else set()
        same = next((i for i, g in enumerate(games) if any(c.key in keys for c in g.copies)), None)
        row = 0 if first or same is None else same
        if games:
            self.grid.setCurrentIndex(self.model.index(row))
        else:
            self._pick(None)

    def _set_view(self, view):
        self.view = view
        self.search.clear()
        self._show()

    def _type(self, event):
        self.search.setFocus()
        self.search.event(event)

    def _play_found(self):
        if self.search.text() and self.selected and self.model.games:
            self.play(self.selected)

    def _open_sorts(self):
        self.popup.fill("Orden")

        def choose(key):
            self.sort = key
            self.remembered.emit("launcher_sort", key)
            self.popup.hide()
            self._show()
        for key, name in SORTS.items():
            self.popup.row(name, key == self.sort, lambda k=key: choose(k))
        self.popup.open_below(self.sort_button)

    def _fill_sources(self):
        counts = {}
        shown = [g for g in self.games if not self.is_excluded(g)]
        for game in shown:
            for key in {(c.store, owner) for c in game.copies for owner in ("", *c.owners)}:
                counts[key] = counts.get(key, 0) + 1
        rows = [(("", ""), f"Todas ({len(shown)})")]
        for store, name in library.STORES.items():
            if (store, "") not in counts:
                continue
            rows.append(((store, ""), f"{name} ({counts[store, '']})"))
            owners = [a for a in self.known.of(store) if (store, a.id) in counts]
            for account in owners if len(owners) > 1 else []:
                rows.append(((store, account.id), f"     {account.name} "
                                                  f"({counts[store, account.id]})"))
        if self.source not in [source for source, _ in rows]:
            self.source = "", ""
        clear(self.sources)
        for source, text in rows:
            button = row_button(text, source == self.source)
            button.setAutoExclusive(True)
            button.clicked.connect(lambda _=False, s=source: self._set_source(s))
            self.sources.addWidget(button)

    def _set_source(self, source):
        self.source = source
        self._show()

    # --- Cuentas ---
    def _refresh_accounts(self):
        self.known = accounts.load()  # la cuenta puede haber cambiado desde fuera
        self._fill_accounts()

    def _fill_accounts(self):
        clear(self.accounts_box)
        if self.known.all:
            self.accounts_box.addWidget(label("Cuenta en uso", "muted"))
        for store, name in library.STORES.items():
            if self.known.of(store):
                active = self.known.get(self.known.active.get(store))
                button = row_button(f"{name}: {active.name if active else 'otra'}", False)
                button.setCheckable(False)
                button.clicked.connect(lambda _=False, s=store, b=button: self._open_accounts(s, b))
                self.accounts_box.addWidget(button)

    def _open_accounts(self, store, button):
        self.popup.fill(f"Cuenta de {library.STORES[store]}")
        for account in self.known.of(store):
            current = self.known.active.get(store) == account.id

            def pick(account=account, current=current):
                self.popup.hide()
                if not current and self._can_switch(account) and self._start(
                        lambda: accounts.switch(account), "No se pudo cambiar de cuenta."):
                    self.say(f"Cambiando a {account.name}…")
                    QTimer.singleShot(6000, self._refresh_accounts)
            self.popup.row(account.name, current, pick)
        self.popup.open_below(button)

    def _can_switch(self, account):
        """Cambiar de cuenta cierra la tienda, y con ella podría cerrarse el juego."""
        if account.store == "steam":
            busy = accounts.steam_game_running()
        else:
            busy = accounts.running_game([c.folder for g in self.games for c in g.copies
                                          if c.store == account.store and c.folder])
        if busy:
            self.say(f"Tienes un juego de {library.STORES[account.store]} abierto. Ciérralo "
                     f"antes de cambiar a la cuenta {account.name}.")
        return not busy

    # --- Preferencias por juego ---
    def is_favorite(self, game):
        return any(copy.key in self.favorites for copy in game.copies)

    def _toggle_favorite(self, game):
        if self.is_favorite(game):
            self.favorites -= {copy.key for copy in game.copies}
        else:
            self.favorites.add(game.copies[0].key)
        self.remembered.emit("favorites", sorted(self.favorites))
        self._show(keep_place=True)
        self._fill_details()

    def is_excluded(self, game):
        return any(copy.key in self.excluded for copy in game.copies)

    def _exclude(self, game, excluded=True):
        """Lo quita de la lista, o lo devuelve. No desinstala ni borra nada."""
        keys = {copy.key for copy in game.copies}
        self.excluded = self.excluded | keys if excluded else self.excluded - keys
        self.remembered.emit("excluded", sorted(self.excluded))
        self._fill_sources()
        self._show(keep_place=True)
        self._fill_details()
        self.say(f"{game.title} {'excluido' if excluded else 'vuelve a la lista'}.",
                 lambda: self._exclude(game, not excluded))

    def _open_options(self, game, card):
        self.popup.fill(game.title)

        def option(text, action):
            def run():
                self.popup.hide()
                action()
            return text, run
        self.popup.buttons(
            option("Jugar" if game.installed else "Ver en la tienda", lambda: self.play(game)),
            option(self._favorite_text(game), lambda: self._toggle_favorite(game)),
            option(self._exclude_text(game),
                   lambda: self._exclude(game, not self.is_excluded(game))))
        self.popup.open_beside(card)

    def _favorite_text(self, game):
        return "Quitar de favoritos" if self.is_favorite(game) else "Añadir a favoritos"

    def _exclude_text(self, game):
        return "Volver a mostrar" if self.is_excluded(game) else "Excluir de la lista"

    def selection(self, game):
        """(copia, cuenta) con las que se abrirá. La cuenta es None si no se gestiona."""
        copy = next((c for c in game.copies if c.key in self.choices), game.copies[0])
        if game.installed and not copy.installed:  # ya no está instalada
            copy = game.copies[0]
        options = self.known.of(copy.store)
        ids = [account.id for account in options]
        active = self.known.active.get(copy.store)
        for candidate in (self.choices.get(copy.key), self.known.profiles.get(copy.key),
                          active if active in copy.owners or not copy.owners else None,
                          *copy.owners, active):
            if candidate in ids:
                return copy, self.known.get(candidate)
        return copy, None

    def steam_account(self, game):
        """Cuenta de Steam a la que pertenece el juego: si está en varias, con la que se abre."""
        copy, account = self.selection(game)
        if copy.store != "steam" or not account:
            return None
        assigned = self.choices.get(copy.key) or self.known.profiles.get(copy.key)
        return account if account.id in copy.owners or account.id == assigned else None

    def _choose_copy(self, game, copy, account):
        for other in game.copies:
            self.choices.pop(other.key, None)
        self.choices[copy.key] = account.id if account else ""
        self.remembered.emit("choices", self.choices)
        self._fill_details()
        self.grid.viewport().update()

    # --- Abrir ---
    def play(self, game):
        """Juega, cambiando antes de cuenta si hace falta; sin instalar, abre su ficha en la tienda."""
        self.known = accounts.load()
        copy, account = self.selection(game)
        managed = copy.installed and account
        if managed and self.known.active.get(copy.store) != account.id \
                and not self._can_switch(account):
            return
        action = (lambda: accounts.launch(copy.store, copy.id, account)) if managed else copy.open
        if self._start(action, f"No se pudo abrir {copy.title}.") and copy.installed:
            self.showMinimized()

    def _start(self, action, problem):
        try:
            action()
        except OSError:
            self.say(problem)
            return False
        return True

    # --- Ficha ---
    def _pick(self, game):
        if game is not self.selected:
            self.selected = game
            self._fill_details()
            self.details_area.verticalScrollBar().setValue(0)

    def _paint_cover(self):
        if self.picture and self.selected and self.selected.cover:
            image = self.big_covers.get(self.selected.cover, self.devicePixelRatioF())
            if image:
                image.setDevicePixelRatio(self.devicePixelRatioF())
                self.picture.setPixmap(image)

    def _fill_details(self):
        clear(self.details)
        self.picture = None
        game = self.selected
        if not game:
            return
        if game.cover:
            self.picture = QLabel(alignment=Qt.AlignCenter)
            self.picture.setFixedHeight(BIG_COVER.height())
            self.details.addWidget(self.picture)
            self._paint_cover()
        self._note(game.title, "heading")
        facts = [f"{hours(game.minutes)} jugadas"] if game.minutes else []
        if game.played:
            facts.append(f"última vez el {datetime.fromtimestamp(game.played):%d/%m/%Y}")
        if facts:
            self._note(" · ".join(facts))

        about = [str(game.year)] if game.year else []
        about += game.developers[:1]
        if game.score:
            about.append(f"nota {game.score:.0f}")
        for text in (" · ".join(about), ", ".join(spanish(game.genres[:4]))):
            if text:
                self._note(text)

        chosen, account = self.selection(game)
        play = QPushButton("Jugar" if game.installed else "Ver en Steam"
                           if chosen.store == "steam" else "Ver en GOG Galaxy", objectName="play")
        play.clicked.connect(lambda: self.play(game))
        self.details.addWidget(play)
        self.details.addWidget(self._game_buttons(game))
        self._add_progress(chosen, account)

        rows = []
        for copy in game.copies:
            if game.installed and not copy.installed:
                continue
            for option in (self.known.of(copy.store) if copy.installed else []) or [None]:
                text = library.STORES[copy.store] + (f" · {option.name}" if option else "")
                if option and copy.owners.get(option.id):
                    text += f"  ({hours(copy.owners[option.id])})"
                rows.append((text, copy is chosen and (option is None or option.id == (
                    account and account.id)), copy, option))
        self._note("Se abre con" if game.installed else "Lo tienes en")
        for text, selected, copy, option in rows:
            button = row_button(text, selected)
            button.clicked.connect(
                lambda _=False, c=copy, o=option: self._choose_copy(game, c, o))
            self.details.addWidget(button)
        others = [library.STORES[c.store] for c in game.copies if not c.installed]
        if game.installed and others:
            self._note("También lo tienes, sin instalar, en " + ", ".join(dict.fromkeys(others)))

        if chosen.installed:
            folder = QPushButton("Abrir carpeta")
            folder.clicked.connect(lambda: self._start(
                lambda: os.startfile(chosen.folder), "No se pudo abrir la carpeta."))
            self.details.addWidget(folder)

    def _game_buttons(self, game):
        favorite = QPushButton("★ Favorito" if self.is_favorite(game) else "☆ Favorito")
        favorite.setToolTip(self._favorite_text(game))
        favorite.clicked.connect(lambda: self._toggle_favorite(game))
        exclude = QPushButton("Recuperar" if self.is_excluded(game) else "Excluir")
        exclude.setToolTip(f"{self._exclude_text(game)}. No desinstala el juego.")
        exclude.clicked.connect(lambda: self._exclude(game, not self.is_excluded(game)))
        holder = QWidget(objectName="plain")
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        for button in (favorite, exclude):
            row.addWidget(button, 1)
        return holder

    def _note(self, text, name="muted"):
        note = label(text, name)
        note.setWordWrap(True)
        self.details.addWidget(note)

    def _add_progress(self, copy, account):
        found = next((p for p in self.progress.get(copy.key, []) if p.total and (
            not p.account or (account and p.account.id == account.id))), None)
        if not found:
            return
        self._note(f"{found.done} de {found.total} logros · {found.percent} %")
        bar = QProgressBar(textVisible=False, maximum=found.total, value=found.done)
        self.details.addWidget(bar)
        button = QPushButton("Ver logros")
        button.clicked.connect(lambda: self.achievements_requested.emit(found))
        self.details.addWidget(button)
