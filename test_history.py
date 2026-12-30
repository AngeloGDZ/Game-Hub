"""Pruebas del historial. No necesitan Windows: python test_history.py"""
import tempfile
import unittest
from collections import namedtuple
from datetime import datetime
from pathlib import Path

from history import CURVE_POINTS, History, duration, weekday

Game = namedtuple("Game", "key title")
HADES, CELESTE = Game("steam_1", "Hades"), Game("steam_2", "Celeste")


class HistoryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sub" / "historial.json"
        self.now = datetime(2026, 12, 30, 20, 0).timestamp()
        self.history = self.open()

    def open(self):
        return History(self.path, lambda: self.now)

    def play(self, game, seconds, temperature=70):
        for _ in range(seconds):
            self.history.tick(game, lambda: temperature)
            self.now += 1

    def test_hours_and_temperature(self):
        self.play(HADES, 1801, 70)
        self.play(HADES, 1800, 80)
        self.play(CELESTE, 601, None)
        self.play(None, 5)
        report = self.history.report(7)
        self.assertEqual([(g["title"], g["seconds"]) for g in report["games"]],
                         [("Hades", 3600), ("Celeste", 600)])
        self.assertEqual((report["games"][0]["average"], report["games"][0]["max"]), (75, 80))
        self.assertIsNone(report["games"][1]["average"])
        self.assertEqual((report["seconds"], report["days"][-1]),
                         (4200, {"date": "2026-12-30", "seconds": 4200}))
        self.assertEqual((len(report["days"]), report["playing"]), (7, None))

    def test_ignores_short_ones_and_suspended_time(self):
        self.play(CELESTE, 40)
        self.play(HADES, 301)
        self.now += 8 * 3600
        self.play(HADES, 301)
        self.play(None, 1)
        games = self.history.report(7)["games"]
        self.assertEqual([g["title"] for g in games], ["Hades"])
        self.assertAlmostEqual(games[0]["seconds"], 600, delta=10)
        self.assertEqual(games[0]["count"], 1)

    def test_splits_midnight(self):
        self.now = datetime(2026, 12, 30, 23, 50).timestamp()
        self.play(HADES, 1201)
        days = {d["date"]: d["seconds"] for d in self.history.report(7)["days"]}
        self.assertAlmostEqual(days["2026-12-30"], 600, delta=10)
        self.assertAlmostEqual(days["2026-12-31"], 600, delta=10)
        self.assertAlmostEqual(self.history.report(1)["seconds"], 600, delta=10)

    def test_periods(self):
        self.play(HADES, 601)
        self.play(None, 1)
        self.now += 10 * 86400
        self.assertEqual(self.history.report(7)["games"], [])
        self.assertEqual(self.history.report(30)["seconds"], 600)
        self.assertEqual((self.history.report(0)["seconds"], self.history.report(0)["days"]), (600, []))

    def test_survives_a_restart(self):
        self.play(HADES, 601)
        self.history = self.open()  # sin cerrar: como tras un corte de luz
        self.assertGreaterEqual(self.history.report(7)["seconds"], 530)
        self.play(HADES, 601)
        self.history.close()
        game, = self.open().report(7)["games"]
        self.assertEqual(game["count"], 1)
        self.assertFalse(list(self.path.parent.glob("*.tmp")))

    def test_keeps_a_damaged_file_aside(self):
        self.path.parent.mkdir()
        self.path.write_text('{"sessions": [{"title"')
        self.assertEqual(self.open().report(7)["games"], [])
        self.assertFalse(self.path.exists())
        self.assertEqual(len(list(self.path.parent.iterdir())), 1)

    def test_curve_stays_small(self):
        self.play(HADES, 6 * 3600, 70)
        self.play(HADES, 6 * 3600, 90)
        session = self.history.report(7)["games"][0]["sessions"][0]
        self.assertTrue(session["live"])
        self.assertLessEqual(len(session["curve"]), CURVE_POINTS)
        self.assertGreater(len(session["curve"]), CURVE_POINTS // 2 - 1)
        self.assertEqual((session["curve"][0], session["curve"][-1]), (70, 90))

    def test_words(self):
        self.assertEqual([duration(s) for s in (90, 3600, 5400)], ["2 min", "1 h", "1 h 30 min"])
        self.assertEqual(weekday("2026-12-30"), "mié")


if __name__ == "__main__":
    unittest.main()
