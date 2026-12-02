"""Serve the game's native pause widgets. Only the launcher writes player configuration."""
import configparser
import ctypes
from ctypes import wintypes
import io
import mmap
import os
from pathlib import Path
import struct
import uuid

import win32gui as gui
import win32process

from drop_in import controls_dialog, launcher_dialog, pc_display, pc_settings

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.restype = ctypes.c_void_p
kernel.CloseHandle.argtypes = [ctypes.c_void_p]
kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]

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



ROWS, UNITS = 9, 96
HEADER = struct.Struct("<8i")
BYTES = HEADER.size + ROWS * UNITS * 2
GROUPS = {
    "Display": ["mode", "preset", "refresh_rate", "vsync", "frame_limit"],
    "Graphics": ["fov", "anti_aliasing", "texture_filter", "anisotropic", "shadows", "ambient_occlusion"],
    "Effects": ["screen_shake", "motion_blur", "bloom", "depth_of_field", "film_grain", "chromatic_aberration", "vignette", "lens_flare"],
    "Mouse and keyboard": ["mouse_look", "mouse_sensitivity", "prompts"],
}
OPTIONS = {o.key: o for o in pc_settings.OPTIONS}
DISPLAY = {"mode": ("Display mode", launcher_dialog.MODES), "preset": ("Resolution", launcher_dialog.PRESETS)}
ACTIONS = dict(controls_dialog.ACTIONS)


class Menu:
    def __init__(self, kit, play, size):
        self.kit, self.play, self.size = Path(kit), Path(play), size
        self.controls = self.play / "anyps5-input.ini"
        self.launch_values = pc_settings.load(kit)
        self.defaults = None
        self.page, self.group, self.offset, self.action = "home", "", 0, ""
        self.capture = None
        self.choice_offset = 0

    def display(self):
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(self.kit / "display.ini", encoding="utf-8-sig")
        return cfg

    def setting(self, key):
        if key in DISPLAY:
            label, choices = DISPLAY[key]
            value = self.display().get("display", key, fallback="windowed" if key == "mode" else "desktop")
            return label, choices, value, True
        option = OPTIONS[key]
        value = pc_settings.load(self.kit)[option.section, key]
        return option.label, option.choices, value, not pc_settings.is_live(option) or key == "frame_limit"

    def change(self, key, new):
        _, choices, value, _ = self.setting(key)
        if new not in choices or new == value:
            return
        if key in DISPLAY:
            cfg = self.display()
            if not cfg.has_section("display"):
                cfg.add_section("display")
            cfg["display"][key] = new
            stream = io.StringIO()
            cfg.write(stream)
            pc_settings.atomic_input(self.kit / "display.ini", stream.getvalue().encode("utf-8"))
            return
        option = OPTIONS[key]
        before = pc_settings.load(self.kit)
        after = dict(before)
        after[option.section, key] = new
        pc_settings.save(self.kit, after)
        pc_settings.write_input(self.controls, after)
        if pc_settings.is_live(option):
            exe = (self.play / "Saros.exe").resolve()
            _, pid = game_window(exe)
            if pid:
                if self.defaults is None and not pc_display.verified_title(exe, self.size, pc_settings.GAME_SHA256):
                    return
                game = pc_settings.Game(pid)
                try:
                    if self.defaults is None:
                        self.defaults = pc_settings.live_defaults(game, self.launch_values)
                        if self.size == (1280, 720) and self.launch_values["display", "frame_limit"] != "default":
                            self.defaults["t.MaxFPS"] = 60
                    pc_settings.apply_live(game, before, after, self.defaults)
                finally:
                    game.close()

    def view(self):
        """Pairs of visible labels and the action for that row. Row zero is the page heading."""
        if self.capture:
            return [("Press a key or mouse button", None), ("Cancel", "back")]
        if self.page == "home":
            return [("PC SETTINGS", None), *((g, g) for g in GROUPS), ("Key bindings", "bindings"), ("Back to pause menu", "back")]
        if self.page == "choices":
            name, choices, value, restart = self.setting(self.action)
            items = list(choices.items())
            rows = [(name + ("  (* restart)" if restart else ""), None)]
            for key, text in items[self.choice_offset:self.choice_offset + 5]:
                rows.append((("[x] " if key == value else "") + text, key))
            if self.choice_offset:
                rows.append(("Previous page", "previous"))
            if self.choice_offset + 5 < len(items):
                rows.append(("Next page", "next"))
            return rows + [("Back", "back")]
        if self.page == "binding":
            bound = controls_dialog.read(self.controls).get(self.action, [])
            return [(ACTIONS[self.action], None), ("Change: " + controls_dialog.shown(bound), "replace"),
                    ("Add another binding", "append"), ("Clear bindings", "clear"), ("Back", "back")]
        keys = list(ACTIONS) if self.group == "bindings" else GROUPS[self.group]
        header = "KEY BINDINGS" if self.group == "bindings" else self.group.upper()
        rows = [(header + ("  (* restart)" if self.group != "bindings" else ""), None)]
        if self.group == "bindings":
            bindings = controls_dialog.read(self.controls)
        for key in keys[self.offset:self.offset + 5]:
            if self.group == "bindings":
                label = ACTIONS[key] + ": " + controls_dialog.shown(bindings.get(key, []))
            else:
                name, choices, value, restart = self.setting(key)
                label = name + ("*" if restart else "") + ": " + choices.get(value, value)
            rows.append((label, key))
        if self.offset:
            rows.append(("Previous page", "previous"))
        if self.offset + 5 < len(keys):
            rows.append(("Next page", "next"))
        return rows + [("Back", "back")]

    def back(self):
        if self.capture:
            self.capture = None
        elif self.page in ("binding", "choices"):
            self.page = "group"
        elif self.page == "group":
            self.page = "home"
        else:
            return 0
        return 1

    def command(self, kind, row, arg):
        if kind == 6:
            self.page, self.capture = "home", None
            return 1
        if kind == 2:
            return self.back()
        if self.capture and kind in (3, 4):
            source = (controls_dialog.EXTENDED if arg & 256 else controls_dialog.PLAIN).get(arg & 255) if kind == 3 else None
            if kind == 3 and source:
                source = "KEY:" + source
            if kind == 4:
                source = {1:"MOUSE:Left", 2:"MOUSE:Right", 3:"MOUSE:Middle", 4:"MOUSE:X1", 5:"MOUSE:X2"}.get(arg)
            if source:
                sources = controls_dialog.read(self.controls).get(self.action, []) if self.capture == "append" else []
                controls_dialog.write(self.controls, self.action, list(dict.fromkeys([*sources, source])))
                self.capture = None
            return 2 if self.capture else 1
        entries = self.view()
        if kind != 1 or not 0 < row < len(entries):
            return 2 if self.capture else 1
        key = entries[row][1]
        if key == "back":
            return self.back()
        if self.page == "home":
            self.group, self.offset, self.page = key, 0, "group"
        elif self.page == "choices":
            if key in ("previous", "next"):
                self.choice_offset += 5 if key == "next" else -5
            else:
                self.change(self.action, key)
                self.page = "group"
        elif key in ("previous", "next"):
            self.offset += 5 if key == "next" else -5
        elif self.page == "binding":
            if key == "clear":
                controls_dialog.write(self.controls, self.action, [])
            else:
                self.capture = key
        elif self.group == "bindings":
            self.page, self.action = "binding", key
        else:
            self.action, self.page = key, "choices"
            _, choices, value, _ = self.setting(key)
            self.choice_offset = (list(choices).index(value) // 5) * 5 if value in choices else 0
        return 2 if self.capture else 1


def create_channel():
    name = "Local\\SarosPCMenu-" + uuid.uuid4().hex
    return name, mmap.mmap(-1, BYTES, tagname=name)


def watch(kit, play, stop, size, channel):
    menu = Menu(kit, play, size)
    handled = 0
    while not stop.wait(.012):
        sequence, kind, row, arg = struct.unpack_from("<4i", channel)
        if sequence == handled:
            continue
        previous = (menu.page, menu.group, menu.offset, menu.choice_offset, menu.capture)
        try:
            state = menu.command(kind, row, arg)
            rows = menu.view() if state else []
        except (ValueError, OSError, configparser.Error) as error:
            print(f"PC settings: {error}", flush=True)
            state, rows = 1, menu.view()
            rows[0] = ("Could not apply setting", None)
        selected = row if previous == (menu.page, menu.group, menu.offset, menu.choice_offset, menu.capture) else 1
        for i, (label, _) in enumerate(rows):
            data = label.encode("utf-16-le")[:2 * (UNITS - 1)]
            offset = HEADER.size + i * UNITS * 2
            channel[offset:offset + UNITS * 2] = data.ljust(UNITS * 2, b"\0")
        struct.pack_into("<3i", channel, 20, len(rows), state, max(1, min(selected, len(rows) - 1)))
        # Publish last. The game holds off sending another command until it consumes this response.
        struct.pack_into("<i", channel, 16, sequence)
        handled = sequence
