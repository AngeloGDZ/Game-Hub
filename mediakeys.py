"""Anuncia a Windows lo que suena en el navegador y recibe las teclas multimedia.

Así la canción sale también en los controles de Windows, donde GLauncher la lee.
"""
from datetime import timedelta

from PySide6.QtCore import QObject, Signal

try:
    from winrt.windows.media import (
        MediaPlaybackStatus as Status, MediaPlaybackType,
        SystemMediaTransportControlsButton as Button,
        SystemMediaTransportControlsTimelineProperties as Timeline)
    from winrt.windows.media.playback import MediaPlayer
except ImportError:  # faltan los componentes: el navegador funciona sin las teclas
    MediaPlayer = None

DRIFT = 1  # segundos de diferencia con lo anunciado que obligan a corregir la posición


class MediaKeys(QObject):
    pressed = Signal(str)  # "play", "pause", "next" o "previous"

    def __init__(self, parent):
        super().__init__(parent)
        self._player = self._controls = None
        self._shown = None  # último NowPlaying anunciado

    def _start(self):
        """El reproductor no suena: solo da acceso a los controles de Windows."""
        self._player = MediaPlayer()
        self._player.command_manager.is_enabled = False
        controls = self._controls = self._player.system_media_transport_controls
        controls.is_play_enabled = controls.is_pause_enabled = True
        controls.is_next_enabled = controls.is_previous_enabled = True
        names = {Button.PLAY: "play", Button.PAUSE: "pause",
                 Button.NEXT: "next", Button.PREVIOUS: "previous"}

        def received(_, event):  # llega en otro hilo; la señal lo pasa al de Qt
            name = names.get(event.button)
            if name:
                self.pressed.emit(name)
        controls.add_button_pressed(received)

    def show(self, now):
        """`now`: NowPlaying con una canción conocida."""
        if MediaPlayer is None:
            return
        try:
            if self._player is None:
                self._start()
            before, controls = self._shown, self._controls
            if before is None or before.track != now.track:
                controls.is_enabled = True
                display = controls.display_updater
                display.type = MediaPlaybackType.MUSIC
                display.music_properties.title = now.track.title
                display.music_properties.artist = now.track.artist
                display.update()
            elif before.playing == now.playing \
                    and abs(before.current_position() - now.current_position()) < DRIFT:
                return
            controls.playback_status = Status.PLAYING if now.playing else Status.PAUSED
            timeline = Timeline()
            timeline.start_time = timeline.min_seek_time = timedelta(0)
            timeline.end_time = timeline.max_seek_time = timedelta(seconds=now.track.duration)
            timeline.position = timedelta(seconds=now.position)
            controls.update_timeline_properties(timeline)
            self._shown = now
        except OSError:  # el servicio multimedia de Windows no está disponible
            self.stop()

    def stop(self):
        """Quita el reproductor de los controles de Windows."""
        player, self._player = self._player, None
        controls, self._controls = self._controls, None
        self._shown = None
        if player:
            try:
                controls.is_enabled = False
                player.close()
            except OSError:
                pass
