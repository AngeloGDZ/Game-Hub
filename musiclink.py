"""Une a Game Hub con la extensión de YouTube Music (carpeta `extension`).

La extensión pregunta si hay órdenes y deja aquí las respuestas. Solo escucha en este PC y solo
atiende a esa extensión: el navegador dice quién pregunta y una página web no puede fingirlo.
No depende de Windows ni de Qt.
"""
import json
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler

from remote import Refused

PORT = 47802
EXTENSION = "chrome-extension://jpieiibmmchgjbhnhhieeogbpaajfndk"  # sale de "key" en manifest.json
POLL = 20  # segundos que se retiene una pregunta sin órdenes
ALIVE = 6  # una ventana que no vuelve a preguntar en este tiempo se cerró
RELOAD = 15  # lo que puede tardar la página en volver cuando carga una lista
MAX_BODY = 4 * 1024 ** 2


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 40

    def log_message(self, *_):
        pass

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if self.headers.get("Origin") != EXTENSION or not length.isdigit() or int(length) > MAX_BODY:
            self.close_connection = True
            return self._reply(403, {})
        try:
            data = json.loads(self.rfile.read(int(length)))
            action = {"/espera": self.server.link.wait, "/resultado": self.server.link.finish}[self.path]
            self._reply(200, action(data))
        except (ValueError, KeyError, TypeError, AttributeError):
            self._reply(400, {})

    def _reply(self, code, result):
        body = json.dumps(result).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False

    def handle_error(self, *_):
        pass  # se cerró la ventana


class MusicLink:
    def __init__(self, port=PORT):
        self._port, self._server = port, None
        self._change = threading.Condition()
        self._windows = {}  # cliente -> [es la app instalada, orden de llegada, preguntas abiertas, última vez]
        self._arrivals = self._last_id = 0
        self._leaving = {}  # cliente cuya página está por cargar de nuevo -> hasta cuándo no cuenta
        self._back_by = 0  # hasta cuándo se espera que vuelva una página que está cargando
        self._orders, self._answers = [], {}

    def start(self):
        if self._server:
            return True
        try:
            self._server = _Server(("127.0.0.1", self._port), _Handler)
        except OSError:
            return False
        self._server.link = self
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return True

    def stop(self):
        server, self._server = self._server, None
        if server:
            server.shutdown()
            server.server_close()
            with self._change:
                self._windows.clear()
                self._change.notify_all()

    def _chosen(self):
        """La ventana que recibe las órdenes: antes la app que una pestaña, y antes la más nueva."""
        now = time.monotonic()
        self._windows = {c: w for c, w in self._windows.items() if w[2] or now - w[3] < ALIVE}
        return max(self._windows, key=lambda c: self._windows[c][:2], default=None)

    @property
    def connected(self):
        with self._change:
            return self._chosen() is not None or time.monotonic() < self._back_by

    # --- Extensión ---
    def wait(self, data):
        client, limit = str(data["client"]), time.monotonic() + POLL
        with self._change:
            while (left := self._leaving.get(client, 0) - time.monotonic()) > 0 and self._server:
                self._change.wait(left)
            self._leaving.pop(client, None)
            if client not in self._windows:
                self._arrivals += 1
                self._windows[client] = [bool(data.get("app")), self._arrivals, 0, 0]
                self._back_by = 0
            window = self._windows[client]
            window[2] += 1
            self._change.notify_all()
            try:
                while self._server and client in self._windows:
                    if self._orders and self._chosen() == client:
                        return self._orders.pop(0)
                    left = limit - time.monotonic()
                    if left <= 0:
                        break
                    self._change.wait(left)
                return {}
            finally:
                window[2] -= 1
                window[3] = time.monotonic()

    def finish(self, data):
        with self._change:
            if data["id"] in self._answers:
                self._answers[data["id"]] = data
                if isinstance(data.get("value"), dict) and data["value"].get("leaves"):
                    # Lo que esa página alcance a preguntar antes de cargar se perdería
                    self._back_by = time.monotonic() + RELOAD
                    self._windows.pop(data.get("client"), None)
                    self._leaving[data.get("client")] = self._back_by
                self._change.notify_all()
        return {}

    # --- Mando ---
    def ask(self, what, data=None, timeout=9):
        if not self.connected:
            raise Refused("Abre YouTube Music en el PC, con la extensión instalada")
        limit = time.monotonic() + timeout
        with self._change:
            self._last_id += 1
            order = {"id": self._last_id, "what": what, "data": data or {}}
            self._orders.append(order)
            self._answers[order["id"]] = None
            self._change.notify_all()
            while self._answers[order["id"]] is None and (left := limit - time.monotonic()) > 0:
                self._change.wait(left)
            answer = self._answers.pop(order["id"])
            if order in self._orders:
                self._orders.remove(order)
        if answer is None:
            raise Refused("YouTube Music no respondió")
        if "value" not in answer:
            raise Refused(str(answer.get("error") or "YouTube Music no pudo hacerlo")[:200])
        return answer["value"]
