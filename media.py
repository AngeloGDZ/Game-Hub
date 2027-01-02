"""Canción que suena en YouTube Music, según los controles multimedia de Windows."""
import asyncio
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status)
from winrt.windows.storage.streams import Buffer, InputStreamOptions

APP_ID_PREFIX = "music.youtube.com"
INTERVAL = 0.25


@dataclass(frozen=True)
class Track:
    title: str
    artist: str
    duration: int  # segundos

    @property
    def known(self):
        return bool(self.title and self.duration)


@dataclass(frozen=True)
class NowPlaying:
    track: Track
    playing: bool
    position: float
    measured_at: float  # time.monotonic() de la medida

    def current_position(self):
        """Windows actualiza la posición solo a ratos: se calcula el resto."""
        if not self.playing:
            return self.position
        return self.position + time.monotonic() - self.measured_at


def _session(manager):
    return next((s for s in manager.get_sessions()
                 if s.source_app_user_model_id.startswith(APP_ID_PREFIX)), None)


def cover(title):
    """Imagen de la canción `title`, o None si ya suena otra o no trae. Espera: va fuera del hilo de Qt."""
    async def read():
        session = _session(await SessionManager.request_async())
        properties = session and await session.try_get_media_properties_async()
        if not properties or properties.title.strip() != title or properties.thumbnail is None:
            return None
        stream = await properties.thumbnail.open_read_async()
        buffer = Buffer(stream.size)
        await stream.read_async(buffer, buffer.capacity, InputStreamOptions.READ_AHEAD)
        return bytes(memoryview(buffer))[:buffer.length]
    try:
        return asyncio.run(asyncio.wait_for(read(), 5)) or None
    except (OSError, asyncio.TimeoutError):
        return None


class MediaWatcher:
    """Consulta en su propio hilo y solo mientras `active`; el resultado queda en `now`."""

    def __init__(self):
        self.now = None
        self._active = threading.Event()
        threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True).start()

    def set_active(self, active):
        if active:
            self._active.set()
        else:
            self._active.clear()
            self.now = None

    async def _run(self):
        manager = None
        while True:
            self._active.wait()
            try:
                manager = manager or await SessionManager.request_async()
                now = await self._read(manager)
            except OSError:  # la sesión desapareció a mitad de la lectura
                manager, now = None, None
            self.now = now if self._active.is_set() else None
            await asyncio.sleep(INTERVAL)

    async def _read(self, manager):
        session = _session(manager)
        if session is None:
            return None
        properties = await session.try_get_media_properties_async()
        playback = session.get_playback_info()
        timeline = session.get_timeline_properties()
        playing = playback.playback_status == Status.PLAYING
        position = timeline.position.total_seconds()
        if playing:
            age = (datetime.now(timezone.utc) - timeline.last_updated_time).total_seconds()
            position += max(0.0, age) * (playback.playback_rate or 1.0)
        track = Track(properties.title.strip(), properties.artist.strip(),
                      round(timeline.end_time.total_seconds()))
        return NowPlaying(track, playing, position, time.monotonic())
