"""Widget de logros: progreso de cada juego, lo que falta y dónde buscar una guía."""
import os
import threading

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QListView, QProgressBar, QPushButton, QStyle,
    QStyledItemDelegate, QVBoxLayout, QWidget)

import accounts
import achievements
import library
from covers import ACCENT, AVATAR, Avatars, Covers
from ui import HubWidget, Panel, SearchField, label

VIEWS = {"all": "Todos", "started": "En curso", "completed": "Completados"}
TEXT, MUTED = QColor("#e6ecea"), QColor("#b4c0be")
CARD, CARD_HOVER = QColor("#232d33"), QColor("#2c3940")
DONE = QColor("#8bd450")
THUMB = QSize(36, 54)
SLOW_CHECK = 15  # segundos entre búsquedas de juegos que no son de Steam


def _count(value):
    return f"{value:,.0f}".replace(",", " ")


class _Rows(QAbstractListModel):
    def __init__(self, items, parent):
        super().__init__(parent)
        self.items = items

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            item = self.items[index.row()]
            return getattr(item, "title", None) or item.name
        return None


class RowList(QListView):
    """Lista de filas dibujadas, ligera aunque un juego tenga cientos de logros."""
    chosen = Signal(object, QRect)  # elemento y rectángulo de su fila en pantalla

    def __init__(self, delegate):
        super().__init__(objectName="plain")
        self.setItemDelegate(delegate)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.verticalScrollBar().setSingleStep(24)
        self.viewport().setAttribute(Qt.WA_Hover)
        self.viewport().setAutoFillBackground(False)
        self.viewport().setCursor(Qt.ArrowCursor)
        self._pressed = None
        self.show_items([])

    def show_items(self, items, keep_place=False):
        place = self.verticalScrollBar().value() if keep_place else 0
        old = self.model()
        self.setModel(_Rows(items, self))
        if old:
            old.deleteLater()
        self.doItemsLayout()
        self.verticalScrollBar().setValue(place)

    def mousePressEvent(self, event):
        self._pressed = self.indexAt(event.position().toPoint())

    def mouseReleaseEvent(self, event):
        index, pressed = self.indexAt(event.position().toPoint()), self._pressed
        self._pressed = None
        if event.button() == Qt.LeftButton and index.isValid() and index == pressed:
            rect = self.visualRect(index)
            self.chosen.emit(self.model().items[index.row()],
                             QRect(self.viewport().mapToGlobal(rect.topLeft()), rect.size()))

    def mouseDoubleClickEvent(self, event):
        self._pressed = None


class _RowDelegate(QStyledItemDelegate):
    HEIGHT = 74

    def sizeHint(self, _option, _index):
        return QSize(100, self.HEIGHT)

    def paint(self, painter, option, index):
        rect = option.rect.adjusted(0, 0, -6, -6)
        hover = bool(option.state & QStyle.State_MouseOver)
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.setPen(Qt.NoPen)
        painter.setBrush(CARD_HOVER if hover else CARD)
        painter.drawRoundedRect(rect, 8, 8)
        self.draw(painter, rect, index.model().items[index.row()], hover)
        painter.restore()

    @staticmethod
    def line(painter, rect, text, color=TEXT, bold=False, align=Qt.AlignLeft):
        font = painter.font()
        font.setBold(bold)
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(rect, align | Qt.AlignVCenter,
                         painter.fontMetrics().elidedText(text, Qt.ElideRight, rect.width()))


class GameRow(_RowDelegate):
    def __init__(self, parent):
        super().__init__(parent)
        self.covers = Covers(THUMB, 5)
        self.avatars = Avatars()

    def draw(self, painter, rect, game, _hover):
        thumb = QRect(QPoint(rect.x() + 8, rect.y() + 7), THUMB)
        image = self.covers.get(game.cover, painter.device().devicePixelRatioF()) \
            if game.cover else None
        if image:
            painter.drawPixmap(thumb, image)
        else:
            painter.setBrush(QColor("#35434b"))
            painter.drawRoundedRect(thumb, 5, 5)
        side = QRect(rect.right() - 58, rect.y(), 50, rect.height())
        left = thumb.right() + 11
        width = side.left() - left - 6
        complete = not game.missing
        self.line(painter, QRect(left, rect.y() + 8, width, 18), game.title, bold=True)
        note = "Completado" if complete else (
            f"Falta{'n' if game.missing > 1 else ''} {game.missing} de {game.total}")
        if game.store != "steam":
            note += f" · {library.STORES[game.store]}"
        self.line(painter, QRect(left, rect.y() + 27, width, 17), note, MUTED)
        bar = QRectF(left, rect.y() + 51, width, 6)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#35434b"))
        painter.drawRoundedRect(bar, 3, 3)
        if game.done:
            bar.setWidth(max(6, bar.width() * game.done / game.total))
            painter.setBrush(DONE if complete else QColor(ACCENT))
            painter.drawRoundedRect(bar, 3, 3)
        percent = side
        if game.account:
            self.avatars.draw(painter, side.right() - AVATAR, rect.y() + 32, game.account)
            percent = QRect(side.x(), rect.y() + 8, side.width(), 20)
        self.line(painter, percent, f"{game.percent} %", DONE if complete else TEXT, True,
                  Qt.AlignRight)


class AchievementRow(_RowDelegate):
    HEIGHT = 80

    def draw(self, painter, rect, item, hover):
        button = QRect(rect.right() - 62, rect.y() + 24, 54, 26)
        left = rect.x() + 12
        width = button.left() - left - 12
        self.line(painter, QRect(left, rect.y() + 7, rect.right() - left - 80, 18), item.name,
                  bold=True)
        if item.rarity:
            self.line(painter, QRect(rect.right() - 76, rect.y() + 6, 68, 16),
                      _rarity(item.rarity), MUTED, align=Qt.AlignRight)
        lines = self._wrap(item.description, painter.font(), width)
        if item.target > 1:
            lines = [f"{_count(min(item.value, item.target))} de {_count(item.target)}"] + lines
        self.line(painter, QRect(left, rect.y() + 28, width, 17), lines[0] if lines else "", MUTED)
        self.line(painter, QRect(left, rect.y() + 46, width, 17), " ".join(lines[1:]), MUTED)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(ACCENT) if hover else QColor("#35434b"))
        painter.drawRoundedRect(button.translated(0, 8), 6, 6)
        self.line(painter, button.translated(0, 8), "Guía", QColor("#17130a") if hover else TEXT,
                  align=Qt.AlignHCenter)

    @staticmethod
    def _wrap(text, font, width):
        """Primera línea completa y el resto, que se recorta al dibujarlo."""
        layout = QTextLayout(text, font)
        layout.setTextOption(QTextOption(Qt.AlignLeft))
        layout.beginLayout()
        line = layout.createLine()
        if not line.isValid():
            return []
        line.setLineWidth(width)
        cut = line.textLength()
        layout.endLayout()
        return [part for part in (text[:cut].strip(), text[cut:].strip()) if part]


def _rarity(percent):
    return f"{percent:.1f} %".replace(".", ",")


class AchievementsWidget(HubWidget):
    MINIMUM = QSize(400, 330)
    launched = Signal()
    remembered = Signal(str, object)
    progress_read = Signal(object)  # progreso de todos los juegos
    summary_requested = Signal(str, str)  # título y dirección
    _scanned = Signal(object, object)
    _playing_found = Signal(object)

    def __init__(self, overlay, view):
        super().__init__(overlay, "logros", "Logros", QSize(440, 600))
        self.overlay = overlay
        self.view = view if view in VIEWS else "all"
        self.account = ""  # filtro
        self.known = accounts.Accounts()
        self.copies = {}
        self.progress = []
        self.current = None  # juego cuyo detalle se ve
        self.playing = None  # juego en marcha
        self._running = None  # su clave
        self._schemas = achievements.Schemas()
        self._pending = None
        self._scanning = self._looking = False
        self._read_at = 0  # fecha del archivo que se está mostrando
        self._ticks = 0

        self.now = QPushButton(objectName="row")
        self.now.setCursor(Qt.ArrowCursor)
        self.now.clicked.connect(lambda: self.show_game(self.playing))
        self.box.addWidget(self.now)
        self.now.hide()
        self.box.addWidget(self._list_page(), 1)
        self.box.addWidget(self._game_page(), 1)
        self.game_page.hide()
        self.popup = Panel(overlay, "Logros")
        self._scanned.connect(self._loaded)
        self._playing_found.connect(self._found)

    @staticmethod
    def _page():
        page = QWidget(objectName="plain")
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(9)
        return page, box

    def _message(self, box):
        note = label("", "muted")
        note.setAlignment(Qt.AlignCenter)
        note.setWordWrap(True)
        box.addWidget(note, 1)
        note.hide()
        return note

    def _list_page(self):
        self.list_page, box = self._page()
        self.search = SearchField(self.overlay)
        self.search.textChanged.connect(lambda: self._show_list())
        box.addWidget(self.search)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.view_buttons = {}
        for key, name in VIEWS.items():
            button = QPushButton(name, checkable=True, autoExclusive=True, checked=key == self.view)
            button.clicked.connect(lambda _=False, k=key: self._set_view(k))
            self.view_buttons[key] = button
        self.account_button = QPushButton("Cuentas")
        self.account_button.clicked.connect(self._open_accounts)
        for button in (*self.view_buttons.values(), self.account_button):
            button.setCursor(Qt.ArrowCursor)
            row.addWidget(button)
        box.addLayout(row)
        self.games = RowList(GameRow(self))
        self.games.itemDelegate().covers.loaded.connect(self.games.viewport().update)
        self.games.chosen.connect(lambda game, _: self.show_game(game))
        box.addWidget(self.games, 1)
        self.empty = self._message(box)
        return self.list_page

    def _game_page(self):
        self.game_page, box = self._page()
        row = QHBoxLayout()
        back = QPushButton("‹ Todos los juegos")
        back.clicked.connect(self._show_games)
        self.guide = QPushButton("Guía del juego")
        self.guide.clicked.connect(lambda: self._open_guides(
            None, QRect(self.guide.mapToGlobal(QPoint(0, 0)), self.guide.size())))
        for button in (back, self.guide):
            button.setCursor(Qt.ArrowCursor)
        row.addWidget(back)
        row.addStretch()
        row.addWidget(self.guide)
        box.addLayout(row)
        self.game_title = label("", "heading")
        self.game_title.setWordWrap(True)
        self.game_note = label("", "muted")
        self.game_note.setWordWrap(True)
        self.bar = QProgressBar(textVisible=False)
        self.missing = RowList(AchievementRow(self))
        self.missing.chosen.connect(self._open_guides)
        for widget in (self.game_title, self.game_note, self.bar):
            box.addWidget(widget)
        box.addWidget(self.missing, 1)
        self.game_message = self._message(box)
        return self.game_page

    # --- Datos ---
    def reload(self, known, games):
        """Lee los logros en otro hilo, con la biblioteca recién leída."""
        self._pending = known, games
        if not self._scanning:
            self._scanning = True
            threading.Thread(target=self._scan, args=self._pending, daemon=True).start()
            self._pending = None

    def _scan(self, known, games):
        found = None
        try:
            found = achievements.scan(self._schemas, known, games)
        finally:
            try:
                self._scanned.emit((known, games), found)
            except RuntimeError:
                pass  # la aplicación se está cerrando

    def _loaded(self, source, found):
        self._scanning = False
        if self._pending:  # la biblioteca cambió mientras tanto
            self.reload(*self._pending)
        if found is None:
            if not self.progress:
                self._say_empty("No se pudieron leer tus logros.")
            return
        self.known, games = source
        self.copies = achievements.by_copy(games)
        self.progress = found
        self.progress_read.emit(found)
        self.games.itemDelegate().avatars.clear()
        self.account_button.setVisible(len({p.account.id for p in found if p.account}) > 1)
        self._show_list(keep_place=True)
        if self.playing:
            self.playing = self._progress_of(self.playing.key)
        if self.current:
            self.show_game(self._same(self.current), keep_place=True)
        self._look_for_game(thorough=True)

    def _same(self, game):
        """La versión recién leída de un juego."""
        account = game.account and game.account.id
        return next((p for p in self.progress if p.key == game.key
                     and (p.account and p.account.id) == account), game)

    def _progress_of(self, key):
        """Progreso del juego con la cuenta en uso, aunque no tenga logros guardados."""
        copy = self.copies.get(key)
        store, _, app = key.partition("_")
        account = self.known.get(self.known.active.get(store)) if store == "steam" else None
        for option in self.progress:
            if option.key == key and (option.account and option.account.id) == (
                    account and account.id):
                return option
        if account:  # recién estrenado: aún no está en la lista
            found = achievements.steam_progress(self._schemas, app, account, copy)
            if found:
                return found
        return achievements.Progress(store, copy.id if copy else app,
                                     copy.title if copy else "un juego", account=account,
                                     cover=copy.cover if copy else "")

    # --- Juego en marcha ---
    def refresh(self):
        """Cada segundo, mientras el widget se ve."""
        self._ticks += 1
        self._look_for_game(thorough=self._ticks % SLOW_CHECK == 0)
        if self.current and self._ticks % 3 == 0 \
                and achievements.modified(self.current) != self._read_at:
            self._update_current()

    def _look_for_game(self, thorough):
        app = accounts.steam_value("RunningAppID")
        if app:
            self._found(f"steam_{app}")
        elif self._running and self._running.startswith("steam_"):
            self._found(None)
        if not app and thorough and self.copies and not self._looking:
            self._looking = True  # recorrer los procesos tarda demasiado para hacerlo aquí
            folders = {copy.folder: key for key, copy in self.copies.items()
                       if copy.folder and copy.store != "steam"}
            threading.Thread(target=self._look, args=(folders,), daemon=True).start()

    def _look(self, folders):
        key = None
        try:
            key = folders.get(accounts.running_game(folders))
        finally:
            try:
                self._playing_found.emit((key,))
            except RuntimeError:
                pass  # la aplicación se está cerrando

    def _found(self, key):
        if isinstance(key, tuple):  # del hilo; mientras buscaba pudo abrirse uno de Steam
            key, = key
            self._looking = False
            if accounts.steam_value("RunningAppID"):
                return
        if key == self._running or (key and not self.copies):
            return
        self._running = key
        if key and key.startswith("steam_"):
            self.known = accounts.load()  # la cuenta pudo cambiar al abrir el juego
        self.playing = self._progress_of(key) if key else None
        self.now.setVisible(bool(key) and self.current is None)
        if key:
            self.now.setText(f"Jugando ahora: {self.playing.title}".replace("&", "&&"))
            if self.playing.total:
                self.show_game(self.playing)

    def _update_current(self):
        """Steam acaba de anotar algo: se rehace el detalle y su fila de la lista."""
        shown = self.current
        found = achievements.details(shown)
        if found:
            shown.done, shown.total = sum(a.done for a in found), len(found)
            self.progress.sort(key=achievements.nearest_first)
            self._show_list(keep_place=True)
        self.show_game(shown, keep_place=True)

    # --- Lista de juegos ---
    def _set_view(self, view):
        self.view = view
        self.remembered.emit("achievements_view", view)
        self._show_list()

    def _show_list(self, keep_place=False):
        text = library.simplify(self.search.text())
        games = [p for p in self.progress
                 if (not self.account or (p.account and p.account.id == self.account))
                 and text in p.search
                 and (self.view == "all" or (not p.missing if self.view == "completed"
                                             else p.done and p.missing))]
        self.games.show_items(games, keep_place)
        self.games.setVisible(bool(games))
        self.empty.setVisible(not games)
        if not games:
            self._say_empty("Leyendo tus logros…" if self._scanning and not self.progress
                            else "Ningún juego coincide con la búsqueda." if text
                            else "No hay juegos que mostrar con este filtro.")

    def _say_empty(self, text):
        self.empty.setText(text)
        self.empty.show()

    def _open_accounts(self):
        self.popup.fill("Cuentas")

        def choose(account, name):
            self.account = account
            self.account_button.setText(name.replace("&", "&&"))
            self.popup.hide()
            self._show_list()
        self.popup.row("Todas", not self.account, lambda: choose("", "Cuentas"))
        for account in self.known.of("steam"):
            count = sum(p.account is not None and p.account.id == account.id
                        for p in self.progress)
            if count:
                self.popup.row(f"{account.name} ({count})", self.account == account.id,
                               lambda a=account: choose(a.id, a.name))
        self.popup.open_below(self.account_button)

    def type_key(self, event):
        if self.current:
            self._show_games()
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.search.text() and self.games.model().items:
                self.show_game(self.games.model().items[0])
        else:
            self.search.type_key(event)

    # --- Un juego ---
    def _show_games(self):
        self.current = None
        self.game_page.hide()
        self.list_page.show()
        self.now.setVisible(self.playing is not None)

    def show_game(self, game, keep_place=False):
        self.current = game
        self._read_at = achievements.modified(game)
        copy = self.copies.get(game.key)
        missing = [a for a in achievements.details(game, copy.galaxy_key if copy else "")
                   if not a.done] if game.total else []
        self.game_title.setText(game.title)
        parts = ["Jugando ahora"] if self.playing and self.playing.key == game.key else []
        if game.total:
            parts.append(f"{game.done} de {game.total} logros · {game.percent} %")
        if game.account:
            parts.append(game.account.name)
        self.game_note.setText(" · ".join(parts))
        self.bar.setVisible(bool(game.total))
        self.bar.setRange(0, game.total or 1)
        self.bar.setValue(game.done)
        self.missing.show_items(missing, keep_place)
        self.missing.setVisible(bool(missing))
        self.game_message.setVisible(not missing)
        self.game_message.setText(
            "No hay logros de este juego guardados en el PC." if not game.total
            else "¡Completado! No te falta ningún logro." if not game.missing
            else "No se pudo leer la lista de logros.")
        self.now.hide()
        self.list_page.hide()
        self.game_page.show()

    # --- Guías ---
    def _open_guides(self, item, card):
        game = self.current
        self.popup.fill(item.name if item else game.title)
        if item:
            if item.description:
                self.popup.text(item.description)
            facts = []
            if item.target > 1:
                facts.append(f"Llevas {_count(min(item.value, item.target))} "
                             f"de {_count(item.target)}.")
            if item.rarity:
                facts.append(f"Lo tiene el {_rarity(item.rarity)} de los jugadores.")
            if facts:
                self.popup.text(" ".join(facts))
        else:
            self.popup.text("Guías para conseguir todos los logros")
        title = f"{item.name} · {game.title}" if item else game.title
        self.popup.buttons(("Resumen con IA", lambda: self._summarize(
            title, achievements.assistant_link(game, item))))
        self.popup.buttons(*((name, lambda u=url: self._browse(u))
                             for name, url in achievements.guide_links(game, item)))
        self.popup.open_beside(card)

    def _summarize(self, title, url):
        self.popup.hide()
        self.summary_requested.emit(title, url)

    def _browse(self, url):
        self.popup.hide()
        try:
            os.startfile(url)
        except OSError:
            self.overlay.say("No se pudo abrir el navegador.")
            return
        self.launched.emit()
