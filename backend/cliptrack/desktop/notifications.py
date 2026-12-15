"""Windows desktop toast notifications via winotify."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


class Notifier:
    """Sends non-blocking Windows toast notifications."""

    def __init__(self, icon_path: Path | None = None) -> None:
        self.icon_path = icon_path

    def send(self, title: str, message: str) -> None:
        if sys.platform != "win32":
            return
        try:
            from winotify import Notification

            icon = str(self.icon_path) if self.icon_path and self.icon_path.is_file() else ""
            toast = Notification(
                app_id="ClipTrack",
                title=title[:120],
                msg=message[:240],
                icon=icon,
            )
            toast.show()
        except Exception as exc:
            logger.debug("Toast notification skipped: %s", exc)
