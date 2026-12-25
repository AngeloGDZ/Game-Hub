"""Portadas de los juegos y fotos de las cuentas, listas para dibujar."""
from collections import OrderedDict

from PySide6.QtCore import QObject, QRect, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QImageReader, QPainter, QPainterPath, QPixmap

import accounts

ACCENT = "#f2b544"
AVATAR = 28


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

    def __init__(self, size, radius=8):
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

    def clear(self):
        self._images.clear()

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
