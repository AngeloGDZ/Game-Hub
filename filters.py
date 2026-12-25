"""Filtros del launcher: qué rasgos tiene cada juego y el panel para elegirlos.

Dentro de un mismo filtro basta con cumplir una opción; entre filtros distintos, todos.
"""
import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QSizePolicy, QVBoxLayout, QWidget)

from ui import label, row_button, scroll_column

SCORES = ("90 o más", "De 80 a 89", "De 70 a 79", "De 60 a 69", "Menos de 60")
TIMES = ("Sin jugar", "Menos de 2 h", "De 2 a 10 h", "De 10 a 50 h", "De 50 a 100 h",
         "Más de 100 h")
LAST = ("Últimos 7 días", "Últimos 30 días", "Último año", "Hace más de un año", "Sin registro")
PROGRESS = ("Completados", "En curso", "Sin empezar", "Sin datos")
# campo -> (nombre, orden fijo de sus opciones o None si es alfabético)
FIELDS = {"genre": ("Género", None), "theme": ("Tema", None), "year": ("Año", None),
          "score": ("Nota de la crítica", SCORES), "time": ("Tiempo jugado", TIMES),
          "last": ("Última vez", LAST), "progress": ("Logros", PROGRESS),
          "developer": ("Desarrollador", None), "publisher": ("Editora", None)}
SPANISH = {
    "Adventure": "Aventura", "Role-playing (RPG)": "Rol (RPG)", "Shooter": "Disparos",
    "Strategy": "Estrategia", "Simulator": "Simulación", "Puzzle": "Puzles",
    "Platform": "Plataformas", "Hack and slash/Beat 'em up": "Hack and slash",
    "Sport": "Deportes", "Tactical": "Táctico", "Fighting": "Lucha",
    "Point-and-click": "Point and click",
    "Turn-based strategy (TBS)": "Estrategia por turnos", "Racing": "Carreras",
    "Card & Board Game": "Cartas y tablero", "Real Time Strategy (RTS)": "Estrategia en tiempo real",
    "Visual Novel": "Novela visual", "Music": "Música", "Quiz/Trivia": "Preguntas",
    "Action": "Acción", "Fantasy": "Fantasía", "Science fiction": "Ciencia ficción",
    "Horror": "Terror", "Open world": "Mundo abierto", "Survival": "Supervivencia",
    "Comedy": "Comedia", "Stealth": "Sigilo", "Historical": "Histórico", "Mystery": "Misterio",
    "Warfare": "Bélico", "Business": "Negocios", "Kids": "Infantil", "Party": "Fiesta",
    "Thriller": "Suspense", "Educational": "Educativo", "Non-fiction": "No ficción",
    "4X (explore, expand, exploit, and exterminate)": "4X", "Erotic": "Erótico"}
SEARCH_FROM = 12  # opciones a partir de las que un filtro tiene buscador


def spanish(names):
    return [SPANISH.get(name, name) for name in names]


def _band(value, limits, names):
    """Nombre del primer tramo cuyo límite no alcanza `value`."""
    return next((name for limit, name in zip(limits, names) if value < limit), names[-1])


def traits(game, progress):
    """{campo: opciones que cumple}. `progress`: el de sus logros, uno por cuenta."""
    days = (time.time() - game.played) / 86400
    last = [name for limit, name in zip((7, 30, 365), LAST) if days < limit] or [LAST[3]]
    best = max((p.done / p.total for p in progress if p.total), default=None)
    return {
        "genre": set(spanish(game.genres)), "theme": set(spanish(game.themes)),
        "year": {str(game.year)} if game.year else set(),
        "score": {_band(-game.score, (-89.5, -79.5, -69.5, -59.5), SCORES)}
        if game.score else set(),
        "time": {_band(game.minutes, (1, 120, 600, 3000, 6000), TIMES)},
        "last": set(last) if game.played else {LAST[4]},
        "progress": {PROGRESS[3] if best is None else PROGRESS[0] if best == 1
                     else PROGRESS[1] if best else PROGRESS[2]},
        "developer": set(game.developers), "publisher": set(game.publishers)}


class _Options(QListWidget):
    """Casillas que se marcan pulsando en cualquier parte de la fila."""
    toggled = Signal(str)

    def __init__(self):
        super().__init__(objectName="plain")
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setFrameShape(QListWidget.NoFrame)
        self.viewport().setAutoFillBackground(False)
        self.itemClicked.connect(self._toggle)

    def _toggle(self, item):
        self.toggled.emit(item.data(Qt.UserRole))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and self.currentItem():
            self._toggle(self.currentItem())
        else:
            super().keyPressEvent(event)


class _Section(QWidget):
    """Un filtro plegable."""
    ROW, MOST = 26, 9  # alto de fila y filas visibles

    def __init__(self, panel, field):
        super().__init__(objectName="plain")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.panel, self.field = panel, field
        self.name, self.order = FIELDS[field]
        self._names = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.setAlignment(Qt.AlignTop)
        self.header = row_button(self.name, False)
        self.header.toggled.connect(self._fold)
        self.header.setCheckable(True)
        self.search = QLineEdit(placeholderText=f"Buscar en {self.name.lower()}",
                                clearButtonEnabled=True)
        self.search.setAccessibleName(f"Buscar en {self.name.lower()}")
        self.search.textChanged.connect(lambda: self.refresh())
        self.options = _Options()
        self.options.toggled.connect(lambda name: panel.toggle(field, name))
        self.empty = label("No hay opciones", "muted")
        for widget in (self.header, self.search, self.options, self.empty):
            box.addWidget(widget)
        self._fold(False)

    def _fold(self, opened):
        for widget in (self.search, self.options, self.empty):
            widget.setVisible(opened)
        self.refresh()

    def set_names(self, names):
        """Todas las opciones que existen en la biblioteca."""
        names = [n for n in self.order if n in names] if self.order else sorted(
            names, key=str.casefold, reverse=self.field == "year")
        if names == self._names:
            return
        self._names = names
        self.options.clear()
        for name in names:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, name)
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            item.setToolTip(name)
            item.setSizeHint(QSize(50, self.ROW))
            self.options.addItem(item)

    def refresh(self):
        chosen = self.panel.chosen.get(self.field, set())
        self.header.setText(("▾  " if self.header.isChecked() else "▸  ") + self.name
                            + (f"  ({len(chosen)})" if chosen else ""))
        if not self.header.isChecked():
            return
        counts = self.panel.counts(self.field)
        text = self.search.text().casefold()
        shown = 0
        for row in range(self.options.count()):
            item = self.options.item(row)
            name = item.data(Qt.UserRole)
            count = counts.get(name, 0)
            visible = bool(count or name in chosen) and text in name.casefold()
            shown += visible
            item.setHidden(not visible)
            item.setText(f"{name}  ({count})")
            item.setCheckState(Qt.Checked if name in chosen else Qt.Unchecked)
        self.search.setVisible(self.options.count() >= SEARCH_FROM)
        self.options.setFixedHeight(self.ROW * min(shown, self.MOST) + 4)
        self.options.setVisible(bool(shown))
        self.empty.setVisible(not shown)


class FilterPanel(QWidget):
    changed = Signal()
    WIDTH = 250

    def __init__(self):
        super().__init__(objectName="side")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setFixedWidth(self.WIDTH)
        self.chosen = {}  # campo -> opciones marcadas
        self._traits = []  # de los juegos que se están filtrando
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 16, 6, 12)
        box.setSpacing(10)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 8, 0)
        row.addWidget(label("Filtros", "heading"))
        row.addStretch()
        self.clear_button = QPushButton("Limpiar")
        self.clear_button.clicked.connect(self.clear)
        row.addWidget(self.clear_button)
        box.addLayout(row)
        area, column = scroll_column()
        self.sections = {field: _Section(self, field) for field in FIELDS}
        for section in self.sections.values():
            column.addWidget(section)
        box.addWidget(area, 1)
        self.sections["genre"].header.setChecked(True)

    @property
    def active(self):
        return sum(map(len, self.chosen.values()))

    def clear(self):
        self.chosen = {}
        self.changed.emit()

    def toggle(self, field, name):
        options = self.chosen.setdefault(field, set())
        options ^= {name}
        if not options:
            del self.chosen[field]
        self.changed.emit()

    def set_library(self, every):
        """`every`: rasgos de todos los juegos. Olvida lo marcado que ya no exista."""
        for field, section in self.sections.items():
            names = set().union(*(traits[field] for traits in every))
            section.set_names(names)
            if field in self.chosen:
                self.chosen[field] &= names
                if not self.chosen[field]:
                    del self.chosen[field]

    def matches(self, traits, ignoring=None):
        return all(field == ignoring or options & traits[field]
                   for field, options in self.chosen.items())

    def counts(self, field):
        """Juegos que saldrían con cada opción, según el resto de filtros."""
        result = {}
        for traits in self._traits:
            if self.matches(traits, ignoring=field):
                for name in traits[field]:
                    result[name] = result.get(name, 0) + 1
        return result

    def show_counts(self, traits):
        self._traits = traits
        self.clear_button.setEnabled(bool(self.chosen))
        for section in self.sections.values():
            section.refresh()
