"""Widget de juegos: portadas de todas las bibliotecas, buscador, filtros y cuentas."""
import threading
from collections import OrderedDict

from PySide6.QtCore import (
    QAbstractListModel, QModelIndex, QObject, QPoint, QRect, QRectF, QRunnable, QSize, Qt,
    QThreadPool, Signal)
from PySide6.QtGui import QBrush, QColor, QImage, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QListView, QPushButton, QStyle, QStyledItemDelegate)

import accounts
import library
from ui import HubWidget, Panel, SearchField, label

ACCENT = "#f2b544"
CARD = QSize(126, 206)
COVER = QSize(114, 171)
AVATAR = 28
VIEWS = {"installed": "Instalados", "favorites": "Favoritos", "all": "Todos"}


class _Signals(QObject):
    ready = Signal(str, QImage)


class _CoverJob(QRunnable):
    def __init__(self, path, size, radius, signals):
        super().__init__()
        self.path, self.size, self.radius, self.signals = path, size, radius, signals

    def run(self):
        reader = QImageReader(self.path)
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(self.size, Qt.KeepAspectRatioByExpanding))
        image = self._trimmed(reader.read())
        try:
            self.signals.ready.emit(self.path, image)
        except (RuntimeError, TypeError):
            pass  # la aplicación se está cerrando

    def _trimmed(self, image):
        """A la medida exacta y con esquinas redondas, para que dibujarla sea inmediato."""
        if image.isNull():
            return image
        result = QImage(self.size, QImage.Format_ARGB32_Premultiplied)
        result.fill(Qt.transparent)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(result.rect()), self.radius, self.radius)
        place = image.rect()
        place.moveCenter(result.rect().center())
        painter = QPainter(result)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(place.topLeft())
        painter.fillPath(shape.translated(-place.x(), -place.y()), QBrush(image))
        painter.end()
        return result


class Covers(QObject):
    """Portadas cargadas en segundo plano, solo las que se van viendo."""
    LIMIT = 240
    loaded = Signal()

    def __init__(self, size=COVER, radius=8):
        super().__init__()
        self.size, self.radius = size, radius
        self._images = OrderedDict()
        self._signals = _Signals()
        self._signals.ready.connect(self._store)
        self._pool = QThreadPool(self, maxThreadCount=2)

    def get(self, path, ratio):
        if path not in self._images:
            self._images[path] = None
            self._pool.start(_CoverJob(
                path, self.size * ratio, self.radius * ratio, self._signals))
            while len(self._images) > self.LIMIT:
                self._images.popitem(last=False)
        else:
            self._images.move_to_end(path)
        return self._images[path]

    def _store(self, path, image):
        if path in self._images and not image.isNull():
            self._images[path] = QPixmap.fromImage(image)
            self.loaded.emit()


class Avatars:
    """Fotos de las cuentas, ya recortadas. Se vacía al releer las bibliotecas."""

    def __init__(self):
        self._images = {}  # (cuenta, escala)

    def clear(self):
        self._images.clear()

    def draw(self, painter, x, y, account):
        ratio = painter.device().devicePixelRatioF()
        key = account.id, ratio
        if key not in self._images:
            self._images[key] = self._round(account, ratio)
        painter.drawPixmap(QRect(x, y, AVATAR, AVATAR), self._images[key])

    @staticmethod
    def _round(account, ratio):
        """Foto redonda con borde oscuro, o la inicial del nombre si no hay foto."""
        side = round(AVATAR * ratio)
        result = QPixmap(side, side)
        result.fill(Qt.transparent)
        painter = QPainter(result)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(18, 24, 27))
        painter.drawEllipse(result.rect())
        edge = 2 * ratio
        circle = QRectF(result.rect()).adjusted(edge, edge, -edge, -edge)
        photo = QImage(accounts.avatar(account))
        if photo.isNull():
            painter.setBrush(QColor("#3b6b86"))
            painter.drawEllipse(circle)
            font = painter.font()
            font.setPixelSize(round(14 * ratio))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(circle, Qt.AlignCenter, account.name[:1].upper())
        else:
            shape = QPainterPath()
            shape.addEllipse(circle)
            painter.setClipPath(shape)
            painter.drawImage(circle, photo.scaled(
                circle.size().toSize(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        painter.end()
        return result


class GameModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.games = []

    def show(self, games):
        self.beginResetModel()
        self.games = games
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.games)

    def data(self, index, role=Qt.DisplayRole):
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return self.games[index.row()].title
        return None


class CardDelegate(QStyledItemDelegate):
    def __init__(self, widget):
        super().__init__(widget)
        self.widget = widget
        self.covers = Covers()
        self.avatars = Avatars()

    def sizeHint(self, _option, _index):
        return CARD

    @staticmethod
    def cover_rect(rect):
        return QRect(rect.x() + (rect.width() - COVER.width()) // 2, rect.y() + 6,
                     COVER.width(), COVER.height())

    @classmethod
    def more_rect(cls, rect):
        """Botón de opciones de la tarjeta, en la esquina de la portada."""
        cover = cls.cover_rect(rect)
        return QRect(cover.right() - 32, cover.top() + 5, 28, 26)

    def paint(self, painter, option, index):
        game = self.widget.model.games[index.row()]
        cover = self.cover_rect(option.rect)
        hover = bool(option.state & QStyle.State_MouseOver)
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(cover), 8, 8)
        image = self.covers.get(game.cover, painter.device().devicePixelRatioF()) \
            if game.cover else None
        if not image:
            painter.fillPath(shape, QColor("#28333a"))
        else:
            painter.setOpacity(1 if game.installed or hover else .5)
            painter.drawPixmap(cover, image)
            painter.setOpacity(1)
        if not game.cover:
            painter.setPen(QColor("#e6ecea"))
            painter.drawText(cover.adjusted(8, 34, -8, -34),
                             Qt.AlignCenter | Qt.TextWordWrap, game.title)

        stores = list(dict.fromkeys(library.STORES[c.store] for c in game.copies))
        text = stores[0] + (f" +{len(stores) - 1}" if len(stores) > 1 else "")
        self._badge(painter, cover.left() + 5, cover.bottom() - 25, text)
        account = self.widget.steam_account(game)
        if account:
            self.avatars.draw(painter, cover.right() - AVATAR - 4, cover.bottom() - AVATAR - 4, account)
        if self.widget.is_favorite(game):
            self._badge(painter, cover.left() + 5, cover.top() + 5, "★", ACCENT)
        if hover:
            painter.setPen(QPen(QColor(ACCENT), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(cover), 8, 8)
            more = self.more_rect(option.rect)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(18, 24, 27, 235))
            painter.drawRoundedRect(more, 6, 6)
            painter.setBrush(QColor("#ffffff"))
            for step in (-7, 0, 7):
                painter.drawEllipse(QRectF(more.center().x() + step - 1, more.center().y() - 1, 3.4, 3.4))
        painter.setPen(QColor("#e6ecea" if game.installed or hover else "#b4c0be"))
        line = QRect(option.rect.x() + 6, cover.bottom() + 6, option.rect.width() - 12, 20)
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
    chosen = Signal(object, QRect)  # juego y rectángulo de su tarjeta en pantalla
    options = Signal(object, QRect)

    def __init__(self, model, delegate):
        super().__init__(objectName="plain")
        self.setModel(model)
        self.setItemDelegate(delegate)
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QListView.NoFrame)
        self.verticalScrollBar().setSingleStep(36)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_Hover)
        self.viewport().setAutoFillBackground(False)
        self.viewport().setCursor(Qt.ArrowCursor)
        self._pressed = None
        delegate.covers.loaded.connect(self.viewport().update)

    def _card(self, index):
        rect = self.visualRect(index)
        return QRect(self.viewport().mapToGlobal(rect.topLeft()), rect.size())

    def mousePressEvent(self, event):
        self._pressed = self.indexAt(event.position().toPoint())

    def mouseReleaseEvent(self, event):
        point = event.position().toPoint()
        index, pressed = self.indexAt(point), self._pressed
        self._pressed = None
        if not index.isValid() or index != pressed:
            return
        game = self.model().games[index.row()]
        more = CardDelegate.more_rect(self.visualRect(index)).contains(point)
        if event.button() == Qt.RightButton or (event.button() == Qt.LeftButton and more):
            self.options.emit(game, self._card(index))
        elif event.button() == Qt.LeftButton:
            self.chosen.emit(game, self._card(index))

    def mouseDoubleClickEvent(self, event):
        self._pressed = None  # el segundo clic no vuelve a abrir el juego


class GamesWidget(HubWidget):
    MINIMUM = QSize(600, 330)
    launched = Signal()
    remembered = Signal(str, object)  # preferencia y valor
    library_read = Signal(object, object)  # cuentas y juegos
    _scanned = Signal(object, object)

    def __init__(self, overlay, favorites, choices):
        super().__init__(overlay, "juegos", "Juegos", QSize(820, 440))
        self.overlay = overlay
        self.favorites = set(favorites)  # claves de copias: "steam_730"
        self.choices = dict(choices)  # copia elegida para un juego -> cuenta, o ""
        self.games = []
        self.known = accounts.Accounts()
        self.view, self.source = "installed", ("", "")  # tienda y cuenta del filtro
        self._scanning = False

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.search = SearchField(overlay)
        self.search.textChanged.connect(lambda: self._show())
        bar.addWidget(self.search, 1)
        self.view_buttons = {}
        for key, name in VIEWS.items():
            button = QPushButton(name, checkable=True, autoExclusive=True, checked=key == self.view)
            button.setCursor(Qt.ArrowCursor)
            button.clicked.connect(lambda _=False, k=key: self._set_view(k))
            self.view_buttons[key] = button
            bar.addWidget(button)
        self.source_button = QPushButton("Bibliotecas")
        self.source_button.clicked.connect(self._open_sources)
        self.accounts_button = QPushButton("Cuentas")
        self.accounts_button.clicked.connect(self._open_accounts)
        for button in (self.source_button, self.accounts_button):
            button.setCursor(Qt.ArrowCursor)
            bar.addWidget(button)
        self.box.addLayout(bar)

        self.model = GameModel()
        self.grid = GameGrid(self.model, CardDelegate(self))
        self.grid.chosen.connect(self._choose)
        self.grid.options.connect(self._open_options)
        self.box.addWidget(self.grid, 1)
        self.empty = label("Buscando tus juegos…", "muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.box.addWidget(self.empty, 1)
        self.grid.hide()
        self.popup = Panel(overlay, "Juegos")
        self._scanned.connect(self._loaded)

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
        if games is None:
            if not self.games:
                self.empty.setText("No se pudieron leer tus bibliotecas.")
            return
        self.known, self.games = known, games
        self.grid.itemDelegate().avatars.clear()
        self.accounts_button.setVisible(bool(known.all))
        self._show(keep_place=True)
        self.library_read.emit(known, games)

    def _matches(self, game):
        store, account = self.source
        return not store or any(
            c.store == store and (not account or account in c.owners) for c in game.copies)

    def _show(self, keep_place=False):
        text = library.simplify(self.search.text())
        games = [g for g in self.games if self._matches(g)]
        if text:  # la búsqueda mira en todos, no solo en los instalados
            games = [g for g in games if text in g.search]
        elif self.view == "installed":
            games = [g for g in games if g.installed]
        elif self.view == "favorites":
            games = [g for g in games if self.is_favorite(g)]
        games.sort(key=lambda g: (
            not (text and g.search.startswith(text)), not g.installed, not self.is_favorite(g),
            -g.played, g.title.lower()))
        self.title.setText(f"Juegos ({len(games)})")
        place = self.grid.verticalScrollBar().value() if keep_place else 0
        self.model.show(games)
        self.grid.setVisible(bool(games))
        self.empty.setVisible(not games)
        self.grid.doItemsLayout()
        self.grid.verticalScrollBar().setValue(place)
        if not games:
            self.empty.setText(
                "Buscando tus juegos…" if self._scanning and not self.games
                else "Ningún juego coincide con la búsqueda." if text
                else "Aún no tienes favoritos. Añádelos desde los tres puntos de una portada."
                if self.view == "favorites" else "No hay juegos que mostrar con este filtro.")

    def _set_view(self, view):
        self.view = view
        self.search.clear()
        self._show()

    # --- Teclado: el widget no puede tener el foco, así que la capa le pasa las teclas ---
    def type_key(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.search.text() and self.model.games:
                index = self.model.index(0)
                self.grid.scrollTo(index)
                self._choose(self.model.games[0], self.grid._card(index))
        else:
            self.search.type_key(event)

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

    def _select(self, game, copy, account):
        for other in game.copies:
            self.choices.pop(other.key, None)
        self.choices[copy.key] = account.id if account else ""
        self.remembered.emit("choices", self.choices)

    # --- Abrir ---
    def _needs_switch(self, copy, account):
        return copy.installed and account and self.known.active.get(copy.store) != account.id

    def _choose(self, game, card):
        self.known = accounts.load()  # la cuenta puede haber cambiado desde fuera
        copy, account = self.selection(game)
        if self._needs_switch(copy, account):
            self._switch(account, card, game.title,
                         lambda: accounts.launch(copy.store, copy.id, account))
        else:
            self._run(copy, account)

    def _run(self, copy, account):
        self._start(copy.open if not (copy.installed and account)
                    else lambda: accounts.launch(copy.store, copy.id, account),
                    f"No se pudo abrir {copy.title}.")

    def _start(self, action, problem):
        self.popup.hide()
        try:
            action()
        except OSError:
            self.overlay.say(problem)
            return
        self.launched.emit()

    def _game_in_use(self, store):
        """Cambiar de cuenta cierra el launcher, y con él podría cerrarse el juego."""
        if store == "steam":
            return accounts.steam_game_running()
        return bool(accounts.running_game(
            [c.folder for g in self.games for c in g.copies if c.store == store and c.folder]))

    def _switch(self, account, card, title, action):
        """Cambia de cuenta sin preguntar, salvo que haya un juego de esa tienda abierto."""
        if self._game_in_use(account.store):
            store = library.STORES[account.store]
            self.popup.fill(title)
            self.popup.text(f"Tienes un juego de {store} abierto. Ciérralo antes de cambiar a "
                       f"la cuenta {account.name}.")
            self.popup.buttons(("Entendido", self.popup.hide))
            self._open(card)
        else:
            self._start(action, "No se pudo cambiar de cuenta.")

    # --- Panel desplegable ---
    def _open(self, card):
        self.popup.open_beside(card)

    @staticmethod
    def _under(button):
        return QRect(button.mapToGlobal(QPoint(0, 0)), button.size())

    def _open_options(self, game, card):
        """Con qué tienda y cuenta se abre este juego."""
        chosen, account = self.selection(game)
        self.popup.fill(game.title)
        if game.minutes:
            self.popup.text(f"{max(1, round(game.minutes / 60))} h jugadas en total")
        for copy in game.copies:
            store = library.STORES[copy.store]
            if game.installed and not copy.installed:
                continue
            options = self.known.of(copy.store) if copy.installed else []
            for option in options or [None]:
                text = store
                if option:
                    text += f" · {option.name}"
                    if copy.owners.get(option.id):
                        text += f"  ({max(1, round(copy.owners[option.id] / 60))} h)"
                selected = copy is chosen and (option is None or option is account)

                def pick(copy=copy, option=option):
                    self._select(game, copy, option)
                    self._open_options(game, card)
                self.popup.row(text, selected, pick)

        others = [library.STORES[c.store] for c in game.copies if not c.installed]
        if game.installed and others:
            self.popup.text("También lo tienes, sin instalar, en " + ", ".join(dict.fromkeys(others)))

        def favorite():
            self._toggle_favorite(game)
            self._open_options(game, card)

        where = "Steam" if chosen.store == "steam" else "GOG Galaxy"
        self.popup.buttons(
            ("Jugar" if game.installed else f"Ver en {where}",
             lambda: self._choose(game, card)),
            ("Quitar de favoritos" if self.is_favorite(game) else "Añadir a favoritos", favorite))
        self._open(card)

    def _open_sources(self):
        self.popup.fill("Bibliotecas")
        counts = {}
        for game in self.games:
            keys = {(c.store, owner) for c in game.copies for owner in ("", *c.owners)}
            for key in keys:
                counts[key] = counts.get(key, 0) + 1

        def choose(source, name):
            self.source = source
            self.source_button.setText(name.replace("&", "&&"))
            self.popup.hide()
            self._show()
        self.popup.row(f"Todas ({len(self.games)})", self.source == ("", ""),
                  lambda: choose(("", ""), "Bibliotecas"))
        for store, name in library.STORES.items():
            if (store, "") not in counts:
                continue
            self.popup.row(f"{name} ({counts[store, '']})", self.source == (store, ""),
                      lambda s=store, n=name: choose((s, ""), n))
            owners = [a for a in self.known.of(store) if (store, a.id) in counts]
            for account in owners if len(owners) > 1 else []:
                self.popup.row(f"      {account.name} ({counts[store, account.id]})",
                          self.source == (store, account.id),
                          lambda a=account: choose((a.store, a.id), a.name))
        self._open(self._under(self.source_button))

    def _open_accounts(self):
        self.known = accounts.load()
        card = self._under(self.accounts_button)
        self.popup.fill("Cuenta en uso")
        for store, name in library.STORES.items():
            options = self.known.of(store)
            if options:
                self.popup.text(name)
            for account in options:
                current = self.known.active.get(store) == account.id

                def pick(account=account, current=current):
                    if current:
                        self.popup.hide()
                    else:
                        self._switch(account, card, f"Cambiar a {account.name}",
                                     lambda: accounts.switch(account))
                self.popup.row(account.name, current, pick)
        self._open(card)
