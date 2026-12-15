"""System tray icon and menu using pystray."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

import pystray
from PIL import Image

logger = logging.getLogger(__name__)


class TrayController:
    """Manages the persistent ClipTrack tray icon with Open, Refresh now, Pause tracking, Quit."""

    def __init__(
        self,
        icon_path: Path,
        *,
        on_open: Callable[[], None],
        on_refresh_now: Callable[[], None],
        on_toggle_pause: Callable[[], bool],
        is_paused: Callable[[], bool],
        on_quit: Callable[[], None],
    ) -> None:
        self.icon_path = icon_path
        self.on_open = on_open
        self.on_refresh_now = on_refresh_now
        self.on_toggle_pause = on_toggle_pause
        self.is_paused = is_paused
        self.on_quit = on_quit
        self._icon: pystray.Icon | None = None

    def _load_image(self) -> Image.Image:
        if self.icon_path.is_file():
            return Image.open(self.icon_path)
        return Image.new("RGBA", (64, 64), (34, 211, 238, 255))

    def start(self) -> None:
        menu = pystray.Menu(
            pystray.MenuItem("Open ClipTrack", lambda _icon, _item: self.on_open(), default=True),
            pystray.MenuItem("Refresh now", lambda _icon, _item: self.on_refresh_now()),
            pystray.MenuItem(
                lambda _item: "Resume tracking" if self.is_paused() else "Pause tracking",
                lambda _icon, _item: self._handle_pause(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda _icon, _item: self._handle_quit()),
        )
        self._icon = pystray.Icon("ClipTrack", self._load_image(), "ClipTrack", menu)
        threading.Thread(target=self._icon.run, name="cliptrack-tray", daemon=True).start()

    def _handle_pause(self) -> None:
        self.on_toggle_pause()
        if self._icon is not None:
            self._icon.update_menu()

    def _handle_quit(self) -> None:
        self.stop()
        self.on_quit()

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception as exc:
                logger.debug("Tray stop error: %s", exc)
            self._icon = None
