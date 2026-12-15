"""Native Windows desktop entrypoint: instant pywebview window + background FastAPI + tray."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import ctypes.wintypes
import html
import logging
import socket
import sys
import threading
import time
from typing import TYPE_CHECKING

import webview

from cliptrack.config import AppConfig
from cliptrack.desktop.notifications import Notifier
from cliptrack.desktop.single_instance import SingleInstanceGuard
from cliptrack.desktop.webview2_bootstrap import ensure_webview2_runtime

if TYPE_CHECKING:
    from cliptrack.api.deps import AppRuntime

logger = logging.getLogger(__name__)

_LOADING_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>ClipTrack</title></head>
<body style="margin:0;height:100vh;background:#070B14;color:#e2e8f0;font-family:Segoe UI,system-ui,sans-serif;display:flex;align-items:center;justify-content:center;overflow:hidden;">
  <div style="text-align:center;">
    <div style="width:42px;height:42px;margin:0 auto 14px;border-radius:14px;background:rgba(34,211,238,0.16);border:1px solid rgba(34,211,238,0.45);display:flex;align-items:center;justify-content:center;">
      <div style="width:14px;height:14px;background:#22d3ee;border-radius:3px;transform:rotate(45deg);"></div>
    </div>
    <div style="font-size:15px;font-weight:600;letter-spacing:-0.01em;">ClipTrack</div>
    <div style="font-size:12px;color:#94a3b8;margin-top:4px;">Starting local engine...</div>
  </div>
</body>
</html>"""


def _configure_logging(config: AppConfig) -> None:
    log_file = config.logs_dir / "cliptrack.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8")],
    )


def _find_free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _get_work_area_size() -> tuple[int, int]:
    """Return comfortable default window size inside Windows work area (keeps taskbar visible)."""
    if sys.platform != "win32":
        return 1280, 820
    try:
        rect = ctypes.wintypes.RECT()
        spi_getworkarea = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(spi_getworkarea, 0, ctypes.byref(rect), 0):
            work_w = max(640, int(rect.right - rect.left))
            work_h = max(540, int(rect.bottom - rect.top))
            return min(1280, max(760, work_w - 80)), min(820, max(560, work_h - 60))
    except Exception:
        pass
    return 1280, 820


def _build_error_html(detail: str, log_path: str) -> str:
    safe_detail = html.escape(detail)
    safe_log = html.escape(log_path)
    return f"""<!doctype html>
<html>
<head><meta charset="utf-8"><title>ClipTrack - Startup Error</title></head>
<body style="margin:0;height:100vh;background:#070B14;color:#e2e8f0;font-family:Segoe UI,system-ui,sans-serif;display:flex;align-items:center;justify-content:center;padding:24px;box-sizing:border-box;">
  <div style="max-width:480px;background:rgba(255,255,255,0.04);border:1px solid rgba(244,63,94,0.35);border-radius:16px;padding:20px;">
    <div style="font-size:15px;font-weight:600;color:#fda4af;">ClipTrack Local Engine Failed to Start</div>
    <div style="font-size:12px;color:#cbd5e1;margin-top:8px;word-break:break-word;">{safe_detail}</div>
    <div style="font-size:11px;color:#94a3b8;margin-top:10px;">Log file: {safe_log}</div>
  </div>
</body>
</html>"""


def _apply_win32_window_styling(window: webview.Window) -> None:
    """Apply dark immersive titlebar and rounded DWM corners on Windows 10/11."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        hwnd = None
        if hasattr(window, "native") and window.native is not None:
            hwnd = int(window.native.Handle.ToInt64())
        if not hwnd:
            hwnd = user32.FindWindowW(None, window.title)
        if not hwnd:
            return

        # Dark titlebar (Win11 / Win10 20H1+: 20, older Win10: 19)
        dark_mode = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode))
        dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode))

        # Subtle dark caption color (#070B14 -> BGR 0x00140B07) on Win11
        caption_color = ctypes.c_int(0x00140B07)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))

        corner_pref = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref))
    except Exception as exc:
        logger.debug("Win32 styling skipped: %s", exc)


class WindowBridge:
    """Minimal JS bridge strictly for window controls, native dialogs, and launch auth token."""

    def __init__(self, config: AppConfig, api_base: str) -> None:
        self._config = config
        self._api_base = api_base
        self._window: webview.Window | None = None
        self._is_maximized = False

    def attach(self, window: webview.Window) -> None:
        self._window = window

    def get_launch_config(self) -> dict[str, str]:
        return {
            "token": self._config.launch_token,
            "apiBase": self._api_base,
        }

    def minimize_window(self) -> None:
        if self._window is not None:
            self._window.minimize()

    def toggle_maximize(self) -> bool:
        if self._window is None:
            return False
        if self._is_maximized:
            self._window.restore()
            self._is_maximized = False
        else:
            self._window.maximize()
            self._is_maximized = True
        return self._is_maximized

    def hide_to_tray(self) -> None:
        if self._window is not None:
            self._window.hide()

    def save_file_dialog(self, default_name: str = "cliptrack-backup.db", file_types: list[str] | None = None) -> str | None:
        if self._window is None:
            return None
        types = tuple(file_types or ["SQLite Database (*.db)", "All files (*.*)"])
        res = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            save_filename=default_name,
            file_types=types,
        )
        if isinstance(res, (list, tuple)) and res:
            return str(res[0])
        if isinstance(res, str) and res:
            return res
        return None

    def open_file_dialog(self, file_types: list[str] | None = None) -> str | None:
        if self._window is None:
            return None
        types = tuple(file_types or ["SQLite Database (*.db)", "All files (*.*)"])
        res = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=types,
        )
        if isinstance(res, (list, tuple)) and res:
            return str(res[0])
        if isinstance(res, str) and res:
            return res
        return None

    def pick_folder_dialog(self) -> str | None:
        if self._window is None:
            return None
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if isinstance(res, (list, tuple)) and res:
            return str(res[0])
        if isinstance(res, str) and res:
            return res
        return None


def launch_desktop() -> int:
    """Start ClipTrack standalone desktop window immediately, booting FastAPI in background."""
    config = AppConfig()
    _configure_logging(config)

    guard = SingleInstanceGuard(config.data_dir)
    if not guard.acquire_or_focus_existing():
        return 0

    if not ensure_webview2_runtime():
        logger.error("WebView2 runtime unavailable.")
        guard.release()
        return 1

    notifier = Notifier(config.icon_path)
    port = _find_free_port(config.host)
    config.port = port
    api_base = f"http://{config.host}:{port}"

    bridge = WindowBridge(config, api_base)
    start_url = config.vite_dev_url if config.dev_mode else f"{api_base}/"
    win_w, win_h = _get_work_area_size()

    window = webview.create_window(
        title="ClipTrack",
        html=_LOADING_HTML,
        js_api=bridge,
        width=win_w,
        height=win_h,
        min_size=(520, 500),
        frameless=False,
        easy_drag=False,
        resizable=True,
        background_color="#070B14",
    )
    bridge.attach(window)

    exiting = threading.Event()
    runtime_holder: dict[str, AppRuntime] = {}
    server_holder: dict[str, object] = {}
    tray_holder: dict[str, object] = {}

    def _focus_window() -> None:
        try:
            window.show()
            window.restore()
            if sys.platform == "win32" and hasattr(window, "native") and window.native is not None:
                hwnd = int(window.native.Handle.ToInt64())
                ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception as exc:
            logger.debug("Focus window error: %s", exc)

    def _on_closing() -> bool:
        if exiting.is_set():
            return True
        window.hide()
        return False

    window.events.closing += _on_closing
    window.events.loaded += lambda: _apply_win32_window_styling(window)

    def _boot_backend(win: webview.Window) -> None:
        _apply_win32_window_styling(win)
        try:
            import uvicorn

            from cliptrack.api.app import create_app

            fastapi_app = create_app(config=config, on_notify=notifier.send, start_scheduler=True)
            rt: AppRuntime = fastapi_app.state.runtime
            rt.base_url = api_base
            runtime_holder["runtime"] = rt

            if config.dev_mode:
                from fastapi.middleware.cors import CORSMiddleware

                fastapi_app.add_middleware(
                    CORSMiddleware,
                    allow_origins=[config.vite_dev_url],
                    allow_credentials=True,
                    allow_methods=["*"],
                    allow_headers=["*"],
                )

            uvi_config = uvicorn.Config(
                fastapi_app,
                host=config.host,
                port=port,
                log_level="warning",
                access_log=False,
            )
            server = uvicorn.Server(uvi_config)
            server_holder["server"] = server
            threading.Thread(target=server.run, name="cliptrack-api", daemon=True).start()

            port_ready = False
            deadline = time.monotonic() + 30.0
            while time.monotonic() < deadline and not exiting.is_set():
                try:
                    with socket.create_connection((config.host, port), timeout=0.2):
                        port_ready = True
                        break
                except OSError:
                    time.sleep(0.05)

            if not exiting.is_set():
                if port_ready:
                    win.load_url(start_url)
                else:
                    win.load_html(
                        _build_error_html(
                            f"Local API server on {config.host}:{port} did not respond within 30s.",
                            str(config.logs_dir / "cliptrack.log"),
                        )
                    )

            from cliptrack.desktop.icon_gen import generate_icon_assets
            from cliptrack.desktop.tray import TrayController

            if not config.icon_path.is_file():
                generate_icon_assets(config.assets_dir)
            tray = TrayController(
                config.icon_path,
                on_open=_focus_window,
                on_refresh_now=_refresh_now,
                on_toggle_pause=_toggle_pause,
                is_paused=lambda: bool(runtime_holder.get("runtime") and runtime_holder["runtime"].scheduler.paused),
                on_quit=_quit_app,
            )
            tray.start()
            tray_holder["tray"] = tray
        except Exception as exc:
            logger.exception("Fatal error booting ClipTrack local backend")
            if not exiting.is_set():
                with contextlib.suppress(Exception):
                    win.load_html(_build_error_html(str(exc), str(config.logs_dir / "cliptrack.log")))

    def _refresh_now() -> None:
        rt = runtime_holder.get("runtime")
        if rt and rt.scheduler.scheduler.running:
            asyncio.run_coroutine_threadsafe(
                rt.scheduler.run_due_refresh(reason="tray_refresh", force_all=True),
                rt.scheduler.scheduler._eventloop,  # type: ignore[attr-defined]
            )

    def _toggle_pause() -> bool:
        from cliptrack.services.tracking import save_settings

        rt = runtime_holder.get("runtime")
        if not rt:
            return False
        new_state = not rt.scheduler.paused
        rt.scheduler.set_paused(new_state)
        with rt.db.session() as sess:
            save_settings(sess, {"tracking_paused": new_state})
        return new_state

    def _quit_app() -> None:
        exiting.set()
        with contextlib.suppress(Exception):
            window.destroy()

    guard.start_focus_listener(_focus_window)

    try:
        webview.start(func=_boot_backend, args=(window,), gui="edgechromium", debug=config.dev_mode)
    except Exception:
        logger.exception("pywebview loop exited with error")
    finally:
        exiting.set()
        tray_obj = tray_holder.get("tray")
        if tray_obj is not None:
            tray_obj.stop()  # type: ignore[attr-defined]
        guard.release()
        srv = server_holder.get("server")
        if srv is not None:
            srv.should_exit = True

    return 0
