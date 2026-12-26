"""Qué juego está en marcha, para los widgets que dependen de él."""
import threading
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

import accounts
import library
import winpin

WARFRAME_EXE = "Warframe.x64.exe"
STEAM_CHECK, OTHER_CHECK = 3, 15  # segundos entre comprobaciones; la segunda recorre los programas


@dataclass(frozen=True)
class Playing:
    key: str  # tienda_id
    title: str
    steam: str = ""  # número en Steam

    @property
    def warframe(self):
        return self.key == "warframe"


WARFRAME = Playing("warframe", "Warframe", "230410")


class GameWatch(QObject):
    """`check` se llama cada segundo; lo lento va en otro hilo."""
    changed = Signal(object)  # Playing o None
    _found = Signal(object)

    def __init__(self):
        super().__init__()
        self.game = None
        self._copies = None  # clave -> copia instalada
        self._ticks = self._app = 0
        self._busy = False
        self._found.connect(self._received)

    def check(self):
        self._ticks += 1
        if self._ticks % STEAM_CHECK != 1:
            return
        app = accounts.steam_value("RunningAppID") or 0
        # Steam ya lo da por abierto durante su programa de inicio
        if str(app) == WARFRAME.steam or winpin.program_running(WARFRAME_EXE):
            self._app = app
            self._set(WARFRAME)
            return
        changed, self._app = app != self._app, app
        if app and self.game and self.game.key == f"steam_{app}":
            return
        if app or changed or self.game == WARFRAME or self._ticks % OTHER_CHECK == 1:
            if not self._busy:
                self._busy = True
                threading.Thread(target=self._look, args=(app,), daemon=True).start()

    def _look(self, app):
        game = None
        try:
            game = self._running(app)
        finally:
            try:
                self._found.emit((app, game))
            except RuntimeError:
                pass  # la aplicación se está cerrando

    def _running(self, app):
        key = f"steam_{app}"
        if self._copies is None or (app and key not in self._copies):
            self._copies = {copy.key: copy for game in library.scan(accounts.load())
                            for copy in game.copies if copy.folder}
        if app:
            copy = self._copies.get(key)
            return Playing(key, copy.title, str(app)) if copy else None
        folders = {copy.folder: copy for copy in self._copies.values() if copy.store != "steam"}
        copy = folders.get(accounts.running_game(folders))
        if copy is None:
            return None
        steam = next((r[6:] for r in map(str.lower, copy.related) if r.startswith("steam_")), "")
        return Playing(copy.key, copy.title, steam)

    def _received(self, result):
        self._busy = False
        app, game = result
        # Mientras se buscaba pudo abrirse o cerrarse otro
        if app == (accounts.steam_value("RunningAppID") or 0):
            self._set(game)

    def _set(self, game):
        if game != self.game:
            self.game = game
            self.changed.emit(game)
