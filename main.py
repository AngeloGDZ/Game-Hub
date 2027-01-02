"""Game Hub: capa a pantalla completa con sonido, consumo, ventanas, música y logros."""
import ctypes
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QPoint, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import config
import dock
import musiclink
import remote
import winpin
from achievementswidget import AchievementsWidget
from audio import Audio
from gamewatch import GameWatch
from guidewidget import GuideWidget
from history import History
from historywidget import HistoryWidget
from remoteactions import Actions
from screentext import Selector
from stats import Stats
from ui import (
    ClockWidget, LyricsWidget, Overlay, OutputWidget, StatsWidget, VolumeWidget,
    WindowsWidget, YouTubeMusicWidget, default_positions, keep_visible)
from warframewidget import WarframeWidget

INSTANCE = "GameHub-single-instance"
LAUNCHER = Path(__file__).resolve().parent.parent / "GLauncher" / "main.py"  # aplicación aparte
WARFRAME = "Warframe.x64.exe"
WARFRAME_CHECK = 3  # segundos entre comprobaciones de si el juego está abierto


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callbacks):
        super().__init__()
        self.callbacks = callbacks  # número de atajo -> acción

    def nativeEventFilter(self, _, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == winpin.WM_HOTKEY and msg.wParam in self.callbacks:
            self.callbacks[msg.wParam]()
            return True, 0
        return False, 0


def app_icon():
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#12181b"))
    painter.drawRoundedRect(2, 2, 60, 60, 14, 14)
    for x, height, color in ((14, 20, "#5cb8e4"), (27, 36, "#f2b544"), (40, 28, "#8bd450")):
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(x, 50 - height, 10, height, 3, 3)
    painter.end()
    return QIcon(pixmap)


class Hub:
    NAMES = {"volumen": "Volumen", "salida": "Salida", "consumo": "Consumo",
             "reloj": "Reloj", "ventanas": "Ventanas", "logros": "Logros",
             "historial": "Historial de juego",
             "warframe": "Warframe (con el juego abierto)", "guia": "Guía",
             "youtube": "YouTube Music", "letra": "Letra"}

    def __init__(self):
        self.config = config.load()
        self.audio = Audio()
        self.stats = Stats()
        self.history = History(config.PATH.with_name("historial.json"))
        self.overlay = Overlay(self.config, self.NAMES)
        self.windows = WindowsWidget(self.overlay)
        self.output = OutputWidget(self.overlay, self.audio, self.config["include_calls"])
        self.achievements = AchievementsWidget(self.overlay, self.config["achievements_view"])
        self.guide = GuideWidget(self.overlay)
        self.warframe = WarframeWidget(self.overlay)
        self.played = HistoryWidget(self.overlay, self.history, self.config["history_days"])
        self.youtube = YouTubeMusicWidget(self.overlay)
        self.widgets = {
            "volumen": VolumeWidget(self.overlay, self.audio),
            "salida": self.output,
            "consumo": StatsWidget(self.overlay, self.stats.gpu_name),
            "reloj": ClockWidget(self.overlay),
            "ventanas": self.windows,
            "logros": self.achievements,
            "historial": self.played,
            "warframe": self.warframe,
            "guia": self.guide,
            "youtube": self.youtube,
            "letra": LyricsWidget(self.overlay),
        }
        self.ticks = 0
        self.games = GameWatch()
        self.actions = Actions(self.audio, self.games, self.history)
        self.remote = remote.Remote(self.actions)
        self.warframe_open = False
        self._previous_window = None
        self._selector = None  # captura en curso
        self._capture_key = False
        self._save_timer = QTimer(singleShot=True, interval=400)
        self._save_timer.timeout.connect(self.save)
        self.timer = QTimer(interval=1000)
        self.timer.timeout.connect(self.tick)

        overlay = self.overlay
        overlay.close_requested.connect(self.hide)
        overlay.show_toggled.connect(lambda key, on: self.set_state(key, "shown", on))
        overlay.click_through_changed.connect(lambda on: self.remember("click_through", on))
        overlay.reset_requested.connect(self.reset_positions)
        overlay.remote_toggled.connect(self.set_remote)
        overlay.remote_code_requested.connect(self.renew_remote_code)
        self.output.calls_changed.connect(lambda on: self.remember("include_calls", on))
        overlay.launcher_requested.connect(self.open_launcher)
        overlay.launcher_button.setVisible(LAUNCHER.is_file())
        self.achievements.launched.connect(lambda: self.hide(restore_focus=False))
        self.achievements.summary_requested.connect(self.show_guide)
        self.guide.started.connect(self.apply_mode)
        self.guide.launched.connect(lambda: self.hide(restore_focus=False))
        self.guide.closed.connect(lambda: overlay.widget_checks["guia"].setChecked(False))
        self.achievements.remembered.connect(self.remember)
        self.played.remembered.connect(self.remember)
        self.achievements.search.picked.connect(lambda: self.type_in(self.achievements))
        self.warframe.page_requested.connect(self.show_guide)
        self.warframe.capture_requested.connect(self.capture)
        self.warframe.search.picked.connect(lambda: self.type_in(self.warframe))
        self._typing = self.achievements  # widget que recibe lo que se escribe
        overlay.typed.connect(self.type_key)
        for key, widget in self.widgets.items():
            widget.pin.setChecked(self.state(key)["pinned"])
            widget.pin_toggled.connect(lambda k, on: self.set_state(k, "pinned", on))
            widget.load_opacities(self.state(key)["background"], self.state(key)["content"])
            widget.opacity_changed.connect(self.set_opacity)
            widget.moved.connect(self._save_timer.start)
        self.place_widgets()

    def start(self):
        leftover = dock.find_window()
        if leftover:
            dock.clear_effects(leftover)
        self.apply_mode()
        self.check_warframe()
        self.read_library()  # si está fijado
        if self.config["remote"]:
            self.set_remote(True)
        self.timer.start()

    def read_library(self):
        if self.achievements.isVisible():
            self.achievements.reload()

    # --- Preferencias ---
    def state(self, key):
        entry = self.config["layout"].setdefault(key, {})
        entry.setdefault("shown", True)
        entry.setdefault("pinned", False)
        initial = "lyrics_background" if key == "letra" else "background"
        entry.setdefault("background", self.config[initial])
        entry.setdefault("content", self.config["content"])
        return entry

    def set_state(self, key, field, value):
        self.state(key)[field] = value
        self.apply_mode()
        if key == "logros" and field == "shown" and value:
            self.read_library()
        if key == "warframe" and field == "shown":
            self.check_warframe()
        if key == "guia" and field == "shown" and not value:
            self.guide.unload()
        self._save_timer.start()

    def show_guide(self, title, url):
        self.overlay.widget_checks["guia"].setChecked(True)
        self.guide.open(title, url)
        if self.overlay.isVisible() or self.state("guia")["pinned"]:
            self.apply_mode()
        else:
            self.open()
        self.guide.raise_()

    # --- Control desde el celular ---
    def set_remote(self, on):
        if on:
            if not self.config["remote_code"]:
                self.remember("remote_code", remote.new_code())
            self.remote.set_code(self.config["remote_code"])
            if not self.remote.start():
                self.overlay.say(f"Otro programa ocupa el puerto {remote.PORT} que usa Mando.")
                on = False
        else:
            self.remote.stop()
        if not on:
            self.actions.link.stop()
        elif not self.actions.link.start():
            self.overlay.say(f"Otro programa ocupa el puerto {musiclink.PORT}: Mando no verá tus listas.")
        self.remember("remote", on)
        self.overlay.show_remote(on, self.config["remote_code"], remote.address())

    def renew_remote_code(self):
        self.remember("remote_code", remote.new_code())
        self.set_remote(True)

    def remember(self, key, value):
        self.config[key] = value
        self._save_timer.start()

    def save(self):
        for key, widget in self.widgets.items():
            self.state(key)["pos"] = [widget.x(), widget.y()]
            if widget.RESIZABLE:
                self.state(key)["size"] = widget.chosen_size.toTuple()
        self.state("youtube")["size"] = list(self.youtube.window_size)
        try:
            config.save(self.config)
        except OSError:
            self.overlay.say("No se pudieron guardar las preferencias.")

    def set_opacity(self, key, field, value):
        state = self.state(key)
        state[field] = value
        self.widgets[key].set_opacities(state["background"] / 100, state["content"] / 100)
        self._save_timer.start()

    # --- Posiciones y visibilidad ---
    def place_widgets(self):
        self.youtube.window_size = tuple(
            self.state("youtube").get("size") or self.youtube.DEFAULT_SIZE)
        screen = QGuiApplication.primaryScreen().geometry().size()
        for key, widget in self.widgets.items():
            if widget.RESIZABLE:
                size = QSize(*self.state(key).get("size") or widget.default_size.toTuple())
                widget.set_size(size.expandedTo(widget.MINIMUM).boundedTo(screen))
        defaults = default_positions(self.widgets, QGuiApplication.primaryScreen().geometry())
        for key, widget in self.widgets.items():
            saved = self.state(key).get("pos")
            widget.move(keep_visible(widget, QPoint(*saved) if saved else defaults[key]))

    def reset_positions(self):
        for key in self.widgets:
            self.state(key).pop("pos", None)
            self.state(key).pop("size", None)
        self.place_widgets()
        self.apply_mode()
        self._save_timer.start()

    def apply_mode(self):
        """Con la capa abierta se ven y se mueven todos; cerrada, solo quedan los fijados."""
        editing = self.overlay.isVisible()
        for key in self.widgets:
            self.apply_widget(key, editing)
        self.tick()

    def apply_widget(self, key, editing):
        state = self.state(key)
        wanted = state["shown"] and (key != "warframe" or self.warframe_open)
        self.widgets[key].apply(wanted and (editing or state["pinned"]), editing,
                                self.config["click_through"])

    # --- Warframe: su widget y su atajo solo existen con el juego abierto ---
    def check_warframe(self):
        running = self.state("warframe")["shown"] and winpin.program_running(WARFRAME)
        if running != self.warframe_open:
            self.warframe_open = running
            self.update_warframe()

    def update_warframe(self):
        self.apply_widget("warframe", self.overlay.isVisible())
        self.set_capture_key()
        if self.warframe_open:
            self.warframe.load()

    # --- Ciclo ---
    def tick(self):
        """Solo consulta lo que se está viendo, y anota el juego abierto."""
        self.ticks += 1
        self.games.check()
        self.history.tick(self.games.game, self.stats.temperature)
        if self.ticks % WARFRAME_CHECK == 0:
            self.check_warframe()
        self.youtube.refresh()  # su ventana sigue viva aunque la barra esté oculta
        for key, widget in self.widgets.items():
            if not widget.isVisible():
                continue
            if key == "consumo":
                widget.update_readings(self.stats.sample())
            elif key == "ventanas" and self.ticks % 2:
                continue
            elif key not in ("youtube", "letra", "guia", "warframe"):
                widget.refresh()

    def toggle(self):
        if self.overlay.isVisible():
            self.hide()
        else:
            self.open()

    def open(self, previous=None):
        """`previous`: ventana a la que volver al cerrar; si no se indica, la que esté delante."""
        if self._selector:
            return
        if not self.overlay.isVisible():
            self._previous_window = previous or winpin.foreground_window()
        self.overlay.setGeometry(QGuiApplication.primaryScreen().geometry())
        self.overlay.show()
        self.overlay.activateWindow()
        self.overlay.setFocus()
        self.apply_mode()
        self.check_warframe()
        self.windows.refresh()
        self.read_library()
        if self.warframe.isVisible():
            self.warframe.load()
        self.type_in(self.achievements)

    def open_launcher(self):
        winpin.allow_focus()
        subprocess.Popen([Path(sys.executable).with_name("pythonw.exe"), LAUNCHER],
                         cwd=LAUNCHER.parent)
        self.hide(restore_focus=False)

    def type_in(self, widget):
        self._typing = widget

    def type_key(self, event):
        if self._typing.isVisible():
            self._typing.type_key(event)

    def hide(self, restore_focus=True):
        docked = self.youtube.docked
        ours = self.overlay.isActiveWindow() or self.guide.isActiveWindow() \
            or self.overlay.menu_open() or (
            docked is not None and winpin.foreground_window() == docked.hwnd)
        restore_focus = restore_focus and ours
        self.overlay.hide()
        self.apply_mode()
        if restore_focus and self._previous_window:
            winpin.focus_window(self._previous_window)  # vuelve al juego

    # --- Captura de un nombre en la pantalla ---
    def set_capture_key(self):
        """El atajo solo se reserva mientras el widget está disponible."""
        wanted = self.state("warframe")["shown"] and self.warframe_open
        if wanted and not self._capture_key:
            self._capture_key = winpin.register_hotkey(
                winpin.CAPTURE_ID, winpin.VK_PIPE, winpin.MOD_ALT)
        elif not wanted and self._capture_key:
            winpin.unregister_hotkey(winpin.CAPTURE_ID)
            self._capture_key = False
        self.warframe.set_shortcut("Alt+|" if self._capture_key else "")

    def capture(self):
        """Congela la pantalla para marcar un nombre. Solo cuando el usuario lo pide."""
        if self._selector:
            return
        opened = self.overlay.isVisible()
        previous = self._previous_window if opened else winpin.foreground_window()
        self._selector = True
        if opened:
            self.hide(restore_focus=False)
        # Windows tarda un poco en quitar la capa de la pantalla
        QTimer.singleShot(250 if opened else 0, lambda: self._select(opened, previous))

    def _select(self, opened, previous):
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self._selector = Selector(screen)
        self._selector.chosen.connect(lambda image: self._captured(image, previous))
        self._selector.cancelled.connect(lambda: self._capture_cancelled(opened, previous))
        self._selector.begin()

    def _captured(self, image, previous):
        self._selector = None
        self.open(previous)
        self.type_in(self.warframe)
        self.warframe.read(image)

    def _capture_cancelled(self, opened, previous):
        self._selector = None
        if opened:
            self.open(previous)
        elif previous:
            winpin.focus_window(previous)

    def close(self):
        self.timer.stop()
        self.history.close()
        self.remote.stop()
        self.actions.link.stop()
        if self._capture_key:
            winpin.unregister_hotkey(winpin.CAPTURE_ID)
        self.save()
        self.guide.unload()
        self.windows.release_windows()
        self.youtube.detach(minimize=False)


def already_running():
    """Si ya hay un hub abierto, le pide que se muestre."""
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE)
    if not socket.waitForConnected(300):
        return False
    winpin.allow_focus()
    socket.disconnectFromServer()
    return True


def main():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GameHub")
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)  # lo exige el navegador de la guía
    # El navegador prueba OpenGL aunque no lo use, y cargar el de NVIDIA puede tardar 10 s
    QApplication.setAttribute(Qt.AA_UseSoftwareOpenGL)
    # Al mostrar los widgets, Qt daría ventana propia a la barra y al aviso, con fondo negro
    QApplication.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if already_running():
        return 0
    app.setWindowIcon(app_icon())
    hub = Hub()

    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(INSTANCE)

    def second_launch():
        server.nextPendingConnection().deleteLater()
        hub.open()

    server.newConnection.connect(second_launch)

    tray = QSystemTrayIcon(app.windowIcon())
    tray.setToolTip("Game Hub (Win+G)")
    menu = QMenu()
    menu.addAction("Abrir Game Hub", hub.open)
    menu.addAction("Salir", app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: hub.toggle() if reason == QSystemTrayIcon.Trigger else None)
    tray.show()

    hub.actions.announced.connect(lambda text: tray.showMessage("Game Hub", text))

    hotkey = HotkeyFilter({winpin.HOTKEY_ID: hub.toggle, winpin.WIN_G_ID: hub.toggle,
                           winpin.CAPTURE_ID: hub.capture})
    app.installNativeEventFilter(hotkey)
    alternative = winpin.register_hotkey()
    win_g = winpin.WinG()
    if not win_g.start():
        hint = "Usa Ctrl+Alt+G" if alternative else "Ábrelo desde este icono"
        tray.showMessage("Game Hub", f"No se pudo capturar Win+G. {hint}.")

    app.aboutToQuit.connect(hub.close)
    hub.start()
    if "--background" not in sys.argv:
        hub.open()
    code = app.exec()
    win_g.stop()
    winpin.unregister_hotkey()
    return code


if __name__ == "__main__":
    sys.exit(main())
