"""Lo que Mando puede ver y hacer en este PC."""
import ctypes
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import psutil
from PySide6.QtCore import QObject, Signal

import accounts
import library
from remote import Refused
from stats import Stats

MEDIA_KEYS = {"siguiente": 0xB0, "anterior": 0xB1, "pausa": 0xB3}
POWER = {"apagar": "/s", "reiniciar": "/r"}
WAIT = 30  # segundos para arrepentirse antes de apagar o reiniciar
LIBRARY_AGE = 60  # segundos que vale la última lectura de las bibliotecas
MAX_COVER = 4 * 1024 ** 2


class Actions(QObject):
    """Las órdenes llegan en hilos del receptor; el sonido y los juegos se usan desde el de Qt."""
    announced = Signal(str)
    _call = Signal(object, object)

    def __init__(self, audio, games, history):
        super().__init__()
        self.audio, self.games, self.history = audio, games, history
        self._call.connect(self._run)
        # psutil mide el uso de CPU entre dos consultas del mismo hilo: este es solo para eso
        self._sampler = ThreadPoolExecutor(1)
        self._stats = None
        self._reading, self._read_at = None, 0
        self._library, self._scanned_at = {}, 0
        self._library_lock, self._power_lock = threading.Lock(), threading.Lock()
        self._power = None  # (orden, momento en que se cumple, temporizador)

    def __call__(self, order, params):
        action = {"estado": self.state, "juegos": self.library, "portada": self.cover,
                  "abrir": self.open, "volumen": self.volume, "salida": self.output,
                  "musica": self.music, "energia": self.power, "historial": self.played}.get(order)
        if action is None:
            raise Refused("Actualiza Game Hub: no conoce esa orden")
        return action(**params)

    # --- Hilo de Qt ---
    def _run(self, function, future):
        try:
            future.set_result(function())
        except Exception as error:
            future.set_exception(error)

    def _in_qt(self, function):
        future = Future()
        self._call.emit(function, future)
        return future.result(timeout=8)

    # --- Estado ---
    def _sample(self):
        if self._stats is None:
            self._stats = Stats()
            time.sleep(0.2)  # la primera lectura de CPU necesita un intervalo
        if time.monotonic() - self._read_at > 0.8:
            self._reading, self._read_at = self._stats.sample(), time.monotonic()
        return {name: {"percent": r.percent, "detail": r.detail}
                for name, r in self._reading.items()} | {"gpu_name": self._stats.gpu_name}

    def state(self):
        def sound():
            master = self.audio.master()
            return {"volume": round(master[0] * 100) if master else None,
                    "muted": bool(master and master[1]),
                    "output": self.audio.default_id(),
                    "outputs": [{"id": i, "name": n} for i, n in self.audio.outputs()],
                    "game": self.games.game.title if self.games.game else None}
        battery = psutil.sensors_battery()
        power = self._power
        return self._in_qt(sound) | {
            "stats": self._sampler.submit(self._sample).result(timeout=8),
            "battery": battery and {"percent": round(battery.percent), "plugged": battery.power_plugged},
            "power": power and {"order": power[0], "seconds": max(0, round(power[1] - time.monotonic()))}}

    # --- Juegos ---
    def _games(self):
        with self._library_lock:
            if not self._library or time.monotonic() - self._scanned_at > LIBRARY_AGE:
                games = [g for g in library.scan(accounts.load()) if g.installed]
                games.sort(key=lambda g: (-g.played, g.title.lower()))
                self._library = {g.copies[0].key: g for g in games}
                self._scanned_at = time.monotonic()
            return self._library

    def _game(self, key):
        game = self._games().get(key)
        if game is None:
            raise Refused("Ese juego ya no está instalado")
        return game

    def library(self):
        return {"games": [{"key": key, "title": g.title, "store": library.STORES[g.copies[0].store],
                           "minutes": g.minutes, "played": round(g.played), "cover": bool(g.cover)}
                          for key, g in self._games().items()]}

    def cover(self, key):
        try:
            path = Path(self._game(key).cover)
            if path.stat().st_size > MAX_COVER:
                raise Refused("La portada es muy grande")
            return path.read_bytes()
        except OSError:
            raise Refused("Sin portada") from None

    def open(self, key):
        game = self._game(key)
        try:
            self._in_qt(game.copies[0].open)
        except OSError:
            raise Refused("Windows no pudo abrir el juego") from None
        return {}

    def played(self, days=7):
        return self.history.report(min(366, max(0, int(days))))

    # --- Sonido ---
    def volume(self, value=None, muted=None):
        if value is not None:
            level = min(100, max(0, int(value))) / 100
            self._in_qt(lambda: self.audio.set_master(level))
        if muted is not None:
            self._in_qt(lambda: self.audio.set_master_muted(bool(muted)))
        return {}

    def output(self, id):
        def change():
            return any(i == id for i, _ in self.audio.outputs()) and self.audio.set_default(id, False)
        if not self._in_qt(change):
            raise Refused("No se pudo cambiar la salida de audio")
        return {}

    def music(self, key):
        """Las mismas teclas multimedia de un teclado."""
        code = MEDIA_KEYS[key]
        ctypes.windll.user32.keybd_event(code, 0, 1, 0)
        ctypes.windll.user32.keybd_event(code, 0, 1 | 2, 0)
        return {}

    # --- Energía ---
    def power(self, order):
        if order == "bloquear":
            if not ctypes.windll.user32.LockWorkStation():
                raise Refused("Windows no permitió bloquear")
        elif order == "cancelar":
            with self._power_lock:
                if self._power:
                    self._power[2].cancel()
                    self._power = None
                    self.announced.emit("Se canceló desde el celular.")
        elif order == "suspender":
            # Espera un poco para que la respuesta alcance a llegar al celular
            timer = threading.Timer(1.5, lambda: ctypes.windll.powrprof.SetSuspendState(0, 0, 0))
            timer.daemon = True
            timer.start()
        elif order in POWER:
            with self._power_lock:
                if self._power:
                    self._power[2].cancel()
                timer = threading.Timer(WAIT, self._shut_down, (order,))
                timer.daemon = True
                self._power = order, time.monotonic() + WAIT, timer
                timer.start()
            self.announced.emit(f"El celular pidió {order} en {WAIT} segundos.")
        else:
            raise Refused("Orden de energía desconocida")
        return {}

    def _shut_down(self, order):
        with self._power_lock:
            self._power = None
        # Con /t 0 y sin /f, Windows no cierra a la fuerza un programa con cambios sin guardar
        subprocess.run(["shutdown", POWER[order], "/t", "0"], creationflags=0x08000000)
