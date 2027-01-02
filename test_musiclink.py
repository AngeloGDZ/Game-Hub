"""Pruebas del enlace con la extensión. No necesitan Windows: python test_musiclink.py"""
import base64
import hashlib
import http.client
import json
import threading
import time
import unittest
from pathlib import Path

import musiclink
from remote import Refused


class LinkTest(unittest.TestCase):
    def setUp(self):
        self.link = musiclink.MusicLink(0)
        self.assertTrue(self.link.start())
        self.port = self.link._server.server_address[1]
        self.addCleanup(self.link.stop)

    def post(self, path, data, origin=musiclink.EXTENSION):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        self.addCleanup(connection.close)
        connection.request("POST", path, json.dumps(data), {"Origin": origin} if origin else {})
        reply = connection.getresponse()
        return reply.status, json.loads(reply.read())

    def window(self, client, app=True, answer=lambda order: {"value": {"by": order["what"]}}):
        def run():
            try:
                order = self.post("/espera", {"client": client, "app": app})[1]
                if order:
                    self.post("/resultado", {"id": order["id"], "client": client, **answer(order)})
            except OSError:
                pass  # la prueba terminó antes
        before = len(self.link._windows)
        threading.Thread(target=run, daemon=True).start()
        while len(self.link._windows) == before:
            time.sleep(0.01)

    def test_identity(self):
        key = json.loads((Path(__file__).parent / "extension/manifest.json").read_text("utf-8"))["key"]
        found = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32].translate(
            str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
        self.assertEqual(musiclink.EXTENSION, f"chrome-extension://{found}")
        for origin in (None, "https://music.youtube.com", "chrome-extension://otra"):
            self.assertEqual(self.post("/espera", {"client": "x"}, origin)[0], 403)
        self.assertFalse(self.link.connected)

    def test_order(self):
        with self.assertRaises(Refused):
            self.link.ask("cola")
        self.window("a")
        self.assertTrue(self.link.connected)
        self.assertEqual(self.link.ask("cola"), {"by": "cola"})
        self.window("b", answer=lambda _: {"error": "No hay"})
        with self.assertRaisesRegex(Refused, "No hay"):
            self.link.ask("cola")

    def test_app_goes_first(self):
        who = []
        self.window("app", True, lambda _: who.append("app") or {"value": {}})
        self.window("tab", False, lambda _: who.append("tab") or {"value": {}})
        self.link.ask("cola")
        self.assertEqual(who, ["app"])

    def test_waits_for_reload(self):
        self.window("old", answer=lambda _: {"value": {"leaves": True}})
        self.link.ask("tocar")
        # Antes de cargar alcanza a preguntar otra vez: no debe recibir la orden que sigue
        threading.Thread(target=self.post, args=("/espera", {"client": "old", "app": True}), daemon=True).start()
        self.assertTrue(self.link.connected)
        threading.Timer(0.3, self.window, ("new",)).start()
        self.assertEqual(self.link.ask("cola"), {"by": "cola"})

    def test_silence(self):
        self.window("a", answer=lambda _: time.sleep(1) or {"value": {}})
        with self.assertRaisesRegex(Refused, "no respondió"):
            self.link.ask("cola", timeout=0.3)
        self.assertEqual((self.link._orders, self.link._answers), ([], {}))


if __name__ == "__main__":
    unittest.main()
