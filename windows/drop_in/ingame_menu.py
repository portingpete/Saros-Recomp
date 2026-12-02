"""Serve the PC settings dialog for the game launched from this workspace."""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path

import win32con as c
import win32gui as gui
import win32process

from drop_in import launcher_dialog, pc_display, pc_settings

KEY = 0x71  # F2
HOTKEY = 1
user = ctypes.WinDLL("user32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.restype = kernel.CreateEventW.restype = ctypes.c_void_p
kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
kernel.CloseHandle.argtypes = [ctypes.c_void_p]
kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
user.GetForegroundWindow.restype = ctypes.c_void_p


def image_of(pid):
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        name = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(name))
        return Path(name.value) if kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)) else None
    finally:
        kernel.CloseHandle(handle)


def game_window(exe):
    """The visible window of the game started from exe, with its process id, or (None, None)."""
    found = []

    def visit(hwnd, _):
        title = gui.GetWindowText(hwnd).lower()
        if gui.IsWindowVisible(hwnd) and ("saros" in title or "ppsa07631" in title):
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if pid != os.getpid() and image_of(pid) == exe:
                found.append((hwnd, pid))
        return True

    try:
        gui.EnumWindows(visit, None)
    except gui.error:
        pass
    return found[0] if found else (None, None)


def live_defaults(pid, launch_values):
    game = pc_settings.Game(pid)
    try:
        return pc_settings.live_defaults(game, launch_values)
    finally:
        game.close()


def open_panel(kit, hwnd, pid, defaults, controls):
    before = pc_settings.load(kit)
    choice = launcher_dialog.edit_settings(hwnd, kit, game=hwnd, controls=controls, live=defaults is not None)
    if choice == launcher_dialog.QUIT_GAME:
        gui.PostMessage(hwnd, c.WM_CLOSE, 0, 0)
        return
    if choice == 1:
        after = pc_settings.load(kit)
        pc_settings.write_input(controls, after)
        if defaults is not None:
            game = pc_settings.Game(pid)
            try:
                pc_settings.apply_live(game, before, after, defaults)
            finally:
                game.close()
    if gui.IsWindow(hwnd):
        try:
            gui.SetForegroundWindow(hwnd)
        except gui.error:
            pass


def watch(kit, play, stop, size):
    exe = (Path(play) / "Saros.exe").resolve()
    controls = Path(play) / "anyps5-input.ini"
    event = kernel.CreateEventW(None, False, False, "SarosSettingsPanel-%d" % os.getpid())
    launch_values = pc_settings.load(kit)
    hwnd = defaults = None
    checked = registered = False
    message = wintypes.MSG()
    try:
        while not stop.is_set():
            wanted = kernel.WaitForSingleObject(event, 100) == 0
            if hwnd is None or not gui.IsWindow(hwnd):
                hwnd, pid = game_window(exe)
                if hwnd is None:
                    continue
            front = user.GetForegroundWindow() == hwnd
            if front and not registered:
                registered = bool(user.RegisterHotKey(None, HOTKEY, 0x4000, KEY))
            elif registered and not front:
                user.UnregisterHotKey(None, HOTKEY)
                registered = False
            while user.PeekMessageW(ctypes.byref(message), None, c.WM_HOTKEY, c.WM_HOTKEY, c.PM_REMOVE):
                wanted |= front
            if front and not registered and (user.GetAsyncKeyState(KEY) & 1):
                wanted = True
            if not wanted:
                continue
            if registered:
                user.UnregisterHotKey(None, HOTKEY)
                registered = False
            if not checked:
                checked = True
                if pc_display.verified_title(exe, size, pc_settings.GAME_SHA256):
                    try:
                        defaults = live_defaults(pid, launch_values)
                        if size == (1280, 720) and launch_values["display", "frame_limit"] != "default":
                            defaults["t.MaxFPS"] = 60
                    except (ValueError, OSError):
                        pass
            try:
                open_panel(kit, hwnd, pid, defaults, controls)
            except (OSError, ValueError, gui.error) as error:
                print(f"PC settings: {error}", flush=True)
    finally:
        if registered:
            user.UnregisterHotKey(None, HOTKEY)
        kernel.CloseHandle(event)
