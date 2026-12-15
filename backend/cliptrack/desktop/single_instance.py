"""Windows single-instance guard with focus handoff to the running instance."""

from __future__ import annotations

import contextlib
import ctypes
import logging
import socket
import sys
import threading
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

MUTEX_NAME = "Local\\ClipTrack_SingleInstance_Mutex_v1"
ERROR_ALREADY_EXISTS = 183


class SingleInstanceGuard:
    """Ensure only one ClipTrack desktop process runs; second launch focuses the existing window."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.port_file = data_dir / "instance.port"
        self._mutex_handle: int | None = None
        self._server_sock: socket.socket | None = None
        self._stop_event = threading.Event()

    def acquire_or_focus_existing(self) -> bool:
        """Return True if this is the primary instance; False if existing instance was focused."""
        if sys.platform == "win32":
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
            last_err = kernel32.GetLastError()
            if handle:
                self._mutex_handle = handle
            if last_err == ERROR_ALREADY_EXISTS:
                self._signal_existing_focus()
                return False
        return True

    def _signal_existing_focus(self) -> None:
        try:
            if self.port_file.is_file():
                port = int(self.port_file.read_text(encoding="utf-8").strip())
                with socket.create_connection(("127.0.0.1", port), timeout=1.5) as conn:
                    conn.sendall(b"FOCUS\n")
        except Exception as exc:
            logger.debug("Could not signal existing ClipTrack window: %s", exc)

    def start_focus_listener(self, on_focus: Callable[[], None]) -> None:
        """Listen on a local loopback port so subsequent launches bring our window to front."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(4)
        sock.settimeout(1.0)
        self._server_sock = sock
        port = int(sock.getsockname()[1])
        self.port_file.write_text(str(port), encoding="utf-8")

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    conn, _ = sock.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                with conn:
                    data = conn.recv(64)
                    if b"FOCUS" in data:
                        try:
                            on_focus()
                        except Exception as exc:
                            logger.debug("Focus callback error: %s", exc)

        t = threading.Thread(target=_loop, name="cliptrack-focus-listener", daemon=True)
        t.start()

    def release(self) -> None:
        self._stop_event.set()
        if self._server_sock is not None:
            with contextlib.suppress(OSError):
                self._server_sock.close()
        if self.port_file.exists():
            with contextlib.suppress(OSError):
                self.port_file.unlink()
        if sys.platform == "win32" and self._mutex_handle:
            with contextlib.suppress(Exception):
                ctypes.windll.kernel32.CloseHandle(self._mutex_handle)
