"""Serve the game's native Settings UI widgets. Only the launcher writes player configuration."""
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


TABS, ROWS = 5, 32
TITLE_UNITS, TAB_UNITS = 48, 32
LABEL_UNITS, VALUE_UNITS, DESC_UNITS = 64, 64, 256
HEADER = struct.Struct("<12i")
ROW_HEADER = struct.Struct("<3i")
HEADER_TITLE_OFFSET = HEADER.size
TAB_NAMES_OFFSET = HEADER_TITLE_OFFSET + TITLE_UNITS * 2
ROWS_OFFSET = TAB_NAMES_OFFSET + TABS * TAB_UNITS * 2
ROW_BYTES = ROW_HEADER.size + (LABEL_UNITS + VALUE_UNITS + DESC_UNITS) * 2
BYTES = ROWS_OFFSET + ROWS * ROW_BYTES

KIND_ENUM = 0
KIND_ACTION = 1
KIND_SLIDER = 2
SLIDERS = {"fov"}
LIVE_CHANNEL = {"fov", "prompts"}
PROMPT_MODES = {"default": 0, "keyboard": 1, "controller": 2}
FLAG_MODIFIED = 1
FLAG_RESTART = 2

TAB_SPECS = [
    ("DISPLAY", "Display", ["mode", "preset", "refresh_rate", "vsync", "frame_limit", "language"]),
    ("GRAPHICS", "Graphics", ["fov", "anti_aliasing", "texture_filter", "anisotropic", "shadows", "ambient_occlusion"]),
    ("EFFECTS", "Effects", ["screen_shake", "motion_blur", "bloom", "depth_of_field", "film_grain", "chromatic_aberration", "vignette", "lens_flare"]),
    ("CONTROLS", "Controls", ["mouse_look", "mouse_sensitivity", "prompts"]),
    ("KEY BINDINGS", "Key bindings", None),
]

DESCRIPTIONS = {
    "mode": "Choose between Windowed, Borderless fullscreen, and Exclusive fullscreen display output.",
    "preset": "Select the target window or display resolution.",
    "refresh_rate": "Request a specific refresh rate when using Exclusive fullscreen mode.",
    "vsync": "Synchronize presentation with monitor vertical blanking to prevent screen tearing.",
    "frame_limit": "Cap the maximum rendered frame rate. Higher limits may also raise the guest flip clock after restart.",
    "language": "Select the default console language for menus, subtitles, and voice dialogue. All 12 bundled voice packs can also be switched under Pause > Settings > Audio.",
    "fov": "Adjust the horizontal gameplay camera field of view in degrees. Slide all the way left for the default game camera.",
    "anti_aliasing": "Select edge smoothing and temporal upsampling method.",
    "texture_filter": "Override texture magnification and mipmap filtering on world and character surfaces.",
    "anisotropic": "Improve clarity of textures viewed at shallow angles.",
    "shadows": "Set overall shadow map and Virtual Shadow Map detail quality.",
    "ambient_occlusion": "Toggle screen-space and short-range Lumen ambient occlusion.",
    "screen_shake": "Enable or disable gameplay camera shake effects.",
    "motion_blur": "Toggle camera and object motion blur.",
    "bloom": "Toggle post-process bloom glow around bright highlights.",
    "depth_of_field": "Toggle cinematic depth-of-field blur.",
    "film_grain": "Toggle film grain post-processing noise.",
    "chromatic_aberration": "Toggle lens chromatic fringe distortion at screen edges.",
    "vignette": "Toggle screen-corner vignette darkening.",
    "lens_flare": "Toggle bright light source lens flare streaks.",
    "mouse_look": "Choose direct mouse camera rotation or virtual right-stick emulation.",
    "mouse_sensitivity": "Scale mouse camera look speed relative to your input configuration.",
    "prompts": "Choose whether on-screen button prompts switch automatically between keyboard/mouse and controller input, or stay locked to one device.",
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
        self.active_tab = 0
        self.subpage = None
        self.action = ""
        self.capture = None
        self.selection = 0
        self._keybind_selection = 0

    def display(self):
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(self.kit / "display.ini", encoding="utf-8-sig")
        return cfg

    def setting(self, key):
        if key in DISPLAY:
            label, choices = DISPLAY[key]
            value = self.display().get("display", key, fallback="windowed" if key == "mode" else "desktop")
            return label, choices, value, True, False
        option = OPTIONS[key]
        value = pc_settings.load(self.kit)[option.section, key]
        restart = False if key in LIVE_CHANNEL else (not pc_settings.is_live(option) or key == "frame_limit")
        modified = value != option.default
        return option.label, option.choices, value, restart, modified

    def change(self, key, new):
        _, choices, value, _, _ = self.setting(key)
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

    def _description(self, key, restart):
        base = DESCRIPTIONS.get(key, "")
        note = "Takes effect after restarting the game." if restart else "Applies immediately."
        return f"{base}\n\n{note}" if base else note

    def view(self):
        """Return (header_title, tab_names, active_tab, rows) where each row is (label, value, kind, flags, slider_permille, description, token)."""
        tab_names = [spec[0] for spec in TAB_SPECS]
        if self.capture:
            action_label = ACTIONS[self.action]
            mode_text = "replace existing bindings" if self.capture == "replace" else "add an alternate binding"
            desc = (f"Press any keyboard key or mouse button to {mode_text} for {action_label}.\n\n"
                    "Press Escape or select Cancel to keep current bindings.")
            return ("PRESS A KEY OR MOUSE BUTTON", tab_names, self.active_tab, [
                ("Cancel", "", KIND_ACTION, 0, 0, desc, "back"),
            ])
        if self.subpage == "binding":
            action_label = ACTIONS[self.action]
            bound = controls_dialog.read(self.controls).get(self.action, [])
            bound_text = controls_dialog.shown(bound)
            return (f"PC SETTINGS - {action_label.upper()}", tab_names, self.active_tab, [
                ("Change binding", bound_text, KIND_ACTION, 0, 0,
                 f"Replace all current bindings for {action_label}. Current: {bound_text}.\n\nApplies immediately.", "replace"),
                ("Add alternate binding", "", KIND_ACTION, 0, 0,
                 f"Add a secondary keyboard key or mouse button without removing {bound_text}.\n\nApplies immediately.", "append"),
                ("Clear bindings", "", KIND_ACTION, 0, 0,
                 f"Remove all keyboard and mouse bindings assigned to {action_label}.\n\nApplies immediately.", "clear"),
                ("Back", "", KIND_ACTION, 0, 0, "Return to the Key Bindings list.", "back"),
            ])
        _, _, keys = TAB_SPECS[self.active_tab]
        if keys is None:
            bindings = controls_dialog.read(self.controls)
            rows = []
            for action_key, action_label in controls_dialog.ACTIONS:
                bound_text = controls_dialog.shown(bindings.get(action_key, []))
                rows.append((
                    action_label,
                    bound_text,
                    KIND_ACTION,
                    0,
                    0,
                    f"Select to change, add an alternate binding, or clear bindings for {action_label}.\n\nCurrent: {bound_text}. Applies immediately.",
                    action_key,
                ))
            return ("PC SETTINGS", tab_names, self.active_tab, rows)
        rows = []
        for key in keys:
            name, choices, value, restart, modified = self.setting(key)
            flags = (FLAG_MODIFIED if modified else 0) | (FLAG_RESTART if restart else 0)
            if key in SLIDERS:
                option_keys = list(choices)
                idx = option_keys.index(value) if value in option_keys else 0
                permille = round(idx * 10000 / max(1, len(option_keys) - 1))
                value_text = "Default" if value == "default" else choices.get(value, value)
                entry_kind = KIND_SLIDER
            else:
                permille = 0
                value_text = choices.get(value, value)
                entry_kind = KIND_ENUM
            rows.append((
                name,
                value_text,
                entry_kind,
                flags,
                permille,
                self._description(key, restart),
                key,
            ))
        return ("PC SETTINGS", tab_names, self.active_tab, rows)

    def back(self):
        if self.capture:
            self.capture = None
            return 1
        if self.subpage == "binding":
            self.subpage = None
            self.selection = self._keybind_selection
            return 1
        return 0

    def command(self, kind, row, arg):
        if kind == 6:  # Open
            self.active_tab = 0
            self.subpage = None
            self.capture = None
            self.selection = 0
            self._keybind_selection = 0
            return 1
        if kind == 5:  # Tab
            if 0 <= row < len(TAB_SPECS):
                self.active_tab = row
                self.subpage = None
                self.capture = None
                self.selection = 0
            return 1
        if kind == 2:  # Back
            return self.back()
        if self.capture and kind in (3, 4):
            source = (controls_dialog.EXTENDED if arg & 256 else controls_dialog.PLAIN).get(arg & 255) if kind == 3 else None
            if kind == 3 and source:
                source = "KEY:" + source
            if kind == 4:
                source = {1: "MOUSE:Left", 2: "MOUSE:Right", 3: "MOUSE:Middle", 4: "MOUSE:X1", 5: "MOUSE:X2"}.get(arg)
            if source:
                sources = controls_dialog.read(self.controls).get(self.action, []) if self.capture == "append" else []
                controls_dialog.write(self.controls, self.action, list(dict.fromkeys([*sources, source])))
                self.capture = None
            return 2 if self.capture else 1
        _, _, _, entries = self.view()
        if not (0 <= row < len(entries)):
            return 2 if self.capture else 1
        entry_kind, token = entries[row][2], entries[row][6]
        if kind == 7:  # SetSlider
            if entry_kind == KIND_SLIDER:
                self.selection = row
                _, choices, _, _, _ = self.setting(token)
                keys = list(choices)
                if keys:
                    clamped = max(0, min(10000, arg))
                    idx = max(0, min(len(keys) - 1, round(clamped * (len(keys) - 1) / 10000)))
                    self.change(token, keys[idx])
            return 2 if self.capture else 1
        if kind != 1:
            return 2 if self.capture else 1
        self.selection = row
        if token == "back":
            return self.back()
        if self.subpage == "binding":
            if token == "clear":
                controls_dialog.write(self.controls, self.action, [])
            else:
                self.capture = token
                self.selection = 0
        elif entry_kind == KIND_ACTION:
            self._keybind_selection = row
            self.action = token
            self.subpage = "binding"
            self.selection = 0
        elif entry_kind == KIND_SLIDER:
            if arg != 0:
                _, choices, value, _, _ = self.setting(token)
                keys = list(choices)
                if keys:
                    idx = keys.index(value) if value in keys else 0
                    next_idx = max(0, min(len(keys) - 1, idx + (-1 if arg < 0 else 1)))
                    self.change(token, keys[next_idx])
        else:
            _, choices, value, _, _ = self.setting(token)
            keys = list(choices)
            if keys:
                delta = -1 if arg < 0 else 1
                idx = keys.index(value) if value in keys else 0
                self.change(token, keys[(idx + delta) % len(keys)])
        return 2 if self.capture else 1


def create_channel():
    name = "Local\\SarosPCMenu-" + uuid.uuid4().hex
    return name, mmap.mmap(-1, BYTES, tagname=name)


def _encode_utf16(text, units):
    data = text.encode("utf-16-le")[:2 * (units - 1)]
    return data.ljust(units * 2, b"\0")


def watch(kit, play, stop, size, channel):
    menu = Menu(kit, play, size)
    handled = 0
    while not stop.wait(.012):
        sequence, kind, row, arg = struct.unpack_from("<4i", channel)
        if sequence == handled:
            continue
        error_title = None
        try:
            state = menu.command(kind, row, arg)
            header_title, tab_names, active_tab, rows = menu.view() if state else ("", [], 0, [])
        except (ValueError, OSError, configparser.Error) as error:
            print(f"PC settings: {error}", flush=True)
            state = 1
            header_title, tab_names, active_tab, rows = menu.view()
            error_title = f"Could not apply setting: {error}"
        loaded = pc_settings.load(kit)
        fov_val = loaded["graphics", "fov"]
        live_fov = 0 if fov_val == "default" else int(fov_val)
        live_prompt_mode = PROMPT_MODES.get(loaded["input", "prompts"], 0)
        if state:
            if error_title:
                header_title = "COULD NOT APPLY SETTING"
            rows = rows[:ROWS]
            channel[HEADER_TITLE_OFFSET:TAB_NAMES_OFFSET] = _encode_utf16(header_title, TITLE_UNITS)
            for t in range(TABS):
                t_off = TAB_NAMES_OFFSET + t * TAB_UNITS * 2
                channel[t_off:t_off + TAB_UNITS * 2] = _encode_utf16(tab_names[t] if t < len(tab_names) else "", TAB_UNITS)
            for i, (label, value, entry_kind, flags, permille, desc, _) in enumerate(rows):
                if error_title:
                    desc = error_title
                r_off = ROWS_OFFSET + i * ROW_BYTES
                ROW_HEADER.pack_into(channel, r_off, entry_kind, flags, permille)
                l_off = r_off + ROW_HEADER.size
                v_off = l_off + LABEL_UNITS * 2
                d_off = v_off + VALUE_UNITS * 2
                channel[l_off:v_off] = _encode_utf16(label, LABEL_UNITS)
                channel[v_off:d_off] = _encode_utf16(value, VALUE_UNITS)
                channel[d_off:d_off + DESC_UNITS * 2] = _encode_utf16(desc, DESC_UNITS)
            sel = max(0, min(menu.selection, len(rows) - 1)) if rows else 0
            struct.pack_into("<7i", channel, 20, len(rows), state, sel, len(tab_names), active_tab, live_fov, live_prompt_mode)
        else:
            struct.pack_into("<7i", channel, 20, 0, 0, 0, 0, 0, live_fov, live_prompt_mode)
        # Publish last. The game holds off sending another command until it consumes this response.
        struct.pack_into("<i", channel, 16, sequence)
        handled = sequence
