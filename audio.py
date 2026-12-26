"""Control de sonido de Windows: volumen general, por aplicación y salida predeterminada."""
from dataclasses import dataclass, field

import comtypes
import psutil
from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2
from pycaw.api.audioclient import ISimpleAudioVolume
from pycaw.api.endpointvolume import IAudioEndpointVolume
from pycaw.constants import DEVICE_STATE, EDataFlow, ERole
from pycaw.utils import AudioUtilities

ERRORS = (comtypes.COMError, OSError)
SYSTEM_KEY = "system-sounds"
SESSION_EXPIRED = 2
FRIENDLY_NAMES = {
    "msedge.exe": "Microsoft Edge",
    "msedgewebview2.exe": "Edge WebView",
    "chrome.exe": "Google Chrome",
    "nvcontainer.exe": "NVIDIA",
    "qtwebengineprocess.exe": "Navegador de Game Hub",
}


@dataclass
class AppAudio:
    key: str
    name: str
    exe: str
    volume: float
    muted: bool
    controls: list = field(default_factory=list)

    def set_volume(self, value):
        for control in self.controls:
            try:
                control.SetMasterVolume(value, None)
            except ERRORS:
                pass  # la aplicación cerró su sesión de audio

    def set_muted(self, muted):
        for control in self.controls:
            try:
                control.SetMute(int(muted), None)
            except ERRORS:
                pass


class Audio:
    def __init__(self):
        self._enum = AudioUtilities.GetDeviceEnumerator()
        self._names = {}
        self._processes = {}

    # --- Salidas ---
    def _active_outputs(self):
        items = self._enum.EnumAudioEndpoints(
            EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value
        )
        return [items.Item(i) for i in range(items.GetCount())]

    def outputs(self):
        """[(id, nombre)] de las salidas conectadas."""
        result = []
        try:
            for device in self._active_outputs():
                device_id = device.GetId()
                if device_id not in self._names:
                    name = AudioUtilities.CreateDevice(device).FriendlyName
                    self._names[device_id] = name or "Salida de audio"
                result.append((device_id, self._names[device_id]))
        except ERRORS:
            pass
        return result

    def default_id(self, role=ERole.eMultimedia):
        try:
            return self._enum.GetDefaultAudioEndpoint(
                EDataFlow.eRender.value, role.value
            ).GetId()
        except ERRORS:
            return None

    def set_default(self, device_id, include_calls=True):
        """Cambia la salida predeterminada y confirma que Windows la aplicó."""
        roles = [ERole.eConsole, ERole.eMultimedia]
        if include_calls:
            roles.append(ERole.eCommunications)
        try:
            AudioUtilities.SetDefaultDevice(device_id, roles)
        except ERRORS:
            return False
        return all(self.default_id(role) == device_id for role in roles)

    # --- Volumen general ---
    def _endpoint(self):
        device = self._enum.GetDefaultAudioEndpoint(
            EDataFlow.eRender.value, ERole.eMultimedia.value
        )
        return device.Activate(
            IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None
        ).QueryInterface(IAudioEndpointVolume)

    def master(self):
        """(volumen 0-1, silenciado) o None si no hay salida."""
        try:
            endpoint = self._endpoint()
            return endpoint.GetMasterVolumeLevelScalar(), bool(endpoint.GetMute())
        except ERRORS:
            return None

    def set_master(self, value):
        try:
            self._endpoint().SetMasterVolumeLevelScalar(value, None)
        except ERRORS:
            pass

    def set_master_muted(self, muted):
        try:
            self._endpoint().SetMute(int(muted), None)
        except ERRORS:
            pass

    # --- Aplicaciones ---
    def _process(self, pid):
        """(clave, nombre, ruta) del proceso, o None si ya no existe."""
        try:
            process = psutil.Process(pid)
            cache_key = (pid, process.create_time())
            if cache_key not in self._processes:
                exe_name = process.name()
                try:
                    path = process.exe()
                except (psutil.Error, OSError):
                    path = ""
                name = exe_name[:-4] if exe_name.lower().endswith(".exe") else exe_name
                name = FRIENDLY_NAMES.get(exe_name.lower(), name.split(".")[0])
                self._processes[cache_key] = (
                    exe_name.lower(), name[:1].upper() + name[1:], path)
            return self._processes[cache_key]
        except psutil.Error:
            return None

    def apps(self):
        """Aplicaciones con audio en cualquier salida, agrupadas por ejecutable."""
        found = {}
        try:
            devices = self._active_outputs()
        except ERRORS:
            return []
        for device in devices:
            try:
                sessions = device.Activate(
                    IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None
                ).QueryInterface(IAudioSessionManager2).GetSessionEnumerator()
                count = sessions.GetCount()
            except ERRORS:
                continue
            for i in range(count):
                try:
                    control = sessions.GetSession(i).QueryInterface(IAudioSessionControl2)
                    if control.GetState() == SESSION_EXPIRED:
                        continue
                    pid = control.GetProcessId()
                    info = (SYSTEM_KEY, "Sonidos del sistema", "") if pid == 0 else self._process(pid)
                    if info is None:
                        continue
                    volume = control.QueryInterface(ISimpleAudioVolume)
                    key, name, path = info
                    if key not in found:
                        found[key] = AppAudio(
                            key, name, path, volume.GetMasterVolume(), bool(volume.GetMute()))
                    found[key].controls.append(volume)
                except ERRORS:
                    continue
        return sorted(found.values(), key=lambda a: (a.key == SYSTEM_KEY, a.name.lower()))
