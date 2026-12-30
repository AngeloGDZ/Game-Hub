"""Capa a pantalla completa y widgets independientes que se mueven y se fijan."""
import time
from bisect import bisect_right
from collections import deque

from PySide6.QtCore import (
    QEasingCurve, QFileInfo, QPoint, QPointF, QRect, QRectF, QSize, QSizeF, Qt, QTime, QTimer, Signal)
from PySide6.QtGui import (
    QColor, QFontMetricsF, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap,
    QTransform)
from PySide6.QtWidgets import (
    QCheckBox, QFileIconProvider, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget)

import dock
import startup
import winpin
from lyrics import LyricsStore
from media import MediaWatcher, choose

COLORS = {"cpu": "#f2b544", "ram": "#5cb8e4", "gpu": "#8bd450"}
BACKGROUND = "#12181b"

STYLE = """
* { font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 13px; color: #e6ecea; }
QFrame#card { background: #1b2327; border-radius: 12px; }
QLabel, QCheckBox, QScrollArea, QWidget#plain { background: transparent; border: none; }
QLabel#title { font-size: 20px; font-weight: 600; }
QLabel#heading { font-size: 15px; font-weight: 600; }
QLabel#muted, QLabel#status { color: #b4c0be; }
QLabel#clock { font-size: 30px; font-weight: 600; }
QPushButton, QToolButton { background: #28333a; border: 1px solid transparent; border-radius: 7px; padding: 6px 11px; }
QPushButton:hover, QToolButton:hover { background: #33414a; }
QPushButton:focus, QToolButton:focus { border-color: #f2b544; }
QPushButton:disabled { color: #66736f; }
QPushButton:checked { background: #f2b544; color: #17130a; }
QPushButton#row { text-align: left; }
QLineEdit { background: #1b2327; border: 1px solid #35434b; border-radius: 7px; padding: 6px 9px; }
QPushButton#gear { font-family: 'Segoe Fluent Icons', 'Segoe MDL2 Assets'; font-size: 15px; padding: 7px 8px; }
QProgressBar { background: #35434b; border: none; border-radius: 3px; max-height: 6px; }
QProgressBar::chunk { background: #f2b544; border-radius: 3px; }
QSlider::groove:horizontal { height: 5px; background: #35434b; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #f2b544; border-radius: 2px; }
QSlider::handle:horizontal { background: #f7f3ea; width: 15px; margin: -5px 0; border-radius: 7px; }
QSlider::handle:horizontal:focus { background: #f2b544; }
QScrollBar:vertical { width: 8px; background: transparent; }
QScrollBar:horizontal { height: 8px; background: transparent; }
QScrollBar::handle { background: #3b4a52; border-radius: 4px; min-width: 30px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""


def label(text="", name=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)  # títulos de ventanas y juegos son texto ajeno
    widget.setObjectName(name)
    return widget


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()


def scroll_column():
    """Área con desplazamiento vertical y el layout donde añadir filas."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    content = QWidget(objectName="plain")
    layout = QVBoxLayout(content)
    layout.setContentsMargins(0, 0, 8, 0)
    layout.setSpacing(6)
    layout.setAlignment(Qt.AlignTop)
    area.setWidget(content)
    area.viewport().setAutoFillBackground(False)
    return area, layout


class Meter(QWidget):
    """Porcentaje actual con el último minuto de historial."""

    def __init__(self, key, name):
        super().__init__()
        self.color = QColor(COLORS[key])
        self.name = name
        self.reading = None
        self.history = deque(maxlen=60)
        self.setMinimumSize(230, 56)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def update_reading(self, reading):
        self.reading = reading
        self.history.append(reading.percent or 0)
        self.setAccessibleName(f"{self.name}: {reading.percent} %, {reading.detail}")
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width, height = self.width(), self.height()
        chart = QRectF(0, 40, width, height - 42)
        painter.setPen(QPen(QColor(255, 255, 255, 22), 1))
        painter.drawLine(chart.bottomLeft(), chart.bottomRight())
        if len(self.history) > 1:
            step = width / (self.history.maxlen - 1)
            start = width - step * (len(self.history) - 1)
            points = [QPointF(start + i * step, chart.bottom() - chart.height() * v / 100)
                      for i, v in enumerate(self.history)]
            line = QPainterPath(points[0])
            for point in points[1:]:
                line.lineTo(point)
            area = QPainterPath(line)
            area.lineTo(points[-1].x(), chart.bottom())
            area.lineTo(points[0].x(), chart.bottom())
            fill = QColor(self.color)
            fill.setAlpha(45)
            painter.fillPath(area, fill)
            painter.setPen(QPen(self.color, 1.8))
            painter.drawPath(line)

        font = painter.font()
        font.setPixelSize(13)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#e6ecea"))
        painter.drawText(QRectF(0, 0, width - 75, 18), Qt.AlignLeft | Qt.AlignVCenter, self.name)
        font.setBold(False)
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor("#b4c0be"))
        detail = self.reading.detail if self.reading else "Leyendo…"
        painter.drawText(QRectF(0, 18, width - 75, 18), Qt.AlignLeft | Qt.AlignVCenter, detail)
        known = self.reading and self.reading.percent is not None
        font.setPixelSize(24)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(self.color)
        painter.drawText(QRectF(width - 75, 0, 75, 34), Qt.AlignRight | Qt.AlignVCenter,
                         f"{self.reading.percent:.0f}%" if known else "—")


class Slider(QSlider):
    def wheelEvent(self, event):
        event.ignore()  # la rueda desplaza la lista, no cambia el volumen sin querer


class VolumeRow(QWidget):
    volume_changed = Signal(float)
    mute_changed = Signal(bool)

    def __init__(self, name, icon=None):
        super().__init__(objectName="plain")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(10)
        if icon is not None:
            picture = QLabel()
            picture.setFixedSize(20, 20)
            picture.setPixmap(icon.pixmap(20, 20))
            row.addWidget(picture)
        title = label(name)
        title.setFixedWidth(118)
        title.setToolTip(name)
        self.slider = Slider(Qt.Horizontal, minimum=0, maximum=100)
        self.slider.setAccessibleName(f"Volumen de {name}")
        self.value = label("", "muted")
        self.value.setFixedWidth(36)
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.mute = QPushButton("Silenciar", checkable=True)
        self.mute.setAccessibleName(f"Silenciar {name}")
        for widget in (title, self.slider, self.value, self.mute):
            row.addWidget(widget, 1 if widget is self.slider else 0)
        self.slider.valueChanged.connect(self._moved)
        self.mute.clicked.connect(self.mute_changed)

    def _moved(self, value):
        self.value.setText(f"{value}%")
        self.volume_changed.emit(value / 100)

    def sync(self, volume, muted):
        """Refleja el valor de Windows sin volver a enviarlo."""
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True)
            self.slider.setValue(round(volume * 100))
            self.slider.blockSignals(False)
            self.value.setText(f"{self.slider.value()}%")
        self.mute.setChecked(muted)


class Grip(QWidget):
    """Borde o esquina de un widget, para cambiarle el tamaño con la capa abierta."""
    SIDE, CORNER = 7, 16
    CURSORS = {(1, 0): Qt.SizeHorCursor, (0, 1): Qt.SizeVerCursor,
               (1, 1): Qt.SizeFDiagCursor, (1, -1): Qt.SizeBDiagCursor}

    def __init__(self, widget, horizontal, vertical):
        """-1 es el borde izquierdo o superior; 1, el derecho o inferior; 0, ninguno."""
        super().__init__(widget)
        self.edges = horizontal, vertical
        self._start = None
        self.setCursor(self.CURSORS[abs(horizontal), vertical * horizontal if horizontal and vertical
                                    else abs(vertical)])

    def place(self, size):
        def span(edge, length, thick):
            if edge:
                return 0 if edge < 0 else length - thick, thick
            return self.CORNER, max(0, length - 2 * self.CORNER)
        thick = self.CORNER if all(self.edges) else self.SIDE
        x, width = span(self.edges[0], size.width(), thick)
        y, height = span(self.edges[1], size.height(), thick)
        self.setGeometry(x, y, width, height)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._start = event.globalPosition().toPoint(), self.parentWidget().geometry()

    def mouseMoveEvent(self, event):
        if self._start:
            origin, rect = self._start
            self.parentWidget().stretch(
                rect, self.edges, event.globalPosition().toPoint() - origin)

    def mouseReleaseEvent(self, _):
        if self._start:
            self._start = None
            self.parentWidget().moved.emit()

    def hideEvent(self, _):  # la capa puede cerrarse con el teclado a mitad del arrastre
        self._start = None

    def paintEvent(self, _):
        if self.edges != (1, 1):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(180, 192, 190, 170), 1.4, Qt.SolidLine, Qt.RoundCap))
        for step in (4, 8):
            painter.drawLine(QPointF(self.CORNER - 4 - step, self.CORNER - 4),
                             QPointF(self.CORNER - 4, self.CORNER - 4 - step))


class HubWidget(QWidget):
    """Widget en su propia ventana, para que siga visible al cerrar la capa.

    Es hijo de la capa: Windows lo mantiene siempre por delante de ella.
    Solo se arrastra con la capa abierta; cerrada, queda fijo donde está.
    """
    pin_toggled = Signal(str, bool)
    opacity_changed = Signal(str, str, int)  # widget, "background" o "content", valor
    HAS_BACKGROUND = True
    RESIZABLE = True
    MINIMUM = QSize(240, 160)
    moved = Signal()  # cambió de sitio o de tamaño

    def __init__(self, overlay, key, title, size, closed_size=None):
        super().__init__(overlay, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.key = key
        self.editing = False
        self._grab = None
        self.default_size = self._size = size
        self._closed_size = closed_size or size
        self._background = 1.0
        self.setFixedSize(size)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(STYLE)

        self.body = QWidget(self, objectName="plain")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.body)
        self._effect = QGraphicsOpacityEffect(self.body)
        self.body.setGraphicsEffect(self._effect)
        self.box = QVBoxLayout(self.body)
        self.box.setContentsMargins(16, 12, 12, 14)
        self.box.setSpacing(9)

        self.title = label(title, "heading")
        self.pin = QPushButton("Fijar", checkable=True)
        self.pin.setToolTip("Mantener visible al cerrar Game Hub")
        self.gear = QPushButton("\ue713", objectName="gear")  # engranaje de Windows
        self.gear.setToolTip("Opacidad de este widget")
        self.gear.setAccessibleName(f"Configurar {title or 'Reloj'}")
        for button in (self.gear, self.pin):
            policy = button.sizePolicy()
            # el contenido no salta al cerrar la capa
            policy.setRetainSizeWhenHidden(closed_size is None)
            button.setSizePolicy(policy)
            button.setCursor(Qt.ArrowCursor)
        self.menu = Menu(overlay, title or "Reloj")
        self.sliders = {}
        if self.HAS_BACKGROUND:
            self._add_opacity("background", "Opacidad del fondo", 0)
        self._add_opacity("content", "Opacidad del contenido", 20)
        self.gear.clicked.connect(lambda: self.menu.open_below(self.gear))
        self.pin.toggled.connect(lambda on: self.pin.setText("Fijado" if on else "Fijar"))
        self.pin.clicked.connect(lambda on: self.pin_toggled.emit(self.key, on))
        header = QHBoxLayout()
        header.addWidget(self.title)
        header.addStretch()
        header.addWidget(self.gear)
        header.addWidget(self.pin)
        self.box.addLayout(header)
        self.grips = [Grip(self, x, y) for x in (-1, 0, 1) for y in (-1, 0, 1)
                      if x or y] if self.RESIZABLE else []

    def _add_opacity(self, field, name, minimum):
        slider = self.menu.add_slider(name, minimum)
        slider.valueChanged.connect(lambda v: self.opacity_changed.emit(self.key, field, v))
        self.sliders[field] = slider

    def load_opacities(self, background, content):
        """Valores guardados, en %."""
        for field, value in (("background", background), ("content", content)):
            if field in self.sliders:
                self.sliders[field].setValue(value)
        self.set_opacities(background / 100, content / 100)

    def set_opacities(self, background, content):
        self._background = background
        self._effect.setOpacity(content)
        self._effect.setEnabled(content < 1)
        self.update()

    # --- Tamaño ---
    @property
    def chosen_size(self):
        """El que tiene con la capa abierta."""
        return self._size

    def set_size(self, size):
        self._size = size
        self._closed_size = self.size_when_closed(size)
        self.setFixedSize(size)

    def size_when_closed(self, size):
        return size

    def stretch(self, rect, edges, delta):
        """Mueve los bordes `edges` de `rect`, sin salir de la pantalla; el opuesto no se mueve."""
        area = self.screen().geometry()
        least = self.body.minimumSizeHint().expandedTo(self.MINIMUM)
        left, top, right, bottom = rect.x(), rect.y(), rect.x() + rect.width(), rect.y() + rect.height()
        if edges[0] < 0:
            left = min(max(left + delta.x(), area.x()), right - least.width())
        elif edges[0] > 0:
            right = max(min(right + delta.x(), area.x() + area.width()), left + least.width())
        if edges[1] < 0:
            top = min(max(top + delta.y(), area.y()), bottom - least.height())
        elif edges[1] > 0:
            bottom = max(min(bottom + delta.y(), area.y() + area.height()), top + least.height())
        size = QSize(right - left, bottom - top)
        # Posición y tamaño a la vez: por separado, el borde quieto temblaría
        self.setMinimumSize(1, 1)
        self.setMaximumSize(16777215, 16777215)
        self.setGeometry(QRect(QPoint(left, top), size))
        self.set_size(size)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for grip in self.grips:
            grip.place(event.size())

    def set_editing(self, editing):
        self.editing = editing
        self._grab = None
        self.pin.setVisible(editing)
        self.gear.setVisible(editing)
        for grip in self.grips:
            grip.setVisible(editing)
            grip.raise_()
        self.setFixedSize(self._size if editing else self._closed_size)
        self.setCursor(Qt.SizeAllCursor if editing else Qt.ArrowCursor)
        self.update()

    def apply(self, visible, editing, click_through):
        """`visible`: mostrado con la capa abierta, o fijado con ella cerrada."""
        self.set_editing(editing)
        self.setVisible(visible)
        winpin.remove_frame(int(self.winId()))  # Windows solo lo respeta tras mostrarla
        winpin.set_click_through(int(self.winId()), click_through and not editing)

    def footprint(self):
        """Espacio que ocupa en pantalla, para no dejarlo fuera."""
        return self.size()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = QColor(BACKGROUND)
        # Windows deja pasar los clics por los píxeles con alfa 0: con 1 sigue siendo arrastrable
        color.setAlpha(max(1, round(255 * self._background)))
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(self.rect(), 12, 12)

    def mousePressEvent(self, event):
        if self.editing and event.button() == Qt.LeftButton:
            self._grab = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self._grab is not None:
            self.move(event.globalPosition().toPoint() - self._grab)

    def mouseReleaseEvent(self, _):
        if self._grab is not None:
            self._grab = None
            self.move(keep_visible(self, self.pos()))
            self.moved.emit()


class VolumeWidget(HubWidget):
    MINIMUM = QSize(380, 200)

    def __init__(self, overlay, audio):
        super().__init__(overlay, "volumen", "Volumen", QSize(450, 330))
        self.audio = audio
        self.rows = {}
        self._apps = {}
        self._icons = QFileIconProvider()
        self.master = VolumeRow("General")
        self.master.volume_changed.connect(audio.set_master)
        self.master.mute_changed.connect(audio.set_master_muted)
        self.box.addWidget(self.master)
        self.box.addWidget(label("Por aplicación", "muted"))
        area, self.apps_box = scroll_column()
        self.box.addWidget(area, 1)

    def refresh(self):
        master = self.audio.master()
        self.master.setEnabled(master is not None)
        if master:
            self.master.sync(*master)
        apps = self.audio.apps()
        self._apps = {app.key: app for app in apps}
        if list(self.rows) != list(self._apps) or self.apps_box.count() == 0:
            if any(row.slider.isSliderDown() for row in self.rows.values()):
                return
            clear(self.apps_box)
            self.rows = {}
            for app in apps:
                icon = self._icons.icon(QFileInfo(app.exe)) if app.exe else QIcon()
                row = VolumeRow(app.name, icon)
                row.volume_changed.connect(lambda v, k=app.key: self._set_volume(k, v))
                row.mute_changed.connect(lambda m, k=app.key: self._set_muted(k, m))
                self.rows[app.key] = row
                self.apps_box.addWidget(row)
            if not apps:
                self.apps_box.addWidget(label("Ninguna aplicación está usando el audio.", "muted"))
        for app in apps:
            self.rows[app.key].sync(app.volume, app.muted)

    def _set_volume(self, key, value):
        if key in self._apps:
            self._apps[key].set_volume(value)

    def _set_muted(self, key, muted):
        if key in self._apps:
            self._apps[key].set_muted(muted)


class OutputWidget(HubWidget):
    calls_changed = Signal(bool)

    def __init__(self, overlay, audio, include_calls):
        super().__init__(overlay, "salida", "Salida de sonido", QSize(380, 280))
        self.audio = audio
        self.say = overlay.say
        self._state = None
        area, self.list = scroll_column()
        self.box.addWidget(area, 1)
        self.calls = QCheckBox("Usar también en llamadas")
        self.calls.setChecked(include_calls)
        self.calls.toggled.connect(self.calls_changed)
        self.box.addWidget(self.calls)

    def refresh(self):
        state = (self.audio.outputs(), self.audio.default_id())
        if state == self._state:
            return
        self._state = state
        clear(self.list)
        for device_id, name in state[0]:
            button = row_button(name, device_id == state[1])
            button.clicked.connect(lambda _=False, d=device_id, n=name: self._choose(d, n))
            self.list.addWidget(button)
        if not state[0]:
            self.list.addWidget(label("No hay salidas de audio conectadas.", "muted"))

    def _choose(self, device_id, name):
        if self.audio.set_default(device_id, self.calls.isChecked()):
            self.say(f"Salida predeterminada: {name}")
        else:
            self.say(f"Windows no permitió cambiar la salida a {name}")
        self._state = None
        self.refresh()


class StatsWidget(HubWidget):
    MINIMUM = QSize(260, 240)

    def __init__(self, overlay, gpu_name):
        super().__init__(overlay, "consumo", "Consumo", QSize(300, 270))
        self.meters = {"cpu": Meter("cpu", "CPU"), "ram": Meter("ram", "RAM"),
                       "gpu": Meter("gpu", f"GPU {gpu_name}")}
        for meter in self.meters.values():
            self.box.addWidget(meter, 1)

    def update_readings(self, readings):
        for key, reading in readings.items():
            self.meters[key].update_reading(reading)


class ClockWidget(HubWidget):
    MINIMUM = QSize(222, 60)

    def __init__(self, overlay):
        super().__init__(overlay, "reloj", "", QSize(236, 66), QSize(114, 66))
        self.title.setObjectName("clock")
        self.title.setMinimumSize(1, 1)  # la hora se adapta al widget, no al revés
        self.title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.box.setStretch(0, 1)
        self.box.itemAt(0).layout().setStretch(0, 1)
        self.refresh()

    def size_when_closed(self, size):
        """La hora crece con el widget; sin los botones ocupa menos."""
        scale = min(size.height() / 66, (size.width() - 148) / 88)
        self.title.setStyleSheet(f"font-size: {round(30 * scale)}px;")
        return QSize(38 + round(76 * scale), size.height())

    def refresh(self):
        self.title.setText(QTime.currentTime().toString("HH:mm"))


class WindowsWidget(HubWidget):
    MINIMUM = QSize(340, 160)

    def __init__(self, overlay):
        super().__init__(overlay, "ventanas", "Mantener ventanas encima", QSize(450, 240))
        self.say = overlay.say
        self.pinned_windows = set()
        self._state = None
        area, self.list = scroll_column()
        self.box.addWidget(area, 1)

    def refresh(self):
        windows = winpin.list_windows()
        if windows == self._state:
            return
        self._state = windows
        clear(self.list)
        for hwnd, title, pinned in windows:
            button = row_button(title, pinned)
            button.clicked.connect(
                lambda checked, h=hwnd, t=title: self._toggle(h, t, checked))
            self.list.addWidget(button)
        if not windows:
            self.list.addWidget(label("No hay otras ventanas abiertas.", "muted"))

    def _toggle(self, hwnd, title, pinned):
        if winpin.set_topmost(hwnd, pinned):
            (self.pinned_windows.add if pinned else self.pinned_windows.discard)(hwnd)
        else:
            self.say(f"No se pudo cambiar «{title[:30]}». Puede correr como administrador.")
        self._state = None
        QTimer.singleShot(200, self.refresh)

    def release_windows(self):
        """Al salir, devuelve a la normalidad las ventanas que fijó el hub."""
        for hwnd in self.pinned_windows:
            if winpin.window_exists(hwnd):
                winpin.set_topmost(hwnd, False)
        self.pinned_windows.clear()


class YouTubeMusicWidget(HubWidget):
    """Barra pegada encima de la ventana real de YouTube Music.

    Arrastrar la barra mueve la ventana. Si se mueve o cambia de tamaño la ventana,
    la barra la sigue. Con la capa cerrada solo queda la ventana, si está fijada.
    """
    RESIZABLE = False  # el tamaño se cambia en la propia ventana, y la barra la sigue
    HAS_BACKGROUND = False  # es la ventana de otra aplicación: solo se puede atenuar entera
    DEFAULT_SIZE = (620, 540)
    BAR_HEIGHT = 54
    SETTLE = 0.5  # segundos que tarda la otra aplicación en aplicar un cambio

    def __init__(self, overlay):
        super().__init__(overlay, "youtube", "YouTube Music",
                         QSize(self.DEFAULT_SIZE[0], self.BAR_HEIGHT))
        self.window_size = self.DEFAULT_SIZE  # píxeles físicos
        self.docked = None
        self._wanted = False
        self._click_through = False
        self._opacity = 1.0
        self._settled_at = 0.0
        self._checks = 0  # veces que aún se puede corregir la colocación
        self.help = QWidget(objectName="plain")
        row = QHBoxLayout(self.help)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(label("YouTube Music no está abierto.", "muted"))
        row.addStretch()
        start = QPushButton("Abrir")
        start.setAccessibleName("Abrir YouTube Music")
        start.clicked.connect(dock.launch)
        row.addWidget(start)
        self.box.addWidget(self.help)
        self._follow = QTimer(self, interval=80)
        self._follow.timeout.connect(self._sync_bar)
        self._layout_bar()

    # --- Barra ---
    def _layout_bar(self):
        self.help.setVisible(self.docked is None)
        height = self.BAR_HEIGHT if self.docked else 104
        size = QSize(round(self.window_size[0] / self.devicePixelRatioF()), height)
        if size != self._size:
            self._size = self._closed_size = size
            self.setFixedSize(size)

    def footprint(self):
        if not self.docked:
            return self.size()
        extra = round(self.window_size[1] / self.devicePixelRatioF())
        return QSize(self.width(), self.height() + extra)

    def moveEvent(self, event):
        super().moveEvent(event)
        if self._grab is not None:
            self._place_window()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self._place_window()

    # --- Ventana ---
    def set_opacities(self, background, content):
        super().set_opacities(background, content)
        self._opacity = content
        self._apply_effects()

    def _apply_effects(self):
        if self.docked:
            self.docked.set_effects(self._opacity, self._click_through)

    def _anchor(self):
        """Esquina inferior izquierda de la barra, en píxeles físicos."""
        if self.isVisible():
            bar = dock.rect_of(int(self.winId()))
            return bar.left, bar.bottom
        # Oculta, Qt aplaza los cambios de la ventana nativa: se usan los valores de Qt
        scale = self.devicePixelRatioF()
        return round(self.x() * scale), round((self.y() + self.height()) * scale)

    def _place_window(self, checks=3):
        if self.docked:
            self._checks = checks
            self._follow.start()
            left, bottom = self._anchor()
            self._settled_at = time.monotonic() + self.SETTLE
            self.docked.place(left, bottom, *self.window_size)

    def apply(self, visible, editing, click_through):
        self._wanted = visible
        self._click_through = click_through and not editing
        self.set_editing(editing)
        self.setVisible(visible and editing)
        winpin.remove_frame(int(self.winId()))  # Windows solo lo respeta tras mostrarla
        if visible:
            self._attach()
        else:
            self.detach(minimize=True)
        if editing and self.docked:
            self._follow.start()

    def _attach(self):
        if self.docked is None:
            hwnd = dock.find_window()
            if hwnd is None:
                self._layout_bar()
                return
            self.docked = dock.DockedWindow(hwnd)
        self._layout_bar()
        self._apply_effects()
        if self.docked.minimized():
            self.docked.restore()
            QTimer.singleShot(250, self._place_window)  # ya con sus bordes reales
        self._place_window()

    def detach(self, minimize):
        if self.docked:
            self.docked.release(minimize)
            self.docked = None
        self._wanted = False
        self._follow.stop()

    def refresh(self):
        """Cada segundo: detecta si la aplicación se abrió o se cerró."""
        if self.docked and not self.docked.exists():
            self.docked = None
            self._layout_bar()
        if self._wanted and self.docked is None:
            self._attach()

    def _sync_bar(self):
        window = self.docked
        if not window or not window.exists() or window.minimized() or self._grab is not None:
            return
        if self.editing:
            window.raise_above(int(self.parentWidget().winId()))
        if time.monotonic() < self._settled_at:
            return
        x, y, width, height = window.bounds()
        left, bottom = self._anchor()
        # Windows puede informar mal los bordes justo tras restaurar la ventana: se
        # corrige la colocación antes de dar un cambio por hecho por el usuario
        if (x, y, width, height) != (left, bottom, *self.window_size) and self._checks:
            self._place_window(self._checks - 1)
            return
        self._checks = 0
        if not self.editing:  # fijada: ya está en su sitio, no hay nada que seguir
            self._follow.stop()
            return
        if (width, height) != tuple(self.window_size):
            self.window_size = (width, height)
            self._layout_bar()
            self.moved.emit()
        if (x, y) != (left, bottom):
            scale = self.devicePixelRatioF()
            self.move(self.pos() + QPoint(
                round((x - left) / scale), round((y - bottom) / scale)))
            self.moved.emit()


class LyricsView(QWidget):
    """Línea anterior, actual y siguiente, con contorno para leerse sobre cualquier juego.

    Al avanzar, cada línea se desliza de su puesto al siguiente. Los puestos 0, 1 y 2 son los
    visibles; por -1 sale la línea que se va y por 3 entra la nueva."""
    # valores en los puestos -1, 0, 1, 2 y 3
    MIDDLES = (.02, .17, .5, .83, .98)  # altura del centro, en proporción a la del widget
    SIZES = (17, 17, 27, 17, 17)
    ALPHAS = (150, 150, 255, 190, 190)
    SHOWN = (0, 1, 1, 1, 0)
    BASE_SIZE, MIN_SIZE = 27, 14  # se dibuja a tamaño base y se escala, para crecer sin saltos
    REFERENCE = QSize(732, 113)  # espacio para el que valen estos tamaños
    PADDING_X, PADDING_Y = 14, 6  # del fondo alrededor del texto
    OUTLINE = 5.5  # grosor del contorno a tamaño base
    DURATION = .28
    scrolled = Signal(int)

    def __init__(self):
        super().__init__()
        self.lines = ("", "", "")
        self._position = None
        self._leaving = ""
        self._direction = 0  # 1 avanza, -1 retrocede, 0 aparece en el sitio
        self._progress = 1.0
        self._started = 0.0
        self._easing = QEasingCurve(QEasingCurve.OutCubic)
        self._sprites = {}
        self._frames = QTimer(self, timerType=Qt.PreciseTimer)
        self._frames.timeout.connect(self._next_frame)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def show_lines(self, *lines, position=None):
        """`position`: número de la línea actual, para saber si la letra avanza o retrocede."""
        if (lines, position) == (self.lines, self._position):
            return
        step = 0 if None in (position, self._position) else position - self._position
        self._direction = step if step in (1, -1) else 0
        self._leaving = {1: self.lines[0], -1: self.lines[2]}.get(self._direction, "")
        self.lines, self._position = lines, position
        self.setAccessibleName(lines[1])
        self._started = time.perf_counter()
        self._advance(0.0)
        # Al ritmo del monitor, hasta 165 Hz
        self._frames.start(max(6, int(1000 / max(self.screen().refreshRate(), 30))))

    def _next_frame(self):
        elapsed = (time.perf_counter() - self._started) / self.DURATION
        if elapsed >= 1:
            self._frames.stop()
        self._advance(self._easing.valueForProgress(min(elapsed, 1)))

    def _advance(self, progress):
        self._progress = progress
        self.update()

    def wheelEvent(self, event):
        self.scrolled.emit(-1 if event.angleDelta().y() > 0 else 1)

    def _at(self, values, slot):
        """Valor intermedio entre los de los dos puestos más próximos."""
        index = min(int(slot + 1), len(values) - 2)
        part = slot + 1 - index
        return values[index] * (1 - part) + values[index + 1] * part

    def _factor(self):
        """Cuánto crece la letra con el widget. Al estrecharlo, solo encogen las líneas largas."""
        return max(.5, min(self.height() / self.REFERENCE.height(),
                           max(1, self.width() / self.REFERENCE.width())))

    def _placed(self):
        """(texto, fuente, transformación, rectángulo, opacidad, presencia) de cada línea."""
        offset = self._direction * (1 - self._progress)
        lines = [(text, slot + offset) for slot, text in enumerate(self.lines)]
        if self._leaving:
            lines.append((self._leaving, (-1 if self._direction > 0 else 3) + offset))
        font = self.font()
        font.setBold(True)
        factor = self._factor()
        base = round(self.BASE_SIZE * factor)
        font.setPixelSize(base)
        metrics = QFontMetricsF(font)
        room = self.width() - 2 * self.PADDING_X * factor
        for text, slot in lines:
            if not text:
                continue
            text = metrics.elidedText(text, Qt.ElideRight, room * base / self.MIN_SIZE)
            advance = metrics.horizontalAdvance(text)
            scale = min(self._at(self.SIZES, slot) / self.BASE_SIZE, room / advance)
            shown = self._at(self.SHOWN, slot) * (1 if self._direction else self._progress)
            if shown <= 0:
                continue
            place = QTransform.fromTranslate(
                self.width() / 2, self.height() * self._at(self.MIDDLES, slot))
            place.scale(scale, scale)
            place.translate(-advance / 2, (metrics.ascent() - metrics.descent()) / 2)
            rect = place.mapRect(QRectF(0, -metrics.ascent(), advance, metrics.height()))
            yield text, font, place, rect, self._at(self.ALPHAS, slot) * shown, shown

    def paint_background(self, painter, color):
        """Fondo ceñido a cada línea y unido donde se tocan, sin oscurecer más los solapes."""
        groups = {}
        wide, high = self.PADDING_X * self._factor(), self.PADDING_Y * self._factor()
        for _, _, _, rect, _, shown in self._placed():
            line = QPainterPath()
            line.addRoundedRect(rect.adjusted(-wide, -high, wide, high), 10, 10)
            shown = round(shown, 3)
            groups[shown] = groups.get(shown, QPainterPath()).united(line)
        covered = QPainterPath()
        painter.setClipRect(self.rect())
        for shown, shape in sorted(groups.items(), key=lambda group: -group[0]):
            tint = QColor(color)
            tint.setAlpha(max(1, round(color.alpha() * shown)))
            painter.fillPath(shape.subtracted(covered), tint)
            covered = covered.united(shape)

    def _outline(self, font):
        return self.OUTLINE * font.pixelSize() / self.BASE_SIZE

    def _sprite(self, text, font):
        """Línea ya dibujada. Trazar el contorno en cada cuadro es demasiado lento con un juego."""
        ratio = self.devicePixelRatioF()
        key = text, ratio, font.pixelSize()
        margin = self._outline(font)
        if key not in self._sprites:
            metrics = QFontMetricsF(font)
            size = QSizeF(metrics.horizontalAdvance(text) + 2 * margin,
                          metrics.height() + 2 * margin)
            image = QPixmap((size * ratio).toSize() + QSize(1, 1))
            image.setDevicePixelRatio(ratio)
            image.fill(Qt.transparent)
            path = QPainterPath()
            path.addText(QPointF(margin, margin + metrics.ascent()), font, text)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.strokePath(path, QPen(QColor(0, 0, 0, 217), margin,
                                          Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.fillPath(path, Qt.white)
            painter.end()
            while len(self._sprites) >= 8:  # sobran para las cuatro líneas en pantalla
                del self._sprites[next(iter(self._sprites))]
            self._sprites[key] = image
        return self._sprites[key]

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        for text, font, place, _, alpha, _ in self._placed():
            painter.save()
            painter.setTransform(place, True)
            painter.setOpacity(alpha / 255)
            margin = self._outline(font)
            painter.drawPixmap(QPointF(-margin, -margin - QFontMetricsF(font).ascent()),
                               self._sprite(text, font))
            painter.restore()


class LyricsWidget(HubWidget):
    """Letra de la canción que suena en YouTube Music."""
    STEP = 0.25  # segundos por pulsación al ajustar
    MINIMUM = QSize(520, 130)
    STABLE = 0.8  # al cambiar de canción, título y duración no llegan a la vez

    def __init__(self, overlay, browser):
        super().__init__(overlay, "letra", "Letra", QSize(760, 180))
        self.title.setMinimumWidth(1)  # se recorta para que quepan los botones
        self.media = MediaWatcher()
        self.browser = browser  # donde también puede sonar YouTube Music
        self.store = LyricsStore()
        self._track = None
        self._track_since = 0.0
        self._lyrics = None
        self._line = 0  # solo para letras sin tiempos, que se pasan con la rueda
        header = self.box.itemAt(0).layout()
        self.controls = QWidget(objectName="plain")
        row = QHBoxLayout(self.controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.later = QPushButton("Atrasar")
        self.offset = label("", "muted")
        self.offset.setFixedWidth(60)
        self.offset.setAlignment(Qt.AlignCenter)
        self.sooner = QPushButton("Adelantar")
        self.later.clicked.connect(lambda: self._shift(-self.STEP))
        self.sooner.clicked.connect(lambda: self._shift(self.STEP))
        for widget in (self.later, self.offset, self.sooner):
            row.addWidget(widget)
        header.insertWidget(header.count() - 2, self.controls)
        self.view = LyricsView()
        self.view.scrolled.connect(self._scroll)
        self.box.addWidget(self.view, 1)
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self.update_line)

    def apply(self, visible, editing, click_through):
        super().apply(visible, editing, click_through)
        # Con la capa cerrada solo queda la letra, en el mismo sitio
        self.title.setVisible(editing)
        self.controls.setVisible(editing)
        self.media.set_active(visible)
        if visible:
            self._timer.start()
            self.update_line()
        else:
            self._timer.stop()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.editing:
            painter.fillRect(self.rect(), QColor(0, 0, 0, 1))  # arrastrable desde todo el recuadro
        color = QColor(BACKGROUND)
        color.setAlpha(max(1, round(255 * self._background)))
        painter.translate(self.view.mapTo(self, QPoint(0, 0)))
        self.view.paint_background(painter, color)

    def _message(self, text):
        self.view.show_lines("", text if self.editing else "", "")

    def update_line(self):
        now = choose(self.browser.now, self.media.now)
        if now is None:
            self._set_track(None)
            self._message("Pon una canción en YouTube Music")
            return
        self._set_track(now.track)
        if self._lyrics is None:
            if time.monotonic() - self._track_since < self.STABLE:
                self.view.show_lines("", "", "")
                return
            self._lyrics, failed = self.store.get(now.track)
            if self._lyrics is None:
                self._message("No se pudo buscar la letra; se reintentará" if failed
                              else "Buscando la letra…")
                return
            self._show_offset()
        lyrics = self._lyrics
        if lyrics.synced:
            position = now.current_position() + lyrics.offset
            current = bisect_right(lyrics.synced, position, key=lambda line: line[0]) - 1
            self._show_around([text for _, text in lyrics.synced], current)
        elif lyrics.plain:
            self._show_around(lyrics.plain, self._line)
        else:
            self._message("Canción instrumental" if lyrics.instrumental
                          else "No hay letra para esta canción")

    def _show_around(self, lines, current):
        self.view.show_lines(*(lines[i] if 0 <= i < len(lines) else ""
                               for i in (current - 1, current, current + 1)),
                             position=current)

    def _set_track(self, track):
        if track == self._track:
            return
        self._track = track
        self._track_since = time.monotonic()
        self._lyrics = None
        self._line = 0
        self._show_title()
        self._show_offset()

    def _show_title(self):
        text = f"{self._track.title} · {self._track.artist}" if self._track else "Letra"
        self.title.setText(self.title.fontMetrics().elidedText(
            text, Qt.ElideRight, max(60, self.width() - 420)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_track"):  # aún no, al construirse
            self._show_title()

    def _show_offset(self):
        synced = bool(self._lyrics and self._lyrics.synced)
        self.later.setEnabled(synced)
        self.sooner.setEnabled(synced)
        if self._lyrics and self._lyrics.plain and not synced:
            self.offset.setText("Rueda")
            self.offset.setToolTip("Esta letra no tiene tiempos: pásala con la rueda del mouse")
        else:
            self.offset.setText(f"{self._lyrics.offset:+.2f} s" if synced else "")
            self.offset.setToolTip("Ajuste guardado para esta canción")

    def _shift(self, seconds):
        self._lyrics.offset += seconds
        self.store.save(self._track)
        self._show_offset()
        self.update_line()

    def _scroll(self, step):
        if self._lyrics and self._lyrics.plain and not self._lyrics.synced:
            self._line = max(0, min(self._line + step, len(self._lyrics.plain) - 1))
            self.update_line()


class Menu(QWidget):
    """Panel desplegable. Va en su propia ventana para quedar delante de los widgets."""

    def __init__(self, overlay, title):
        super().__init__(overlay, Qt.Popup | Qt.FramelessWindowHint
                         | Qt.NoDropShadowWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        # El clic que cierra el menú no debe cerrar también la capa ni reabrirlo
        self.setAttribute(Qt.WA_NoMouseReplay)
        self.setStyleSheet(STYLE)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(18, 14, 18, 16)
        self.box.setSpacing(12)
        self.box.addWidget(label(title, "heading"))

    def open_below(self, button):
        self.open_beside(QRect(button.mapToGlobal(QPoint(0, 0)), button.size()))

    def open_beside(self, place):
        """Debajo de `place`, en coordenadas de pantalla."""
        self.box.activate()
        self.adjustSize()
        top = place.topLeft()
        screen = QGuiApplication.screenAt(top) or QGuiApplication.primaryScreen()
        area = screen.geometry().adjusted(12, 12, -12, -12)
        x = max(area.left(), min(top.x(), area.right() - self.width()))
        y = top.y() + place.height() + 14
        if y + self.height() > area.bottom():  # sin sitio debajo, se abre hacia arriba
            y = max(area.top(), top.y() - self.height() - 14)
        self.move(x, y)
        self.show()
        self.raise_()

    def add_slider(self, name, minimum):
        row = QHBoxLayout()
        row.setSpacing(10)
        title = label(name)
        title.setMinimumWidth(150)
        slider = Slider(Qt.Horizontal, minimum=minimum, maximum=100)
        slider.setAccessibleName(name)
        slider.setFixedWidth(170)
        number = label("", "muted")
        number.setFixedWidth(36)
        number.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        slider.valueChanged.connect(lambda v: number.setText(f"{v}%"))
        for widget in (title, slider, number):
            row.addWidget(widget)
        self.box.addLayout(row)
        return slider

    def stay_in_front(self):
        """Un widget recién mostrado puede taparlo; YouTube Music tarda algo más."""
        for delay in (0, 400):
            QTimer.singleShot(delay, lambda: self.isVisible() and self.raise_())

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 60), 1))
        painter.setBrush(QColor("#1b2327"))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)


class Panel(Menu):
    """Menú cuyo contenido se rehace cada vez que se abre."""
    WIDTH = 300

    def _add(self, widget):
        widget.setFixedWidth(self.WIDTH)
        self.box.addWidget(widget)

    def fill(self, title):
        clear(self.box)
        heading = label(title, "heading")
        heading.setWordWrap(True)
        self._add(heading)

    def text(self, text):
        note = label(text, "muted")
        note.setWordWrap(True)
        self._add(note)

    def row(self, text, checked, action):
        button = row_button(text, checked)
        self._when_clicked(button, action)
        self._add(button)

    def buttons(self, *buttons):
        for text, action in buttons:
            button = QPushButton(text)
            self._when_clicked(button, action)
            self._add(button)

    @staticmethod
    def _when_clicked(button, action):
        """Tras terminar el clic: la acción puede rehacer el panel y borrar el propio botón."""
        button.clicked.connect(lambda: QTimer.singleShot(0, action))


class SearchField(QLineEdit):
    """Los widgets no pueden tener el foco: la capa recibe las teclas y se las pasa."""
    picked = Signal()

    def __init__(self, overlay):
        super().__init__(placeholderText="Escribe para buscar", clearButtonEnabled=True)
        self.overlay = overlay
        self.setAccessibleName("Buscar")

    def mousePressEvent(self, event):
        self.overlay.activateWindow()
        self.overlay.setFocus()
        self.picked.emit()
        super().mousePressEvent(event)

    def type_key(self, event):
        if event.text() or event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End):
            self.event(event)


class Overlay(QWidget):
    """Capa que cubre la pantalla, con la barra superior y sus dos menús."""
    close_requested = Signal()
    launcher_requested = Signal()
    show_toggled = Signal(str, bool)
    click_through_changed = Signal(bool)
    remote_toggled = Signal(bool)
    remote_code_requested = Signal()
    reset_requested = Signal()
    typed = Signal(object)

    def __init__(self, config, names):
        super().__init__()
        self.setWindowTitle("Game Hub")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(STYLE)
        self.widgets_menu = self._build_widgets_menu(config, names)
        self.settings_menu = self._build_settings_menu(config)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.addWidget(self._top_bar(), 0, Qt.AlignHCenter)
        self.status = label("", "status")
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setAttribute(Qt.WA_TransparentForMouseEvents)  # cuenta como área vacía
        self._pressed_empty = False
        root.addWidget(self.status)
        root.addStretch()
        self._status_timer = QTimer(self, singleShot=True)
        self._status_timer.timeout.connect(lambda: self.status.setText(""))

    def _top_bar(self):
        bar = QFrame(objectName="card")
        row = QHBoxLayout(bar)
        row.setContentsMargins(18, 10, 12, 10)
        row.setSpacing(8)
        row.addWidget(label("Game Hub", "title"))
        row.addSpacing(14)
        self.launcher_button = QPushButton("Juegos", toolTip="Abrir GLauncher")
        self.launcher_button.clicked.connect(self.launcher_requested)
        self.widgets_button = QPushButton("Widgets", toolTip="Elegir qué widgets se muestran")
        self.widgets_button.clicked.connect(
            lambda: self.widgets_menu.open_below(self.widgets_button))
        self.settings_button = QPushButton("Configuración", toolTip="Mouse, inicio y posiciones")
        self.settings_button.clicked.connect(
            lambda: self.settings_menu.open_below(self.settings_button))
        close = QPushButton("Cerrar", toolTip="Esc o Win+G")
        close.clicked.connect(self.close_requested)
        for button in (self.launcher_button, self.widgets_button, self.settings_button, close):
            row.addWidget(button)
        return bar

    def _build_widgets_menu(self, config, names):
        menu = Menu(self, "Widgets visibles")
        self.widget_checks = {}
        for key, name in names.items():
            check = QCheckBox(name)
            check.setChecked(config["layout"].get(key, {}).get("shown", True))
            check.toggled.connect(lambda on, k=key: self.show_toggled.emit(k, on))
            check.toggled.connect(menu.stay_in_front)
            self.widget_checks[key] = check
            menu.box.addWidget(check)
        return menu

    def _build_settings_menu(self, config):
        menu = Menu(self, "Configuración")
        self.through = QCheckBox("El mouse atraviesa los widgets fijados")
        self.through.setToolTip("Se aplica al cerrar Game Hub; aquí siempre puedes moverlos")
        self.through.setChecked(config["click_through"])
        self.through.toggled.connect(self.click_through_changed)
        menu.box.addWidget(self.through)
        self.autostart = QCheckBox("Iniciar con Windows")
        self.autostart.setToolTip("Arranca en segundo plano; se abre con Win+G")
        self.autostart.setChecked(startup.enabled())
        self.autostart.clicked.connect(self._set_autostart)
        menu.box.addWidget(self.autostart)
        self.remote = QCheckBox("Control desde el celular")
        self.remote.setToolTip("Recibe órdenes de la app Mando, solo por la red de tu casa")
        self.remote.clicked.connect(self.remote_toggled)
        menu.box.addWidget(self.remote)
        self.remote_code = label("", "title")
        self.remote_code.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.remote_address = label("", "muted")
        self.remote_renew = QPushButton("Cambiar código")
        self.remote_renew.setToolTip("Desconecta los celulares que usan el actual")
        self.remote_renew.clicked.connect(self.remote_code_requested)
        for widget in (self.remote_code, self.remote_address, self.remote_renew):
            menu.box.addWidget(widget)
        self.show_remote(False)
        self.reset = QPushButton("Restablecer posiciones y tamaños")
        self.reset.clicked.connect(self.reset_requested)
        self.reset.clicked.connect(menu.stay_in_front)
        menu.box.addWidget(self.reset)
        return menu

    def show_remote(self, on, code="", address=""):
        self.remote.setChecked(on)
        self.remote_code.setText(code)
        self.remote_address.setText(f"Escribe este código en Mando.\nDirección de este PC: {address}"
                                    if address else "Este PC no está conectado a una red.")
        for widget in (self.remote_code, self.remote_address, self.remote_renew):
            widget.setVisible(on)
        menu = self.remote.parentWidget()
        if menu and menu.isVisible():
            menu.box.activate()
            menu.adjustSize()

    def _set_autostart(self, on):
        if not startup.set_enabled(on):
            self.autostart.setChecked(startup.enabled())
            self.say("Windows no permitió cambiar el inicio automático.")

    def menu_open(self):
        return any(menu.isVisible() for menu in self.findChildren(Menu))

    def hideEvent(self, event):
        for menu in self.findChildren(Menu):
            menu.hide()
        super().hideEvent(event)

    def say(self, text):
        self.status.setText(text)
        self._status_timer.start(6000)

    def paintEvent(self, _):
        QPainter(self).fillRect(self.rect(), QColor(6, 10, 12, 150))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close_requested.emit()
        else:
            self.typed.emit(event)

    def _is_empty(self, event):
        """Los clics en huecos de las barras también llegan aquí; esos no cuentan."""
        return event.button() == Qt.LeftButton and self.childAt(event.position().toPoint()) is None

    def mousePressEvent(self, event):
        self._pressed_empty = self._is_empty(event)

    def mouseReleaseEvent(self, event):
        # Al soltar, y no al pulsar, para que el clic no llegue también al juego
        if self._pressed_empty and self._is_empty(event):
            self.close_requested.emit()
        self._pressed_empty = False

    def closeEvent(self, event):  # Alt+F4 cierra la capa, no la aplicación
        if event.spontaneous():
            event.ignore()
            self.close_requested.emit()


def row_button(text, checked):
    button = QPushButton(text.replace("&", "&&"), objectName="row", checkable=True)
    button.setToolTip(text)
    button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    button.setChecked(checked)
    button.setCursor(Qt.ArrowCursor)
    return button


def keep_visible(widget, position):
    """Ajusta la posición para que el widget entero quede dentro de un monitor."""
    size = widget.footprint()
    screen = (QGuiApplication.screenAt(position + widget.rect().center())
              or QGuiApplication.primaryScreen())
    area = screen.geometry()
    x = max(area.left(), min(position.x(), area.right() + 1 - size.width()))
    y = max(area.top(), min(position.y(), area.bottom() + 1 - size.height()))
    return QPoint(x, y)


def default_positions(widgets, area):
    """Reparte los widgets por la pantalla, bajo la barra superior."""
    left, top = area.left() + 32, area.top() + 120
    right, bottom = area.right() - 32, area.bottom() - 60
    size = {key: widget.size() for key, widget in widgets.items()}
    stats_x = right - size["consumo"].width()
    return {
        "letra": QPoint(max(left, right - size["letra"].width()), bottom - size["letra"].height()),
        "volumen": QPoint(left, top),
        "ventanas": QPoint(left, top + size["volumen"].height() + 24),
        "warframe": QPoint(left, top + size["volumen"].height() + size["ventanas"].height() + 48),
        "youtube": QPoint(left + size["volumen"].width() + 38, top),
        "navegador": QPoint(left + size["volumen"].width() + 38, top + 80),
        "consumo": QPoint(stats_x, top),
        "reloj": QPoint(right - size["reloj"].width(), top + size["consumo"].height() + 24),
        "salida": QPoint(stats_x - 24 - size["salida"].width(), top),
        "logros": QPoint(left + size["volumen"].width() + 38, top + 110),
        "historial": QPoint(stats_x - 24 - size["historial"].width(),
                            top + size["salida"].height() + 24),
        "builds": QPoint(left + size["warframe"].width() + 24,
                         top + size["volumen"].height() + size["ventanas"].height() + 48),
    }
