"""Horas y temperatura de la GPU de cada partida, guardadas en este PC."""
import json
import os
import threading
import time
from datetime import date, datetime, timedelta

SAMPLE = 10  # segundos entre lecturas
SAVE = 60
MAX_GAP = 3 * SAMPLE  # un salto mayor es que el PC estuvo suspendido: no cuenta como juego
RESUME = 120  # volver al mismo juego antes de esto sigue la misma partida
SHORTEST = 60  # abrir y cerrar no es una partida
CURVE_POINTS = 120  # al llenarse, la curva junta sus puntos de a dos
CURVES = 60  # partidas que conservan su curva
LISTED = 5  # partidas por juego en el informe


class History:
    """`tick` se llama cada segundo desde un hilo; `report`, desde cualquiera."""

    def __init__(self, path, clock=time.time):
        self._path, self._clock = path, clock
        self._lock = threading.Lock()
        self._live = None  # partida en curso, que también está en la lista
        self._read_at = self._saved_at = 0
        self.version = 0  # cambia con cada anotación
        self._sessions = self._load()

    def _load(self):
        try:
            sessions = json.loads(self._path.read_text(encoding="utf-8"))["sessions"]
            return [s for s in sessions if s["title"] and s["days"] is not None and s["end"] >= s["start"]]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError):
            # Antes que perderlo al guardar encima, se aparta
            try:
                os.replace(self._path, self._path.with_suffix(".dañado.json"))
            except OSError:
                pass
            return []

    def _save(self):
        self._saved_at = self._clock()
        temporary = self._path.with_suffix(".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps({"sessions": self._sessions}, ensure_ascii=False),
                                 encoding="utf-8")
            os.replace(temporary, self._path)
        except OSError:
            pass  # se intenta de nuevo en un minuto

    # --- Anotar ---
    def tick(self, game, read_temperature):
        """`game`: el que está abierto, con `key` y `title`, o None."""
        live = self._live
        if live and (game is None or game.key != live["key"]):
            self._finish()
            live = None
        if game is None:
            return
        now = self._clock()
        if live is None:
            self._begin(game, now)
        elif 0 <= now - self._read_at < SAMPLE:
            return
        temperature = read_temperature()
        with self._lock:
            live, passed = self._live, now - self._read_at
            if 0 < passed <= MAX_GAP:
                live["seconds"] += passed
                day = datetime.fromtimestamp(now).date().isoformat()
                live["days"][day] = live["days"].get(day, 0) + passed
            self._read_at = now
            live["end"] = max(live["start"], now)
            if temperature is not None:
                live["sum"] += temperature
                live["reads"] += 1
                live["max"] = max(live["max"] or 0, temperature)
                self._add_to_curve(live, temperature)
            self.version += 1
        if not 0 <= now - self._saved_at < SAVE:
            self._save()

    def _begin(self, game, now):
        with self._lock:
            last = self._sessions[-1] if self._sessions else None
            if last and last["key"] == game.key and 0 <= now - last["end"] <= RESUME:
                self._live = last
            else:
                self._live = {"key": game.key, "title": game.title, "start": now, "end": now,
                              "seconds": 0, "days": {}, "sum": 0, "reads": 0, "max": None,
                              "step": 6, "curve": []}
                self._sessions.append(self._live)
            self._read_at = now

    @staticmethod
    def _add_to_curve(session, temperature):
        """Cada punto es [suma, lecturas] de `step` lecturas seguidas."""
        curve = session.setdefault("curve", [])
        if not curve or curve[-1][1] >= session["step"]:
            if len(curve) >= CURVE_POINTS:
                curve[:] = [[a[0] + b[0], a[1] + b[1]] for a, b in zip(curve[::2], curve[1::2])]
                session["step"] *= 2
            curve.append([0, 0])
        curve[-1][0] += temperature
        curve[-1][1] += 1

    def _finish(self):
        with self._lock:
            if self._live["seconds"] < SHORTEST:
                self._sessions.remove(self._live)
            for session in self._sessions[:-CURVES]:
                session.pop("curve", None)
            self._live = None
            self.version += 1
        self._save()

    def close(self):
        if self._live:
            self._finish()

    # --- Consultar ---
    def live_seconds(self, key):
        """Lo que va de la partida de ese juego, o None."""
        with self._lock:
            return round(self._live["seconds"]) if self._live and self._live["key"] == key else None

    def report(self, days=7):
        """Lo jugado en los últimos `days` días, contando hoy; 0 es todo lo anotado."""
        with self._lock:
            today = datetime.fromtimestamp(self._clock()).date()
            since = (today - timedelta(days - 1)).isoformat() if days else ""
            per_day, games = {}, {}
            for session in self._sessions:
                live = session is self._live
                if session["seconds"] < SHORTEST and not live:
                    continue
                inside = {d: s for d, s in session["days"].items() if d >= since}
                if not inside and not live:
                    continue
                for day, seconds in inside.items():
                    per_day[day] = per_day.get(day, 0) + seconds
                game = games.setdefault(session["key"], {
                    "key": session["key"], "seconds": 0, "count": 0, "sum": 0, "reads": 0,
                    "max": None, "sessions": []})
                game["title"] = session["title"]
                game["seconds"] += sum(inside.values())
                game["count"] += 1
                game["sum"] += session["sum"]
                game["reads"] += session["reads"]
                game["max"] = max(filter(None, (game["max"], session["max"])), default=None)
                game["sessions"].append(self._summary(session, live))
            for game in games.values():
                game["average"] = _average(game.pop("sum"), game.pop("reads"))
                game["seconds"] = round(game["seconds"])
                game["sessions"] = game["sessions"][:-LISTED - 1:-1]  # la más reciente primero
                for older in game["sessions"][1:]:
                    older["curve"] = []
            return {
                "days": [{"date": (today - timedelta(n)).isoformat(),
                          "seconds": round(per_day.get((today - timedelta(n)).isoformat(), 0))}
                         for n in reversed(range(days))],
                "seconds": round(sum(per_day.values())),
                "since": min((s["start"] for s in self._sessions), default=None),
                "playing": self._live["key"] if self._live else None,
                "games": sorted(games.values(), key=lambda g: -g["seconds"])}

    @staticmethod
    def _summary(session, live):
        return {"start": round(session["start"]), "seconds": round(session["seconds"]), "live": live,
                "average": _average(session["sum"], session["reads"]), "max": session["max"],
                "curve": [round(total / reads) for total, reads in session.get("curve", [])]}


def _average(total, reads):
    return round(total / reads) if reads else None


def duration(seconds):
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min" if minutes % 60 else f"{minutes // 60} h"


def weekday(day):
    return "lun mar mié jue vie sáb dom".split()[date.fromisoformat(day).weekday()]
