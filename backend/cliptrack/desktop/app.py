"""Native Windows desktop entrypoint: instant pywebview window + background FastAPI + tray."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import ctypes.wintypes
import html
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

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
<body style="margin:0;height:100vh;background:#07080B;color:#F2F4F7;font-family:Inter,Segoe UI,system-ui,sans-serif;display:flex;align-items:center;justify-content:center;overflow:hidden;">
  <div style="text-align:center;">
    <div style="width:42px;height:42px;margin:0 auto 14px;border-radius:14px;background:rgba(20,184,166,0.16);border:1px solid rgba(20,184,166,0.45);display:flex;align-items:center;justify-content:center;">
      <div style="width:14px;height:14px;background:#14b8a6;border-radius:3px;transform:rotate(45deg);"></div>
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


def _clamp_window_geometry(
    x: int | None,
    y: int | None,
    w: int,
    h: int,
) -> tuple[int | None, int | None, int, int]:
    """Clamp window size >= 900x600 and ensure saved coordinates lie inside virtual screen."""
    w = max(900, int(w))
    h = max(600, int(h))
    if sys.platform != "win32" or x is None or y is None:
        return None, None, w, h
    try:
        user32 = ctypes.windll.user32
        vx = int(user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
        vy = int(user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
        vw = max(900, int(user32.GetSystemMetrics(78)))  # SM_CXVIRTUALSCREEN
        vh = max(600, int(user32.GetSystemMetrics(79)))  # SM_CYVIRTUALSCREEN
        w = min(w, vw)
        h = min(h, vh)
        clamped_x = max(vx, min(int(x), vx + vw - 200))
        clamped_y = max(vy, min(int(y), vy + vh - 120))
        return clamped_x, clamped_y, w, h
    except Exception:
        return None, None, w, h


def _load_window_state(data_dir: Path) -> dict[str, int | bool | None]:
    default_w, default_h = _get_work_area_size()
    state_file = data_dir / "window_state.json"
    if not state_file.is_file():
        return {"x": None, "y": None, "width": max(900, default_w), "height": max(600, default_h), "maximized": False}
    try:
        raw = json.loads(state_file.read_text(encoding="utf-8"))
        x, y, w, h = _clamp_window_geometry(
            raw.get("x"),
            raw.get("y"),
            int(raw.get("width") or default_w),
            int(raw.get("height") or default_h),
        )
        return {"x": x, "y": y, "width": w, "height": h, "maximized": bool(raw.get("maximized", False))}
    except Exception:
        return {"x": None, "y": None, "width": max(900, default_w), "height": max(600, default_h), "maximized": False}


def _save_window_state(data_dir: Path, window: webview.Window, maximized: bool) -> None:
    try:
        w = max(900, int(window.width))
        h = max(600, int(window.height))
        x = int(window.x)
        y = int(window.y)
        payload = {"x": x, "y": y, "width": w, "height": h, "maximized": bool(maximized)}
        (data_dir / "window_state.json").write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        pass


def _apply_win32_window_styling(window: webview.Window, *, dark: bool = True) -> None:
    """Apply dark or light immersive titlebar and rounded DWM corners on Windows 10/11."""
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
        dark_mode = ctypes.c_int(1 if dark else 0)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode))
        dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode))

        # Subtle caption color (#07080B -> BGR 0x000B0807 in dark; #F8FAFC -> 0x00FCFAF8 in light)
        caption_color = ctypes.c_int(0x000B0807 if dark else 0x00FCFAF8)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))

        corner_pref = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref))
    except Exception as exc:
        logger.debug("Win32 styling skipped: %s", exc)


def read_win32_clipboard() -> str:
    """Read UTF-16 text (CF_UNICODETEXT) from the Windows clipboard."""
    if sys.platform != "win32":
        return ""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.restype = ctypes.c_bool
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool

    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(13)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def write_win32_clipboard(text: str) -> bool:
    """Write UTF-16 text (CF_UNICODETEXT) to the Windows clipboard with CRLF normalization and readback verify."""
    if sys.platform != "win32":
        return False
    crlf = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.EmptyClipboard.restype = ctypes.c_bool
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.restype = ctypes.c_bool
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool

    buf = ctypes.create_unicode_buffer(crlf)
    byte_len = ctypes.sizeof(buf)
    h_mem = kernel32.GlobalAlloc(0x0002, byte_len)
    if not h_mem:
        return False
    ptr = kernel32.GlobalLock(h_mem)
    if not ptr:
        return False
    ctypes.memmove(ptr, buf, byte_len)
    kernel32.GlobalUnlock(h_mem)

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.02)
    if not opened:
        return False
    try:
        user32.EmptyClipboard()
        res = user32.SetClipboardData(13, h_mem)  # CF_UNICODETEXT = 13
        if not res:
            return False
    finally:
        user32.CloseClipboard()

    return read_win32_clipboard() == crlf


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

    def set_titlebar_theme(self, theme: str) -> None:
        if self._window is not None:
            _apply_win32_window_styling(self._window, dark=(theme != "light"))

    def open_external(self, url: str) -> bool:
        """Open only verified instagram.com URLs in the default system browser."""
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("https", "http") or not (
            host == "instagram.com" or host.endswith(".instagram.com")
        ):
            return False
        import webbrowser

        return bool(webbrowser.open(url))

    def read_clipboard(self) -> str:
        """Read clipboard text via Win32 CF_UNICODETEXT."""
        return read_win32_clipboard().rstrip("\r\n")

    def copy_to_clipboard(self, text: str) -> bool:
        """Write clipboard text via Win32 CF_UNICODETEXT with readback verification."""
        return write_win32_clipboard(text)

    def open_file(self, path_str: str) -> bool:
        p = Path(path_str)
        if not p.exists():
            return False
        if sys.platform == "win32":
            os.startfile(str(p))
            return True
        return False

    def show_in_folder(self, path_str: str) -> bool:
        p = Path(path_str)
        if not p.exists():
            return False
        if sys.platform == "win32":
            subprocess.Popen(["explorer.exe", f"/select,{p}"])
            return True
        return False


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
    saved_state = _load_window_state(config.data_dir)
    win_w = int(saved_state["width"] or 1280)
    win_h = int(saved_state["height"] or 820)
    win_x = saved_state["x"] if isinstance(saved_state["x"], int) else None
    win_y = saved_state["y"] if isinstance(saved_state["y"], int) else None

    window = webview.create_window(
        title="ClipTrack",
        html=_LOADING_HTML,
        js_api=bridge,
        width=win_w,
        height=win_h,
        x=win_x,
        y=win_y,
        min_size=(900, 600),
        frameless=False,
        easy_drag=False,
        resizable=True,
        background_color="#07080B",
    )
    assert window is not None
    bridge.attach(window)
    if saved_state.get("maximized"):
        bridge._is_maximized = True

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
        _save_window_state(config.data_dir, window, bridge._is_maximized)
        exiting.set()
        rt = runtime_holder.get("runtime")
        if rt is not None:
            with contextlib.suppress(Exception):
                rt.scheduler.shutdown()
            with contextlib.suppress(Exception):
                rt.db.close()
        tray_obj = tray_holder.get("tray")
        if tray_obj is not None:
            with contextlib.suppress(Exception):
                tray_obj.stop()  # type: ignore[attr-defined]
        srv = server_holder.get("server")
        if srv is not None:
            srv.should_exit = True  # type: ignore[attr-defined]
        guard.release()
        return True

    window.events.closing += _on_closing
    window.events.resized += lambda _w, _h: _save_window_state(config.data_dir, window, bridge._is_maximized)
    window.events.moved += lambda _x, _y: _save_window_state(config.data_dir, window, bridge._is_maximized)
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
                rt.scheduler.scheduler._eventloop,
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
        _save_window_state(config.data_dir, window, bridge._is_maximized)
        exiting.set()
        with contextlib.suppress(Exception):
            window.destroy()
        tray_obj = tray_holder.get("tray")
        if tray_obj is not None:
            with contextlib.suppress(Exception):
                tray_obj.stop()  # type: ignore[attr-defined]
        srv = server_holder.get("server")
        if srv is not None:
            srv.should_exit = True  # type: ignore[attr-defined]
        guard.release()
        os._exit(0)

    guard.start_focus_listener(_focus_window)

    try:
        webview.start(func=_boot_backend, args=(window,), gui="edgechromium", debug=config.dev_mode)
    except Exception:
        logger.exception("pywebview loop exited with error")
    finally:
        exiting.set()
        rt = runtime_holder.get("runtime")
        if rt is not None:
            with contextlib.suppress(Exception):
                rt.scheduler.shutdown()
            with contextlib.suppress(Exception):
                rt.db.close()
        tray_obj = tray_holder.get("tray")
        if tray_obj is not None:
            with contextlib.suppress(Exception):
                tray_obj.stop()  # type: ignore[attr-defined]
        guard.release()
        srv = server_holder.get("server")
        if srv is not None:
            srv.should_exit = True  # type: ignore[attr-defined]
        os._exit(0)

    return 0
