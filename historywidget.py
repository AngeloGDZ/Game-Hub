"""Horas de cada juego y temperatura que alcanzó la GPU."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from history import duration, weekday
from ui import COLORS, HubWidget, clear, label, scroll_column

PERIODS = {7: "Semana", 30: "Mes", 0: "Todo"}


class DaysChart(QWidget):
    """Una barra por día; hoy es la última."""

    def __init__(self):
        super().__init__()
        self.days = []
        self.setFixedHeight(84)

    def show_days(self, days):
        self.days = days
        self.setVisible(bool(days))
        self.setAccessibleName(", ".join(
            f"{d['date']}: {duration(d['seconds'])}" for d in days if d["seconds"]))
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        step, bottom = self.width() / len(self.days), self.height() - 18
        most = max(max(d["seconds"] for d in self.days), 3600)
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        for i, day in enumerate(self.days):
            wide = min(26, step * .62)
            tall = max(3, (bottom - 16) * day["seconds"] / most)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(COLORS["cpu"] if day["seconds"] else "#35434b"))
            middle = step * (i + .5)
            painter.drawRoundedRect(QRectF(middle - wide / 2, bottom - tall, wide, tall), 3, 3)
            painter.setPen(QColor("#b4c0be"))
            if len(self.days) <= 7:
                if day["seconds"]:
                    hours = day["seconds"] / 3600
                    text = f"{hours:.1f} h".replace(".", ",") if hours >= 1 else duration(day["seconds"])
                    painter.drawText(QRectF(middle - step / 2, bottom - tall - 16, step, 14),
                                     Qt.AlignCenter, text)
                painter.drawText(QRectF(middle - step / 2, bottom + 3, step, 15), Qt.AlignCenter,
                                 weekday(day["date"]))
            elif i % 7 == len(self.days) % 7 - 1 or i == len(self.days) - 1:
                left = min(max(0, middle - 20), self.width() - 40)
                painter.drawText(QRectF(left, bottom + 3, 40, 15), Qt.AlignCenter,
                                 f"{int(day['date'][8:])}/{int(day['date'][5:7])}")


class HistoryWidget(HubWidget):
    MINIMUM = QSize(320, 240)
    remembered = Signal(str, object)

    def __init__(self, overlay, history, days):
        super().__init__(overlay, "historial", "Historial de juego", QSize(380, 400))
        self.history = history
        self.days = days if days in PERIODS else 7
        self._shown = None  # lo último que se dibujó
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        self.tabs = {}
        for period, name in PERIODS.items():
            button = QPushButton(name, checkable=True, autoExclusive=True)
            button.setChecked(period == self.days)
            button.setCursor(Qt.ArrowCursor)
            button.clicked.connect(lambda _, p=period: self._choose(p))
            tabs.addWidget(button)
            self.tabs[period] = button
        tabs.addStretch()
        self.total = label("", "heading")
        tabs.addWidget(self.total)
        self.box.addLayout(tabs)
        self.chart = DaysChart()
        self.box.addWidget(self.chart)
        area, self.list = scroll_column()
        self.box.addWidget(area, 1)

    def _choose(self, days):
        self.days = days
        self.remembered.emit("history_days", days)
        self.refresh()

    def refresh(self):
        """Cada segundo mientras se ve; solo se rehace si hay algo nuevo."""
        report = self.history.report(self.days)
        shown = self.days, report["seconds"] // 60, report["playing"], [
            (g["key"], g["seconds"] // 60, g["average"], g["max"]) for g in report["games"]], \
            report["days"][-1:] and report["days"][-1]["date"]
        if shown == self._shown:
            return
        self._shown = shown
        self.total.setText(duration(report["seconds"]) if report["games"] else "")
        self.chart.show_days(report["days"] if report["games"] else [])
        clear(self.list)
        for game in report["games"]:
            self.list.addWidget(self._row(game, game["key"] == report["playing"]))
        if not report["games"]:
            empty = label("Se anota desde ahora: abre un juego y aparecerá aquí."
                          if report["since"] is None else "No jugaste en este período.", "muted")
            empty.setWordWrap(True)
            self.list.addWidget(empty)

    @staticmethod
    def _row(game, playing):
        row = QWidget(objectName="plain")
        lines = QVBoxLayout(row)
        lines.setContentsMargins(0, 2, 0, 4)
        lines.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(12)
        title = label(game["title"])
        title.setToolTip(game["title"])
        title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)  # se corta, no empuja
        top.addWidget(title, 1)
        top.addWidget(label(duration(game["seconds"]), "heading"))
        lines.addLayout(top)
        count = game["count"]
        details = [f"{count} partida" + "s" * (count != 1)]
        if game["average"] is not None:
            details.append(f"GPU {game['average']} °C, máx. {game['max']}")
        if playing:
            details[0] = "Jugando ahora"
        lines.addWidget(label(" · ".join(details), "muted"))
        return row
