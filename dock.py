"""Usa la ventana real de YouTube Music (la app instalada desde Edge) como widget."""
import ctypes
import os
import webbrowser
from ctypes import wintypes

import comtypes
import comtypes.client
from pycaw.api.mmdeviceapi import IPropertyStore
from pycaw.api.mmdeviceapi.depend import PROPERTYKEY

import winpin
from winpin import GWL_EXSTYLE, WS_EX_TRANSPARENT, user32

APP_ID_PREFIX = "music.youtube.com"
APP_NAME = "YouTube Music"
WINDOW_CLASS = "Chrome_WidgetWin_1"

WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
SW_SHOWNOACTIVATE, SW_SHOWMINNOACTIVE = 4, 7
GW_HWNDPREV = 3
SWP_NOZORDER, SWP_NOACTIVATE, SWP_ASYNC = 0x0004, 0x0010, 0x4000
MINIMIZED_COMMANDS = (2, 6, 7)


class Placement(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                ("ptMinPosition", wintypes.POINT), ("ptMaxPosition", wintypes.POINT),
                ("rcNormalPosition", wintypes.RECT)]


shell32 = ctypes.WinDLL("shell32")
shell32.SHGetPropertyStoreForWindow.argtypes = [
    wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetLayeredWindowAttributes.argtypes = [
    wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD]
user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(Placement)]
user32.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(Placement)]

_APP_ID_KEY = PROPERTYKEY()
_APP_ID_KEY.fmtid = comtypes.GUID("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}")
_APP_ID_KEY.pid = 5


def _app_id(hwnd):
    """Identificador de aplicación que Windows asocia a la ventana."""
    store = ctypes.POINTER(IPropertyStore)()
    if shell32.SHGetPropertyStoreForWindow(
            hwnd, ctypes.byref(IPropertyStore._iid_), ctypes.byref(store)) or not store:
        return ""
    try:
        return store.GetValue(ctypes.byref(_APP_ID_KEY)).GetValue() or ""
    except (comtypes.COMError, OSError, NotImplementedError):
        return ""


def find_window():
    name = ctypes.create_unicode_buffer(64)
    for hwnd, _, _ in winpin.list_windows():
        user32.GetClassNameW(hwnd, name, 64)
        if name.value == WINDOW_CLASS and str(_app_id(hwnd)).startswith(APP_ID_PREFIX):
            return hwnd
    return None


def launch():
    """Abre la app instalada; si no existe, la web en el navegador."""
    try:
        shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
        for item in shell.NameSpace("shell:AppsFolder").Items():
            if item.Name == APP_NAME:
                os.startfile(f"shell:AppsFolder\\{item.Path}")
                return
    except (comtypes.COMError, OSError):
        pass
    webbrowser.open("https://music.youtube.com")


def rect_of(hwnd):
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect


def clear_effects(hwnd):
    """Quita transparencia y clic a través; también si un cierre brusco los dejó puestos."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if style & WS_EX_LAYERED:
        user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
        user32.SetWindowLongPtrW(
            hwnd, GWL_EXSTYLE, style & ~(WS_EX_LAYERED | WS_EX_TRANSPARENT))
        winpin.set_topmost(hwnd, False)
        winpin.set_border(hwnd, True)


class DockedWindow:
    """Ventana de otra aplicación colocada en la capa. Medidas en píxeles físicos."""

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self._original = Placement(length=ctypes.sizeof(Placement))
        user32.GetWindowPlacement(hwnd, ctypes.byref(self._original))

    def exists(self):
        return winpin.window_exists(self.hwnd)

    def minimized(self):
        return bool(user32.IsIconic(self.hwnd))

    def restore(self):
        user32.ShowWindowAsync(self.hwnd, SW_SHOWNOACTIVATE)

    def _insets(self):
        """Bordes invisibles que Windows añade alrededor de la ventana."""
        outer, visible = rect_of(self.hwnd), wintypes.RECT()
        if self.minimized() or winpin.dwmapi.DwmGetWindowAttribute(
                self.hwnd, DWMWA_EXTENDED_FRAME_BOUNDS,
                ctypes.byref(visible), ctypes.sizeof(visible)):
            return 0, 0, 0, 0
        return (visible.left - outer.left, visible.top - outer.top,
                outer.right - visible.right, outer.bottom - visible.bottom)

    def bounds(self):
        """(x, y, ancho, alto) de la parte visible."""
        outer = rect_of(self.hwnd)
        left, top, right, bottom = self._insets()
        return (outer.left + left, outer.top + top,
                outer.right - right - outer.left - left, outer.bottom - bottom - outer.top - top)

    def place(self, x, y, width, height):
        left, top, right, bottom = self._insets()
        user32.SetWindowPos(
            self.hwnd, None, x - left, y - top,
            width + left + right, height + top + bottom,
            SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNC)
        if not winpin.is_topmost(self.hwnd):
            winpin.set_topmost(self.hwnd, True)

    def raise_above(self, other):
        """Si quedó detrás de `other`, la vuelve a poner delante sin activarla."""
        above = user32.GetWindow(other, GW_HWNDPREV)
        while above:
            if above == self.hwnd:
                return
            above = user32.GetWindow(above, GW_HWNDPREV)
        winpin.set_topmost(self.hwnd, True)

    def set_effects(self, opacity, click_through):
        style = user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
        wanted = style | WS_EX_LAYERED
        wanted = wanted | WS_EX_TRANSPARENT if click_through else wanted & ~WS_EX_TRANSPARENT
        if wanted != style:
            user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, wanted)
            winpin.set_border(self.hwnd, False)
        user32.SetLayeredWindowAttributes(self.hwnd, 0, round(255 * opacity), LWA_ALPHA)

    def release(self, minimize):
        """Devuelve la ventana a su sitio; minimizada, la música sigue sonando."""
        if not self.exists():
            return
        clear_effects(self.hwnd)
        placement = Placement.from_buffer_copy(self._original)
        if minimize or placement.showCmd in MINIMIZED_COMMANDS:
            placement.showCmd = SW_SHOWMINNOACTIVE
        elif placement.showCmd == 1:
            placement.showCmd = SW_SHOWNOACTIVATE
        user32.SetWindowPlacement(self.hwnd, ctypes.byref(placement))
