"""Ventanas abiertas: listarlas y dejarlas siempre encima. También el atajo global."""
import ctypes
import os
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x0008
WS_EX_TOOLWINDOW = 0x0080
WS_EX_TRANSPARENT = 0x0020
DWMWA_CLOAKED = 14
DWMWA_CORNER_PREFERENCE, DWMWA_BORDER_COLOR = 33, 34
DWMWA_DARK_MODE = 20
CORNER_SQUARE = 1
BORDER_DEFAULT, BORDER_NONE = 0xFFFFFFFF, 0xFFFFFFFE
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
# sin mover, sin redimensionar, sin activar y sin tocar la ventana dueña
SWP_FLAGS = 0x0002 | 0x0001 | 0x0010 | 0x0200

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
MOD_WIN = 0x0008
HOTKEY_ID = 1  # Ctrl+Alt+G
WIN_G_ID = 2
CAPTURE_ID = 3  # Alt+|
VK_PIPE = 0xDC  # la tecla a la izquierda del 1 en los teclados en español

EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [EnumProc, wintypes.LPARAM]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsHungAppWindow.argtypes = [wintypes.HWND]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT]
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
dwmapi.DwmSetWindowAttribute.argtypes = dwmapi.DwmGetWindowAttribute.argtypes


def is_topmost(hwnd):
    return bool(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)


def list_windows():
    """[(hwnd, título, fijada)] de las ventanas normales de otras aplicaciones."""
    result = []
    own_pid = os.getpid()

    def visit(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        if not length or not user32.IsWindowVisible(hwnd):
            return True
        style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        if style & WS_EX_TOOLWINDOW:
            return True
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if cloaked.value or pid.value == own_pid:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        if title.value != "Program Manager":
            result.append((hwnd, title.value, bool(style & WS_EX_TOPMOST)))
        return True

    user32.EnumWindows(EnumProc(visit), 0)
    return sorted(result, key=lambda w: w[1].lower())


def set_topmost(hwnd, pinned):
    """False si Windows lo impide (p. ej. la ventana corre como administrador).

    SetWindowPos puede devolver éxito sin aplicar el cambio, así que se comprueba;
    si no se aplicó, quitar el estado y volver a ponerlo lo resuelve.
    """
    if user32.IsHungAppWindow(hwnd):
        return False  # la llamada esperaría a una ventana que no responde
    target = HWND_TOPMOST if pinned else HWND_NOTOPMOST
    opposite = HWND_NOTOPMOST if pinned else HWND_TOPMOST
    if not user32.SetWindowPos(hwnd, target, 0, 0, 0, 0, SWP_FLAGS):
        return False
    if is_topmost(hwnd) != pinned:
        user32.SetWindowPos(hwnd, opposite, 0, 0, 0, 0, SWP_FLAGS)
        user32.SetWindowPos(hwnd, target, 0, 0, 0, 0, SWP_FLAGS)
    return is_topmost(hwnd) == pinned


def window_exists(hwnd):
    return bool(user32.IsWindow(hwnd))


def set_click_through(hwnd, enabled):
    """Los clics pasan a lo que haya debajo. Requiere una ventana translúcida."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    wanted = style | WS_EX_TRANSPARENT if enabled else style & ~WS_EX_TRANSPARENT
    if wanted != style:
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, wanted)


def set_border(hwnd, visible):
    """Línea que Windows 11 dibuja alrededor de cada ventana. En Windows 10 no hace nada."""
    color = wintypes.DWORD(BORDER_DEFAULT if visible else BORDER_NONE)
    dwmapi.DwmSetWindowAttribute(
        hwnd, DWMWA_BORDER_COLOR, ctypes.byref(color), ctypes.sizeof(color))


def remove_frame(hwnd):
    """Sin borde ni sombra de Windows 11: los pone a las ventanas que redondea."""
    corner = wintypes.DWORD(CORNER_SQUARE)
    dwmapi.DwmSetWindowAttribute(
        hwnd, DWMWA_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner))


def dark_title(hwnd):
    """Barra de título oscura, como el resto de la ventana."""
    on = wintypes.BOOL(True)
    dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_DARK_MODE, ctypes.byref(on), ctypes.sizeof(on))


def allow_focus():
    """Deja que el Game Hub que ya está en marcha pase al frente."""
    user32.AllowSetForegroundWindow(wintypes.DWORD(0xFFFFFFFF))


def foreground_window():
    return user32.GetForegroundWindow()


def focus_window(hwnd):
    if user32.IsWindow(hwnd):
        user32.SetForegroundWindow(hwnd)


def register_hotkey(number=HOTKEY_ID, key=ord("G"), modifiers=MOD_CONTROL | MOD_ALT):
    """Ctrl+Alt+G si no se indica otro. False si otra aplicación ya lo usa."""
    return bool(user32.RegisterHotKey(
        None, number, modifiers | MOD_NOREPEAT, key))


def unregister_hotkey(number=HOTKEY_ID):
    user32.UnregisterHotKey(None, number)


# --- Programas en marcha ---
class ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


def program_running(name):
    """Mira solo la lista de nombres de Windows, sin abrir ningún proceso."""
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    entry = ProcessEntry(dwSize=ctypes.sizeof(ProcessEntry))
    try:
        found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            if entry.szExeFile.lower() == name.lower():
                return True
            found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return False
    finally:
        kernel32.CloseHandle(snapshot)


# --- Win+G ---
WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP, WM_QUIT = 0x0100, 0x0101, 0x0104, 0x0105, 0x0012
KEYEVENTF_KEYUP = 0x0002
VK_G = 0x47
VK_LWIN, VK_RWIN = 0x5B, 0x5C
OTHER_MODIFIERS = (0x10, 0x11, 0x12)  # Mayús, Ctrl, Alt
VK_RELAY = 0xE8  # código sin asignar a ninguna tecla real


class KeyInfo(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


HookProc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HookProc, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.CallNextHookEx.argtypes = [
    wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]


def _down(key):
    return bool(user32.GetAsyncKeyState(key) & 0x8000)


class WinG:
    """Captura Win+G, que Windows reserva para Game Bar y no deja registrar.

    Un gancho de teclado descarta la G y la cambia por Win+VK_RELAY, un atajo que sí
    se puede registrar. Así Windows entrega un WM_HOTKEY normal, que da permiso para
    pasar al frente, y no abre el menú Inicio al soltar la tecla Windows.
    No guarda ni registra ninguna pulsación. Va en su propio hilo para que una
    interfaz ocupada no retrase el teclado.
    """

    def __init__(self):
        self._held = False
        self._hook = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._proc = HookProc(self._on_key)  # referencia viva mientras exista el gancho
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        """Llamar desde el hilo de la interfaz. False si no se pudo capturar."""
        if not user32.RegisterHotKey(None, WIN_G_ID, MOD_WIN | MOD_NOREPEAT, VK_RELAY):
            return False
        self._thread.start()
        self._ready.wait(2)
        if not self._hook:
            user32.UnregisterHotKey(None, WIN_G_ID)
        return bool(self._hook)

    def stop(self):
        if self._hook:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(2)
            user32.UnregisterHotKey(None, WIN_G_ID)

    def _run(self):
        self._thread_id = kernel32.GetCurrentThreadId()
        self._hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
        self._ready.set()
        if not self._hook:
            return
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            pass
        user32.UnhookWindowsHookEx(self._hook)
        self._hook = None

    def _on_key(self, code, event, data):
        if code == 0 and KeyInfo.from_address(data).vkCode == VK_G:
            if event in (WM_KEYDOWN, WM_SYSKEYDOWN):
                if self._held:
                    return 1  # repetición al mantenerla pulsada
                if ((_down(VK_LWIN) or _down(VK_RWIN))
                        and not any(_down(key) for key in OTHER_MODIFIERS)):
                    self._held = True
                    user32.keybd_event(VK_RELAY, 0, 0, 0)
                    user32.keybd_event(VK_RELAY, 0, KEYEVENTF_KEYUP, 0)
                    return 1
            elif event in (WM_KEYUP, WM_SYSKEYUP) and self._held:
                self._held = False
                return 1
        return user32.CallNextHookEx(None, code, event, data)
