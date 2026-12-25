"""Preferencias guardadas en %APPDATA%\\GameHub\\config.json."""
import copy
import json
import os
from pathlib import Path

PATH = Path(os.environ["APPDATA"]) / "GameHub" / "config.json"
DEFAULTS = {
    # opacidades iniciales, en %; después cada widget guarda las suyas en "layout"
    "background": 85,
    "lyrics_background": 0,  # la letra suele quererse sin fondo
    "content": 100,
    "click_through": False,
    "include_calls": True,
    "favorites": [],  # juegos favoritos, por tienda e identificador: "steam_730"
    "excluded": [],  # juegos que no se quieren ver en el launcher
    "launcher_sort": "recent",
    "launcher_geometry": "",  # tamaño y posición de su ventana
    "achievements_view": "all",  # todos, en curso o completados
    "choices": {},  # con qué cuenta abrir un juego, si no es la habitual
}


def load():
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    result = {key: data.get(key, copy.deepcopy(value)) for key, value in DEFAULTS.items()}
    # nombre -> {"shown", "pinned", "pos", "background", "content"}
    result["layout"] = dict(data.get("layout") or {})
    result["layout"].pop("juegos", None)  # antes era un widget; ahora es el launcher
    result["layout"].setdefault("guia", {"shown": False})  # aparece al pedir una guía
    return result


def save(data):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
