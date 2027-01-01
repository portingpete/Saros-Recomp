"""Modern Carcosa Eclipse + Tactical Telemetry Deck launcher for Saros PC."""
import configparser
import ctypes
from ctypes import wintypes
import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

from drop_in import controls_dialog, pc_display, pc_settings

UI_HTML = Path(__file__).with_name("launcher_ui.html")
NATIVE_HOST = Path(__file__).with_name("saros_launcher_host.exe")
WINDOW_TITLE = "SAROS — PC Launcher"


def _find_edge():
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if not base:
            continue
        p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if p.is_file():
            return p
    return None


def _desktop_size():
    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
    return [int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))]


def _find_launcher_hwnd(title_sub=WINDOW_TITLE):
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if title_sub in buf.value:
                    found.append(hwnd)
                    return False
        return True

    user32.EnumWindows(enum_cb, 0)
    return found[0] if found else None


def _apply_dark_titlebar(hwnd):
    try:
        dwmapi = ctypes.windll.dwmapi
        val = ctypes.c_int(1)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win11 / Win10 20H1+)
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def _hide_console():
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(wintypes.HWND(hwnd), 0)  # SW_HIDE
    except Exception:
        pass


def _focus_existing_launcher():
    hwnd = _find_launcher_hwnd()
    if hwnd:
        user32 = ctypes.windll.user32
        user32.ShowWindow(wintypes.HWND(hwnd), 9)  # SW_RESTORE
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
        return True
    return False


def _minimize_launcher():
    hwnd = _find_launcher_hwnd()
    if hwnd:
        ctypes.windll.user32.ShowWindow(wintypes.HWND(hwnd), 6)  # SW_MINIMIZE


def _read_kyty_build_info(kit):
    prx = Path(kit) / "Saros Windows" / "play" / "libs" / "kyty_gpu.prx"
    if not prx.is_file():
        return "not built", "—"
    try:
        h = hashlib.sha256(prx.read_bytes()).hexdigest()[:10].upper()
        ts = datetime.datetime.fromtimestamp(prx.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        return h, ts
    except OSError:
        return "—", "—"


def _read_log_telemetry(kit, workspace):
    base = Path(workspace) if workspace else (Path(kit) / "Saros Windows")
    log = base / "last-game.log"
    out_fps = None
    base_fps = None
    readback = "—"
    if not log.is_file():
        return out_fps, base_fps, readback
    try:
        size = log.stat().st_size
        with log.open("rb") as f:
            if size > 65536:
                f.seek(size - 65536)
            tail = f.read().decode("utf-8", errors="ignore")
        for m in re.finditer(r"Streamline:\s+base_fps=([0-9.]+)\s+dlssg_presented_per_frame=\d+\s+est_output_fps=([0-9.]+)", tail):
            base_fps = float(m.group(1))
            out_fps = float(m.group(2))
        for m in re.finditer(r"other threads \d+ readbacks in ([0-9.]+) s", tail):
            readback = f"{float(m.group(1)):.2f} s / 10s"
    except OSError:
        pass
    return out_fps, base_fps, readback


def _load_display_ini(kit):
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read(Path(kit) / "display.ini", encoding="utf-8-sig")
    return {
        "profile": "performance",
        "preset": cfg.get("display", "preset", fallback="desktop").strip().lower(),
        "mode": cfg.get("display", "mode", fallback="exclusive").strip().lower(),
        "aim": cfg.get("input", "aim", fallback="mouse").strip().lower(),
        "workspace": cfg.get("installation", "workspace", fallback="").strip(),
        "in_place": cfg.get("installation", "in_place", fallback="no").strip().lower() in ("yes", "true", "1", "on"),
    }


def _save_all(kit, payload, save_gui_settings):
    kit = Path(kit)
    d = payload.get("display_ini", {})
    ws = payload.get("workspace", "").strip()
    in_place = bool(payload.get("in_place", False))

    cfg = configparser.ConfigParser(interpolation=None)
    disp_path = kit / "display.ini"
    if disp_path.is_file():
        cfg.read(disp_path, encoding="utf-8-sig")
    for sec in ("display", "input", "installation"):
        if not cfg.has_section(sec):
            cfg.add_section(sec)
    cfg["display"]["preset"] = d.get("preset", "desktop")
    cfg["display"]["profile"] = "performance"
    cfg["display"]["mode"] = d.get("mode", "exclusive")
    cfg["input"]["aim"] = d.get("aim", "mouse")
    cfg["installation"]["workspace"] = ws
    cfg["installation"]["in_place"] = "yes" if in_place else "no"
    buf = io.StringIO()
    cfg.write(buf)
    try:
        disp_path.write_text(buf.getvalue(), encoding="utf-8")
    except OSError:
        pass

    game = payload.get("game", "").strip()
    if game:
        try:
            (kit / "last-game.json").write_text(json.dumps({"folder": game}, indent=2), encoding="utf-8")
        except OSError:
            pass

    # Save settings.ini cleanly via pc_settings.save
    raw_settings = payload.get("settings", {})
    values = pc_settings.load(kit)
    for opt in pc_settings.OPTIONS:
        sec = raw_settings.get(opt.section, {})
        if opt.key in sec and str(sec[opt.key]) in opt.choices:
            values[opt.section, opt.key] = str(sec[opt.key])
    pc_settings.save(kit, values)

    # Sync key env flags directly into performance-environment.json too so they stay consistent
    perf_env = kit / "windows" / "drop_in" / "performance-environment.json"
    if perf_env.is_file():
        try:
            env_data = json.loads(perf_env.read_text(encoding="utf-8"))
            upscaler = values["upscaling", "upscaler"]
            env_data["KYTY_PSSR_UPSCALER"] = "DLSS" if upscaler == "dlss" else "LINEAR"
            env_data["KYTY_DLSS_PRESET"] = values["upscaling", "dlss_preset"]
            fg_val = values["upscaling", "frame_gen"]
            fg_on = (upscaler == "dlss" and fg_val != "off")
            env_data["KYTY_DLSS_FG"] = "1" if fg_on else "0"
            env_data["KYTY_DLSS_FG_MULT"] = "4" if fg_val == "4x" else ("3" if fg_val == "3x" else "2")
            env_data["KYTY_HDR"] = "1" if values["display", "hdr"] == "auto" else "0"
            if values["display", "hdr"] == "sdr":
                env_data["APS5_FORCE_SDR"] = "1"
            else:
                env_data.pop("APS5_FORCE_SDR", None)
            if values["debug", "frame_census"] == "on":
                env_data["KYTY_FRAME_CENSUS"] = "1"
            else:
                env_data.pop("KYTY_FRAME_CENSUS", None)
            dlss_dir = (Path(ws) if ws else (kit / "Saros Windows")) / "dlss"
            sl_dir = (Path(ws) if ws else (kit / "Saros Windows")) / "streamline"
            if not dlss_dir.is_dir():
                dlss_dir = kit / "Saros Windows" / "dlss"
            if not sl_dir.is_dir():
                sl_dir = kit / "Saros Windows" / "streamline"
            env_data["KYTY_DLSS_FOLDER"] = str(dlss_dir)
            env_data["KYTY_STREAMLINE_FOLDER"] = str(sl_dir)
            perf_env.write_text(json.dumps(env_data, indent=2) + "\n", encoding="utf-8")
        except Exception:
            pass
    return values


def run_modern_launcher(kit, discover, browse, read_json, save_gui_settings):
    """Run the Carcosa Eclipse + Tactical Telemetry Deck launcher window.

    Returns True if handled (launcher managed its own lifecycle and game launches),
    or False if Edge is unavailable so caller can fall back to the classic Win32 dialog.
    """
    if not UI_HTML.is_file():
        return False
    edge = None if NATIVE_HOST.is_file() else _find_edge()
    if not NATIVE_HOST.is_file() and edge is None:
        return False
    _hide_console()

    # Single-instance guard: if launcher is already running, restore & focus it instead of spawning a duplicate
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, "Local\\SarosPCLauncherSingleInstance")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        _focus_existing_launcher()
        if mutex:
            kernel32.CloseHandle(mutex)
        return True

    kit = Path(kit)
    play_script = kit / "windows" / "drop_in" / "play.py"
    state = {
        "running": False,
        "action": "",
        "message": "Ready.",
        "proc": None,
        "workspace": "",
    }
    state_lock = threading.Lock()

    def build_meta():
        dw, dh = _desktop_size()
        res_list = [["desktop", f"Desktop ({dw} × {dh})"]]
        res_sizes = {"desktop": [dw, dh]}
        for k, (w, h) in pc_display.PRESETS.items():
            res_list.append([k, f"{w} × {h}"])
            res_sizes[k] = [w, h]
        choices = {}
        for opt in pc_settings.OPTIONS:
            choices[f"{opt.section}.{opt.key}"] = [[k, v] for k, v in opt.choices.items()]
        b_hash, b_time = _read_kyty_build_info(kit)
        return {
            "desktop_size": [dw, dh],
            "resolutions": res_list,
            "res_sizes": res_sizes,
            "choices": choices,
            "build_hash": b_hash,
            "build_time": b_time,
        }

    def initial_game_path():
        saved = read_json(kit / "last-game.json")
        if saved and saved.get("folder") and Path(saved["folder"]).exists():
            return saved["folder"]
        try:
            found = discover(None, prompt=False)
            return str(found) if found else ""
        except Exception:
            return ""

    def launch_game(payload):
        with state_lock:
            if state["running"]:
                return {"ok": False, "message": "Saros is already running."}
        game = payload.get("game", "").strip()
        if not game or not Path(game).exists():
            return {"ok": False, "message": "Select a valid Saros game folder or archive first."}
        _save_all(kit, payload, save_gui_settings)

        action = payload.get("action", "play")
        d = payload.get("display_ini", {})
        ws = payload.get("workspace", "").strip()
        py_exe = Path(sys.executable)
        pyw_exe = py_exe.with_name("pythonw.exe")
        cmd = [
            str(pyw_exe if pyw_exe.is_file() else py_exe), str(play_script),
            "--game", game,
            "--preset", d.get("preset", "desktop"),
            "--profile", "performance",
            "--aim", d.get("aim", "mouse"),
        ]
        mode = d.get("mode", "exclusive")
        if mode == "borderless":
            cmd.append("--fullscreen")
        elif mode == "windowed":
            cmd.append("--windowed")
        else:
            cmd.append("--exclusive")
        if payload.get("in_place"):
            cmd.append("--in-place")
        if ws:
            cmd += ["--workspace", ws]
        if action == "prepare":
            cmd.append("--prepare-only")
        elif action == "verify":
            cmd.append("--check")

        with state_lock:
            state["running"] = True
            state["action"] = "PREPARING" if action == "prepare" else ("VERIFYING" if action == "verify" else "RUNNING")
            state["message"] = "Launching Saros…" if action == "play" else f"Running {action}…"
            state["workspace"] = ws

        if action == "play":
            threading.Timer(0.25, _minimize_launcher).start()

        def worker():
            code = 0
            try:
                proc = subprocess.Popen(cmd, cwd=str(kit), creationflags=subprocess.CREATE_NO_WINDOW)
                with state_lock:
                    state["proc"] = proc
                code = proc.wait()
            except Exception as exc:
                with state_lock:
                    state["message"] = f"Launch error: {exc}"
            finally:
                with state_lock:
                    state["running"] = False
                    state["proc"] = None
                    if action == "play":
                        state["message"] = "Session ended cleanly." if code == 0 else f"Exited with code {code}."
                    else:
                        state["message"] = "Installation ready." if code == 0 else f"{action} failed (code {code})."

        threading.Thread(target=worker, daemon=True).start()
        return {"ok": True, "message": state["message"]}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, obj, code=200):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/" or self.path.startswith("/?"):
                raw = UI_HTML.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if self.path == "/api/state":
                disp = _load_display_ini(kit)
                vals = pc_settings.load(kit)
                grouped = {}
                for opt in pc_settings.OPTIONS:
                    grouped.setdefault(opt.section, {})[opt.key] = vals[opt.section, opt.key]
                self._send_json({
                    "game": initial_game_path(),
                    "workspace": disp["workspace"],
                    "in_place": disp["in_place"],
                    "display_ini": {k: disp[k] for k in ("profile", "preset", "mode", "aim")},
                    "settings": grouped,
                    "meta": build_meta(),
                })
                return
            if self.path == "/api/status":
                with state_lock:
                    running = state["running"]
                    action = state["action"]
                    msg = state["message"]
                    ws = state["workspace"]
                out_fps, base_fps, rb = _read_log_telemetry(kit, ws)
                self._send_json({
                    "running": running,
                    "action": action,
                    "message": msg,
                    "out_fps": out_fps,
                    "base_fps": base_fps,
                    "readback": rb,
                })
                return
            self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if self.path == "/api/browse":
                kind = body.get("kind", "game_folder")
                hwnd = _find_launcher_hwnd() or 0
                if kind == "workspace":
                    chosen = browse(hwnd, "Select installation folder for Saros")
                else:
                    chosen = browse(hwnd, "Select your Saros folder containing eboot.bin")
                self._send_json({"path": str(chosen) if chosen else ""})
                return
            if self.path == "/api/controls":
                ws = body.get("workspace", "").strip()
                base = Path(ws) if ws else (kit / "Saros Windows")
                controls = base / "play" / "anyps5-input.ini"
                if not controls.is_file():
                    self._send_json({"ok": False, "message": "Prepare files first to edit anyps5-input.ini."})
                    return
                hwnd = _find_launcher_hwnd() or 0
                controls_dialog.edit_controls(hwnd, controls)
                self._send_json({"ok": True, "message": "Keybinds updated."})
                return
            if self.path == "/api/launch":
                self._send_json(launch_game(body))
                return
            self.send_error(404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    profile_dir = kit / "Saros Windows" / ".launcher_ui_webview2"
    profile_dir.mkdir(parents=True, exist_ok=True)
    url = f"http://127.0.0.1:{port}/"
    if NATIVE_HOST.is_file():
        icon_src = kit / "Play Saros.exe"
        host_proc = subprocess.Popen([
            str(NATIVE_HOST),
            url,
            str(profile_dir),
            str(icon_src) if icon_src.is_file() else "",
        ], creationflags=subprocess.CREATE_NO_WINDOW)
        host_proc.wait()
    else:
        edge_proc = subprocess.Popen([
            str(edge),
            f"--app={url}",
            "--window-size=1180,760",
            f"--user-data-dir={profile_dir}",
            "--force-dark-mode",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=msEdgeSidebarV2",
        ], creationflags=subprocess.CREATE_NO_WINDOW)
        def style_window():
            for _ in range(40):
                hwnd = _find_launcher_hwnd()
                if hwnd:
                    _apply_dark_titlebar(hwnd)
                    return
                time.sleep(0.1)
        threading.Thread(target=style_window, daemon=True).start()
        edge_proc.wait()
    server.shutdown()
    if mutex:
        kernel32.CloseHandle(mutex)
    return True
