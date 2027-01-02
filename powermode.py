"""Modo de energía de Windows: el mismo de Configuración > Sistema > Energía."""
import ctypes
import uuid

MODES = {"maximo": "ded574b5-45a0-4f42-8737-46345c09c238",
         "normal": "00000000-0000-0000-0000-000000000000",
         "ahorro": "961cc777-2547-4f9d-8174-7d86181b8a7a"}


class _Guid(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 16)]


def current():
    """Nombre del modo, o None si este Windows no los tiene. Los intermedios cuentan como normal."""
    guid = _Guid()
    try:
        if ctypes.windll.powrprof.PowerGetActualOverlayScheme(ctypes.byref(guid)):
            return None
    except (AttributeError, OSError):
        return None
    found = str(uuid.UUID(bytes_le=bytes(guid.bytes)))
    return next((name for name, value in MODES.items() if value == found), "normal")


def choose(name):
    """Devuelve si Windows lo aplicó: con algunos planes de energía no deja cambiarlo."""
    guid = _Guid.from_buffer_copy(uuid.UUID(MODES[name]).bytes_le)
    try:
        function = ctypes.windll.powrprof.PowerSetActiveOverlayScheme
        function.argtypes = [_Guid]
        return function(guid) == 0 and current() == name
    except (AttributeError, OSError):
        return False
