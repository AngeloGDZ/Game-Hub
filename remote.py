"""Recibe órdenes de Mando, la app del celular, por la red de la casa.

El código de emparejamiento no viaja: de él sale una clave con la que se firma cada orden y cada
respuesta. Así nadie más en la red puede dar órdenes, aunque los datos en sí no van cifrados.
No depende de Windows ni de Qt.
"""
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler

PORT = 47800
SEARCH_PORT = 47801
SEARCH = b"GAMEHUB?"
LETTERS = "ABCDEFGHJKMNPQRSTVWXYZ23456789"  # sin las que se confunden
WINDOW = 60  # segundos de diferencia que se aceptan en la hora de una orden
MAX_BODY = 4096


class Refused(Exception):
    """La orden se entendió, pero no se puede cumplir. El texto se muestra en el celular."""


def new_code():
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(3))


def key_from(code):
    plain = re.sub(r"[^A-Z0-9]", "", code.upper())
    return hashlib.pbkdf2_hmac("sha256", plain.encode(), b"game-hub-mando", 200_000)


def sign(key, *parts):
    return hmac.new(key, "\n".join(parts).encode(), hashlib.sha256).hexdigest()


def digest(body):
    return hashlib.sha256(body).hexdigest()


def address():
    """Dirección del PC en su red, o "" sin conexión. No envía nada."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
        except OSError:
            return ""


def local(client):
    try:
        ip = ipaddress.ip_address(client)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 15

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path != "/hola":
            return self._reply(404, {"error": "No existe"})
        self._reply(200, {"app": "game-hub", "name": socket.gethostname(),
                          "time": round(time.time() * 1000)})

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > MAX_BODY:
            self.close_connection = True
            return self._reply(400, {"error": "Orden inválida"})
        body = self.rfile.read(int(length))
        remote = self.server.remote
        nonce = self.headers.get("X-Nonce", "")
        if not remote.accepts(self.path, self.headers.get("X-Time", ""), nonce,
                              self.headers.get("X-Sign", ""), body):
            return self._reply(401, {"error": "El código no coincide"})
        try:
            params = json.loads(body or b"{}")
            if not isinstance(params, dict):
                raise ValueError
            code, result = 200, remote.act(self.path.removeprefix("/api/"), params)
        except Refused as error:
            code, result = 409, {"error": str(error)}
        except (ValueError, KeyError, TypeError):
            code, result = 400, {"error": "Orden inválida"}
        except Exception:  # un fallo de una orden no puede tumbar el receptor
            code, result = 500, {"error": "Game Hub no pudo hacerlo"}
        self._reply(code, result, nonce)

    def _reply(self, code, result, nonce=None):
        body = result if isinstance(result, bytes) \
            else json.dumps(result, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        if nonce is not None:
            self.send_header("X-Sign", sign(self.server.remote.key, nonce, str(code), digest(body)))
        self.end_headers()
        self.wfile.write(body)


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False  # en Windows permitiría que otro programa tome el puerto

    def verify_request(self, _, client):
        return local(client[0])

    def handle_error(self, *_):
        pass  # el celular cortó la conexión


class Remote:
    def __init__(self, act, host="0.0.0.0", port=PORT, search_port=SEARCH_PORT):
        self.act = act  # act(orden, datos) -> dict o bytes
        self.key = b""
        self._where, self._search_port = (host, port), search_port
        self._server = self._finder = None
        self._seen, self._lock = {}, threading.Lock()  # órdenes ya recibidas

    @property
    def running(self):
        return self._server is not None

    def set_code(self, code):
        self.key = key_from(code)

    def start(self):
        """Devuelve si quedó escuchando."""
        if self.running:
            return True
        try:
            self._server = _Server(self._where, _Handler)
        except OSError:
            return False
        self._server.remote = self
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        try:
            self._finder = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._finder.bind((self._where[0], self._search_port))
            threading.Thread(target=self._answer, args=(self._finder,), daemon=True).start()
        except OSError:
            self._finder.close()
            self._finder = None  # se puede conectar igual escribiendo la dirección
        return True

    def stop(self):
        server, self._server = self._server, None
        finder, self._finder = self._finder, None
        if finder:
            finder.close()
        if server:
            server.shutdown()
            server.server_close()

    def _answer(self, finder):
        """Responde a la app cuando busca el PC."""
        while self._finder is finder:
            try:
                data, client = finder.recvfrom(64)
                if data == SEARCH and local(client[0]):
                    finder.sendto(json.dumps({"name": socket.gethostname(),
                                              "port": self._server.server_address[1]}).encode(), client)
            except (OSError, AttributeError):
                if self._finder is not finder:
                    return
                time.sleep(0.2)  # Windows avisa así que un celular ya no escucha

    def accepts(self, path, moment, nonce, signature, body):
        if not self.key or not path.startswith("/api/") or not re.fullmatch(r"[0-9a-f]{32}", nonce) \
                or not re.fullmatch(r"\d{1,15}", moment):
            return False
        if not hmac.compare_digest(sign(self.key, path, moment, nonce, digest(body)).encode(),
                                   signature.encode("utf-8", "replace")):
            return False
        now = time.time()
        if abs(now - int(moment) / 1000) > WINDOW:
            return False
        with self._lock:
            self._seen = {n: t for n, t in self._seen.items() if now - t < WINDOW * 3}
            if nonce in self._seen:
                return False  # copia de una orden anterior
            self._seen[nonce] = now
        return True
