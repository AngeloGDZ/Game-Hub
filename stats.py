"""Consumo de CPU, RAM y GPU NVIDIA."""
from dataclasses import dataclass

import psutil
import pynvml

GB = 1024 ** 3


@dataclass
class Reading:
    percent: float | None
    detail: str


class Stats:
    def __init__(self):
        psutil.cpu_percent(None)  # la primera lectura siempre es 0
        self._gpu = None
        self.gpu_name = "GPU"
        try:
            pynvml.nvmlInit()
            self._gpu = pynvml.nvmlDeviceGetHandleByIndex(0)
            self.gpu_name = pynvml.nvmlDeviceGetName(self._gpu).replace("NVIDIA GeForce ", "")
        except pynvml.NVMLError:
            self._gpu = None

    def sample(self):
        return {"cpu": self._cpu(), "ram": self._ram(), "gpu": self._gpu_reading()}

    def _cpu(self):
        frequency = psutil.cpu_freq()
        detail = f"{psutil.cpu_count()} hilos"
        if frequency and frequency.current:
            detail += f" · {frequency.current / 1000:.1f} GHz"
        return Reading(psutil.cpu_percent(None), detail)

    def _ram(self):
        memory = psutil.virtual_memory()
        used = memory.total - memory.available
        return Reading(memory.percent, f"{used / GB:.1f} de {memory.total / GB:.0f} GB")

    def _query(self, function, *args):
        """Cada sensor puede faltar según la tarjeta y el driver."""
        try:
            return function(self._gpu, *args)
        except pynvml.NVMLError:
            return None

    def temperature(self):
        """De la GPU, en °C, o None. No altera las mediciones de `sample`."""
        if self._gpu is None:
            return None
        return self._query(pynvml.nvmlDeviceGetTemperature, pynvml.NVML_TEMPERATURE_GPU)

    def _gpu_reading(self):
        if self._gpu is None:
            return Reading(None, "No se detectó una GPU NVIDIA")
        usage = self._query(pynvml.nvmlDeviceGetUtilizationRates)
        memory = self._query(pynvml.nvmlDeviceGetMemoryInfo)
        temperature = self.temperature()
        power = self._query(pynvml.nvmlDeviceGetPowerUsage)
        parts = []
        if temperature is not None:
            parts.append(f"{temperature} °C")
        if memory is not None:
            parts.append(f"{memory.used / GB:.1f} de {memory.total / GB:.0f} GB VRAM")
        if power is not None:
            parts.append(f"{power / 1000:.0f} W")
        return Reading(usage.gpu if usage else None, " · ".join(parts) or "Sin datos")
