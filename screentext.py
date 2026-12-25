"""Leer texto de un recorte de la pantalla, con el lector que trae Windows (sin internet)."""
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

MARGIN = 24  # el lector falla con texto pegado al borde


def _prepared(image, scale, invert):
    """Ampliado, en grises y con un margen del color del borde."""
    image = image.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_RGB32)
    image = image.scaled(image.size() * scale, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    if invert:
        image.invertPixels()
    framed = QImage(image.width() + 2 * MARGIN, image.height() + 2 * MARGIN, QImage.Format_RGB32)
    framed.fill(image.pixelColor(0, 0))
    painter = QPainter(framed)
    painter.drawImage(MARGIN, MARGIN, image)
    painter.end()
    return framed


def read_lines(image):
    """Varias lecturas del recorte, cada una como lista de líneas. Llamar desde otro hilo.

    Lanza OSError si Windows no tiene ningún idioma con lector de texto.
    """
    from winrt.runtime import ApartmentType, init_apartment
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import Buffer

    init_apartment(ApartmentType.MULTI_THREADED)
    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        languages = list(OcrEngine.available_recognizer_languages)
        engine = OcrEngine.try_create_from_language(languages[0]) if languages else None
    if engine is None:
        raise OSError("sin lector de texto")
    readings = []
    largest = max(image.width(), image.height())
    for scale, invert in ((2, False), (3, True), (1, False)):
        if largest * scale + 2 * MARGIN > OcrEngine.max_image_dimension:
            continue
        picture = _prepared(image, scale, invert)
        data = bytes(picture.constBits())
        buffer = Buffer(len(data))
        buffer.length = len(data)
        memoryview(buffer)[:] = data
        bitmap = SoftwareBitmap.create_copy_from_buffer(
            buffer, BitmapPixelFormat.BGRA8, picture.width(), picture.height())
        lines = [line.text for line in engine.recognize_async(bitmap).get().lines]
        if lines and lines not in readings:
            readings.append(lines)
    return readings


class Selector(QWidget):
    """Imagen fija de la pantalla sobre la que se marca un recorte con el mouse."""
    chosen = Signal(QImage)
    cancelled = Signal()
    SMALLEST = 8

    def __init__(self, screen):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setWindowTitle("Marcar un nombre")
        self.setCursor(Qt.CrossCursor)
        self._picture = screen.grabWindow(0)
        self._start = self._end = None
        self._done = False
        self.setGeometry(screen.geometry())

    def begin(self):
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def _area(self):
        if self._start is None:
            return QRect()
        return QRect(self._start, self._end).normalized().intersected(self.rect())

    def _finish(self, signal, *values):
        if self._done:
            return
        self._done = True
        self.close()
        signal.emit(*values)

    def closeEvent(self, event):  # también Alt+F4
        super().closeEvent(event)
        if not self._done:
            self._done = True
            self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._finish(self.cancelled)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._start = self._end = event.position().toPoint()
        elif event.button() == Qt.RightButton:
            self._finish(self.cancelled)

    def mouseMoveEvent(self, event):
        if self._start is not None:
            self._end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self._start is None:
            return
        self._end = event.position().toPoint()
        area = self._area()
        if min(area.width(), area.height()) < self.SMALLEST:  # un clic suelto no marca nada
            self._start = None
            self.update()
            return
        ratio = self._picture.devicePixelRatio()
        pixels = QRect(QPoint(round(area.x() * ratio), round(area.y() * ratio)), area.size() * ratio)
        self._finish(self.chosen, self._picture.toImage().copy(pixels))

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.drawPixmap(self.rect(), self._picture)
        painter.fillRect(self.rect(), QColor(6, 10, 12, 110))
        area = self._area()
        if not area.isEmpty():
            painter.save()
            painter.setClipRect(area)
            painter.drawPixmap(self.rect(), self._picture)
            painter.restore()
            painter.setPen(QPen(QColor("#f2b544"), 2))
            painter.drawRect(area)
        font = painter.font()
        font.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
        font.setPixelSize(16)
        painter.setFont(font)
        text = "Arrastra el mouse sobre el nombre del objeto · Esc para cancelar"
        box = painter.fontMetrics().boundingRect(text).adjusted(-18, -10, 18, 10)
        box.moveCenter(QPoint(self.width() // 2, 48))
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#1b2327"))
        painter.drawRoundedRect(box, 10, 10)
        painter.setPen(QColor("#e6ecea"))
        painter.drawText(box, Qt.AlignCenter, text)
