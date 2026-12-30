"""Pruebas del receptor. No necesitan Windows: python test_remote.py"""
import http.client
import json
import secrets
import socket
import time
import unittest

import remote


class RemoteTest(unittest.TestCase):
    def setUp(self):
        self.orders = []

        def act(order, params):
            self.orders.append((order, params))
            if order == "no":
                raise remote.Refused("Así no")
            if order == "falla":
                raise RuntimeError
            return b"\x00imagen" if order == "portada" else {"ok": "ñ"}
        self.remote = remote.Remote(act, "127.0.0.1", 0, 0)
        self.code = remote.new_code()
        self.remote.set_code(self.code)
        self.assertTrue(self.remote.start())
        self.port = self.remote._server.server_address[1]
        self.addCleanup(self.remote.stop)

    def send(self, order, params=None, key=None, moment=None, nonce=None, tamper=None):
        key = key or remote.key_from(self.code.lower().replace("-", " "))
        body = json.dumps(params or {}).encode()
        moment = str(moment or round(time.time() * 1000))
        nonce = nonce or secrets.token_hex(16)
        path = f"/api/{order}"
        signature = remote.sign(key, path, moment, nonce, remote.digest(body))
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("POST", path, tamper or body,
                           {"X-Time": moment, "X-Nonce": nonce, "X-Sign": signature})
        reply = connection.getresponse()
        content = reply.read()
        if reply.status != 401:
            self.assertEqual(reply.headers["X-Sign"],
                             remote.sign(key, nonce, str(reply.status), remote.digest(content)))
        return reply.status, content

    def test_orders(self):
        self.assertEqual(self.send("volumen", {"value": 40}), (200, '{"ok": "ñ"}'.encode()))
        self.assertEqual(self.orders, [("volumen", {"value": 40})])
        self.assertEqual(self.send("portada"), (200, b"\x00imagen"))
        self.assertEqual(self.send("no")[0], 409)
        self.assertEqual(self.send("falla")[0], 500)

    def test_rejects(self):
        self.assertEqual(self.send("x", key=remote.key_from("OTRA"))[0], 401)
        self.assertEqual(self.send("x", moment=round(time.time() * 1000) - 120_000)[0], 401)
        self.assertEqual(self.send("x", {"value": 10}, tamper=b'{"value": 99}')[0], 401)
        nonce = secrets.token_hex(16)
        self.assertEqual(self.send("x", nonce=nonce)[0], 200)
        self.assertEqual(self.send("x", nonce=nonce)[0], 401)
        self.assertEqual(len(self.orders), 1)

    def test_new_code_disconnects(self):
        self.remote.set_code(remote.new_code())
        self.assertEqual(self.send("x")[0], 401)

    def test_big_body(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request("POST", "/api/x", b"x" * 5000)
        self.assertEqual(connection.getresponse().status, 400)
        connection.close()

    def test_search(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as finder:
            finder.settimeout(3)
            finder.sendto(b"otra cosa", self.remote._finder.getsockname())
            finder.sendto(remote.SEARCH, self.remote._finder.getsockname())
            self.assertEqual(json.loads(finder.recv(500))["port"], self.port)

    def test_restart_and_local(self):
        self.remote.stop()
        self.assertFalse(self.remote.running)
        self.assertTrue(remote.local("192.168.1.9"))
        self.assertFalse(remote.local("8.8.8.8"))


if __name__ == "__main__":
    unittest.main()
