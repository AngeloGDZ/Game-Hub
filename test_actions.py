"""Pruebas de lo que responde a Mando, sin Windows: python test_actions.py (necesita PySide6)"""
import sys
import unittest
from types import SimpleNamespace as Fake
from unittest.mock import MagicMock, patch

for name in "winreg accounts library winpin media stats powermode".split():
    sys.modules[name] = MagicMock()
import remoteactions  # noqa: E402
from gamewatch import WARFRAME  # noqa: E402

sys.modules["powermode"].MODES = {"maximo": "", "normal": "", "ahorro": ""}


class ActionsTest(unittest.TestCase):
    def setUp(self):
        audio = MagicMock()
        audio.master.return_value = (0.45, False)
        audio.default_id.return_value, audio.outputs.return_value = "a", [("a", "Audífonos")]
        self.games, self.history = Fake(game=None), MagicMock()
        self.history.live_seconds.return_value = 4320
        with patch.object(remoteactions, "pc_name", return_value="Victus"):
            self.actions = remoteactions.Actions(audio, self.games, self.history)
        self.actions._sample = lambda: {"gpu_name": "RTX"}
        self.actions._media.now = None
        sys.modules["powermode"].current.return_value = "maximo"

    def test_state(self):
        state = self.actions("estado", {})
        self.assertEqual((state["name"], state["mode"], state["song"], state["game"], state["game_seconds"]),
                         ("Victus", "maximo", None, None, None))
        self.games.game = WARFRAME
        self.actions._media.now = Fake(track=Fake(title="Marea", artist="Costa", duration=222),
                                       playing=True, current_position=lambda: 84.4)
        state = self.actions("estado", {})
        self.assertEqual((state["game_key"], state["game_seconds"]), ("warframe", 4320))
        self.assertEqual(state["song"], {"title": "Marea", "artist": "Costa", "playing": True,
                                         "position": 84, "duration": 222})

    def test_finds_other_copies(self):
        game = Fake(copies=[Fake(key="gog_1"), Fake(key="steam_230410")])
        self.actions._games = lambda: {"gog_1": game}
        for key in ("gog_1", "steam_230410", "warframe"):
            self.assertIs(self.actions._game(key), game)
        with self.assertRaises(remoteactions.Refused):
            self.actions._game("steam_1")

    def test_song_cover(self):
        cover = sys.modules["media"].cover
        cover.return_value = b"jpg"
        self.assertEqual(self.actions("portada", {"key": "cancion|A|B"}), b"jpg")
        cover.assert_called_with("A|B")
        cover.return_value = None
        with self.assertRaises(remoteactions.Refused):
            self.actions("portada", {"key": "cancion|A"})

    def test_youtube(self):
        with patch.object(self.actions.link, "ask", return_value={"items": []}) as ask:
            self.assertEqual(self.actions("ytm", {"what": "buscar", "data": {"text": "x"}}), {"items": []})
            ask.assert_called_with("buscar", {"text": "x"})
        self.assertFalse(self.actions("estado", {})["ytm"])

    def test_mode(self):
        choose = sys.modules["powermode"].choose
        choose.return_value = True
        self.assertEqual(self.actions("modo", {"name": "ahorro"}), {})
        choose.return_value = False
        for name in ("ahorro", "turbo"):
            with self.assertRaises(remoteactions.Refused):
                self.actions("modo", {"name": name})


if __name__ == "__main__":
    unittest.main()
