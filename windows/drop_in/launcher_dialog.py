"""Native Windows controls for selecting a game, gameplay profile and launch action."""
import configparser
import io
import shutil
from pathlib import Path

import win32con as c
import win32gui as gui

from drop_in import controls_dialog, pc_display, pc_settings


GAME, FOLDER, ARCHIVE, WORKSPACE, INSTALL_FOLDER, LINK = range(101, 107)
PRESET, PROFILE, DISPLAY, AIM, DESCRIPTION = range(110, 115)
PREPARE, VERIFY, SETTINGS, QUIT, CONTROLS = 120, 121, 122, 123, 124
GRAPHICS_PAGE, SYSTEM_PAGE = 125, 126
LABEL = 500
OPTION = 200
QUIT_GAME = 2
PRESETS = {"desktop": "Desktop resolution", **{key: f"{w} × {h}" for key, (w, h) in pc_display.PRESETS.items()}}
PROFILES = {"performance": "Performance", "fast": "Fast", "reduced-detail": "Fast · reduced detail",
            "classic": "Classic"}
DESCRIPTIONS = {
    "performance": "Native resolution with FXAA and standard detail.",
    "fast": "Skips redundant render-target refreshes at the same detail settings.",
    "reduced-detail": "Uses coarser geometry and lower scene detail for higher frame rates.",
    "classic": "Uses the original drop-in renderer and gameplay settings.",
}
MODES = {"windowed": "Windowed", "borderless": "Borderless (desktop resolution)", "exclusive": "Exclusive fullscreen"}
INPUTS = {"mouse": "Mouse and keyboard", "controller": "Controller"}


def dialog_template():
    style = c.WS_POPUP | c.WS_CAPTION | c.WS_SYSMENU | c.DS_SETFONT | c.DS_CENTER
    child = c.WS_CHILD | c.WS_VISIBLE
    tab = child | c.WS_TABSTOP
    edit = tab | c.WS_BORDER | c.ES_AUTOHSCROLL
    combo = tab | c.CBS_DROPDOWNLIST | c.WS_VSCROLL
    return [
        ["Play Saros", (0, 0, 350, 235), style, 0, (9, "Segoe UI")],
        ["STATIC", "&Game folder or archive", -1, (12, 10, 300, 10), child],
        ["EDIT", "", GAME, (12, 24, 222, 14), edit],
        ["BUTTON", "Folder…", FOLDER, (239, 23, 46, 16), tab],
        ["BUTTON", "File…", ARCHIVE, (290, 23, 48, 16), tab],
        ["STATIC", "&Installation and saves", -1, (12, 47, 300, 10), child],
        ["EDIT", "", WORKSPACE, (12, 61, 273, 14), edit],
        ["BUTTON", "Browse…", INSTALL_FOLDER, (290, 60, 48, 16), tab],
        ["BUTTON", "Link game files across drives", LINK, (12, 81, 240, 13), tab | c.BS_AUTOCHECKBOX],
        ["STATIC", "&Resolution", -1, (12, 103, 149, 10), child],
        ["COMBOBOX", "", PRESET, (12, 116, 154, 80), combo],
        ["STATIC", "Gameplay &profile", -1, (179, 103, 157, 10), child],
        ["COMBOBOX", "", PROFILE, (179, 116, 159, 90), combo],
        ["STATIC", "", DESCRIPTION, (12, 136, 326, 22), child],
        ["STATIC", "&Display mode", -1, (12, 162, 152, 10), child],
        ["COMBOBOX", "", DISPLAY, (12, 175, 154, 70), combo],
        ["STATIC", "Camera &input", -1, (179, 162, 157, 10), child],
        ["COMBOBOX", "", AIM, (179, 175, 159, 70), combo],
        ["BUTTON", "Prepare files", PREPARE, (12, 207, 67, 17), tab],
        ["BUTTON", "Verify / repair", VERIFY, (85, 207, 72, 17), tab],
        ["BUTTON", "&Settings…", SETTINGS, (163, 207, 55, 17), tab],
        ["BUTTON", "Cancel", c.IDCANCEL, (224, 207, 52, 17), tab],
        ["BUTTON", "&Play", c.IDOK, (282, 207, 56, 17), tab | c.BS_DEFPUSHBUTTON],
    ]


def settings_template(in_game=False, live=True):
    style = c.WS_POPUP | c.WS_CAPTION | c.WS_SYSMENU | c.DS_SETFONT | c.DS_CENTER
    child = c.WS_CHILD | c.WS_VISIBLE
    tab = child | c.WS_TABSTOP
    combo = tab | c.CBS_DROPDOWNLIST | c.WS_VSCROLL
    count_graphics = sum(option.section == "graphics" for option in pc_settings.OPTIONS)
    rows = (max(count_graphics, len(pc_settings.OPTIONS) - count_graphics + 2 * int(in_game)) + 1) // 2
    height = 38 + rows * 27 + 62
    items = [["Saros settings", (0, 0, 350, height), style, 0, (9, "Segoe UI")]]
    page_button = tab | c.BS_RADIOBUTTON | c.BS_PUSHLIKE
    items += [["BUTTON", "&Display and input", SYSTEM_PAGE, (12, 9, 100, 17), page_button],
              ["BUTTON", "&Graphics", GRAPHICS_PAGE, (116, 9, 75, 17), page_button]]
    positions = {True: 0, False: 0}

    def field(graphics, cid, label):
        i = positions[graphics]
        positions[graphics] += 1
        x = 12 + (i % 2) * 167
        y = 37 + (i // 2) * 27
        items.append(["STATIC", label, LABEL + cid, (x, y, 159, 10), child])
        items.append(["COMBOBOX", "", cid, (x, y + 11, 159, 90), combo])

    if in_game:
        field(False, PRESET, "Resolution *")
        field(False, DISPLAY, "Display mode *")
    for index, option in enumerate(pc_settings.OPTIONS):
        later = in_game and (not live or not pc_settings.is_live(option) or option.key == "frame_limit")
        field(option.section == "graphics", OPTION + index, option.label + (" *" if later else ""))
    note = ("* applies at next launch. Set master, music, effects and dialogue levels under Pause > Settings > Audio."
            if in_game else "F2 opens PC settings in game. Master, music, effects and dialogue levels are under Pause > Settings > Audio.")
    items.append(["STATIC", note, -1, (12, height - 55, 326, 26), child])
    if in_game:
        items.append(["BUTTON", "&Quit game", QUIT, (12, height - 24, 60, 17), tab])
    items.append(["BUTTON", "Co&ntrols…", CONTROLS, (78 if in_game else 12, height - 24, 60, 17), tab])
    items.append(["BUTTON", "Cancel", c.IDCANCEL, (224, height - 24, 52, 17), tab])
    items.append(["BUTTON", "OK", c.IDOK, (282, height - 24, 56, 17), tab | c.BS_DEFPUSHBUTTON])
    return items


def edit_settings(parent, kit, game=None, controls=None, live=True):
    """The settings window: one list per option of pc_settings; OK writes settings.ini.

    game: the window of the running game; the settings window is then shown over it, on top, with a Quit button.
    controls: the installation's input file, for the Controls button (greyed while there is no installation).
    Returns 1 after OK, QUIT_GAME after the Quit button, else 0."""
    values = pc_settings.load(kit)
    activate = c.WM_APP + 1

    display = configparser.ConfigParser(interpolation=None)
    display_path = kit / "display.ini"
    if game:
        display.read(display_path, encoding="utf-8-sig")
    saved_mode = display.get("display", "mode", fallback="windowed")
    saved_preset = display.get("display", "preset", fallback="1440p120")

    def show_page(hwnd, graphics):
        for cid, selected in ((GRAPHICS_PAGE, graphics), (SYSTEM_PAGE, not graphics)):
            gui.SendMessage(gui.GetDlgItem(hwnd, cid), c.BM_SETCHECK, int(selected), 0)
        fields = [(OPTION + index, option.section == "graphics") for index, option in enumerate(pc_settings.OPTIONS)]
        if game:
            fields += [(PRESET, False), (DISPLAY, False)]
        for cid, on_graphics in fields:
            state = c.SW_SHOW if graphics == on_graphics else c.SW_HIDE
            gui.ShowWindow(gui.GetDlgItem(hwnd, cid), state)
            gui.ShowWindow(gui.GetDlgItem(hwnd, LABEL + cid), state)

    def update_resolution(hwnd):
        mode = gui.SendMessage(gui.GetDlgItem(hwnd, DISPLAY), c.CB_GETCURSEL, 0, 0)
        gui.EnableWindow(gui.GetDlgItem(hwnd, PRESET), list(MODES)[mode] != "borderless")

    def initialize(hwnd, *_):
        for index, option in enumerate(pc_settings.OPTIONS):
            control = gui.GetDlgItem(hwnd, OPTION + index)
            for label in option.choices.values():
                gui.SendMessage(control, c.CB_ADDSTRING, 0, label)
            gui.SendMessage(control, c.CB_SETCURSEL, list(option.choices).index(values[option.section, option.key]), 0)
        gui.EnableWindow(gui.GetDlgItem(hwnd, CONTROLS), bool(controls and Path(controls).parent.is_dir()))
        if game:
            for cid, choices, current in ((PRESET, PRESETS, saved_preset), (DISPLAY, MODES, saved_mode)):
                control = gui.GetDlgItem(hwnd, cid)
                for label in choices.values():
                    gui.SendMessage(control, c.CB_ADDSTRING, 0, label)
                gui.SendMessage(control, c.CB_SETCURSEL, list(choices).index(current) if current in choices else 0, 0)
            update_resolution(hwnd)
            try:
                left, top, right, bottom = gui.GetWindowRect(game)
                mine = gui.GetWindowRect(hwnd)
                gui.SetWindowPos(hwnd, c.HWND_TOPMOST, (left + right - mine[2] + mine[0]) // 2,
                                 (top + bottom - mine[3] + mine[1]) // 2, 0, 0, c.SWP_NOSIZE)
                gui.PostMessage(hwnd, activate, 0, 0)
            except gui.error:
                pass
        show_page(hwnd, False)
        return 1

    def command(hwnd, msg, wparam, lparam):
        cid = wparam & 0xffff
        if cid == c.IDCANCEL:
            gui.EndDialog(hwnd, 0)
        elif cid in (GRAPHICS_PAGE, SYSTEM_PAGE):
            show_page(hwnd, cid == GRAPHICS_PAGE)
        elif cid == DISPLAY and game and wparam >> 16 == c.CBN_SELCHANGE:
            update_resolution(hwnd)
        elif cid == QUIT and game:
            gui.EndDialog(hwnd, QUIT_GAME)
        elif cid == CONTROLS:
            try:
                defaults = Path(__file__).with_name("controls.ini")
                Path(controls).parent.mkdir(parents=True, exist_ok=True)
                if not Path(controls).exists():
                    shutil.copyfile(defaults, controls)
                controls_dialog.edit(hwnd, controls, defaults, lambda path: pc_settings.write_input(path, pc_settings.load(kit)),
                                     on_top=bool(game))
            except (OSError, ValueError, gui.error) as error:
                gui.MessageBox(hwnd, str(error), "Saros settings", c.MB_OK | c.MB_ICONWARNING)
        elif cid == c.IDOK:
            try:
                for index, option in enumerate(pc_settings.OPTIONS):
                    chosen = gui.SendMessage(gui.GetDlgItem(hwnd, OPTION + index), c.CB_GETCURSEL, 0, 0)
                    values[option.section, option.key] = list(option.choices)[chosen]
                if game:
                    mode = list(MODES)[gui.SendMessage(gui.GetDlgItem(hwnd, DISPLAY), c.CB_GETCURSEL, 0, 0)]
                    preset = list(PRESETS)[gui.SendMessage(gui.GetDlgItem(hwnd, PRESET), c.CB_GETCURSEL, 0, 0)]
                    if (mode, preset) != (saved_mode, saved_preset):
                        display.read(display_path, encoding="utf-8-sig")
                        if not display.has_section("display"):
                            display.add_section("display")
                        display["display"].update({"mode": mode, "preset": preset})
                        output = io.StringIO()
                        display.write(output)
                        pc_settings.atomic_input(display_path, output.getvalue().encode("utf-8"))
                pc_settings.save(kit, values)
                gui.EndDialog(hwnd, 1)
            except (OSError, ValueError, gui.error) as error:
                gui.MessageBox(hwnd, str(error), "Saros settings", c.MB_OK | c.MB_ICONWARNING)
        return 1

    def foreground(hwnd, *_):
        try:
            gui.SetForegroundWindow(hwnd)
        except gui.error:
            pass
        return 0

    callbacks = {activate: foreground, c.WM_INITDIALOG: initialize, c.WM_COMMAND: command,
                 c.WM_CLOSE: lambda hwnd, *_: gui.EndDialog(hwnd, 0)}
    return gui.DialogBoxIndirect(gui.GetModuleHandle(None), settings_template(bool(game), live), parent, callbacks)


def choose(args, kit, discover, browse, read_json, save_config):
    config = configparser.ConfigParser(interpolation=None)
    config.read(kit / "display.ini", encoding="utf-8-sig")
    manifest = kit / "runtime/manifest.json"
    has_performance = manifest.is_file() and bool(read_json(manifest).get("performance_renderer_sha256"))
    default_workspace = kit / "Saros Windows"
    initial_game = args.game_option or args.game or discover(None, prompt=False)
    active = {}

    def items(hwnd, cid, options, preferred):
        control = gui.GetDlgItem(hwnd, cid)
        gui.SendMessage(control, c.CB_RESETCONTENT, 0, 0)
        active[cid] = list(options)
        for label in options.values():
            gui.SendMessage(control, c.CB_ADDSTRING, 0, label)
        index = active[cid].index(preferred) if preferred in options else 0
        gui.SendMessage(control, c.CB_SETCURSEL, index, 0)

    def selected(hwnd, cid):
        return active[cid][gui.SendMessage(gui.GetDlgItem(hwnd, cid), c.CB_GETCURSEL, 0, 0)]

    def profiles(hwnd, preferred):
        available = PROFILES if has_performance and pc_display.display_size(selected(hwnd, PRESET), "windowed") != (1280, 720) else {"classic": "Classic"}
        items(hwnd, PROFILE, available, preferred)
        gui.EnableWindow(gui.GetDlgItem(hwnd, PROFILE), len(available) > 1)
        gui.SetDlgItemText(hwnd, DESCRIPTION, DESCRIPTIONS[selected(hwnd, PROFILE)])

    def initialize(hwnd, *_):
        gui.SetDlgItemText(hwnd, GAME, str(initial_game or ""))
        workspace = args.workspace or config.get("installation", "workspace", fallback="") or default_workspace
        gui.SetDlgItemText(hwnd, WORKSPACE, str(workspace))
        linked = args.in_place or config.getboolean("installation", "in_place", fallback=False)
        gui.SendMessage(gui.GetDlgItem(hwnd, LINK), c.BM_SETCHECK, int(linked), 0)
        items(hwnd, PRESET, PRESETS, args.preset or config.get("display", "preset", fallback="1440p120"))
        profiles(hwnd, args.profile or config.get("display", "profile", fallback="auto"))
        items(hwnd, DISPLAY, MODES, args.display or config.get("display", "mode", fallback="windowed"))
        items(hwnd, AIM, INPUTS, args.aim or config.get("input", "aim", fallback="mouse"))
        if selected(hwnd, DISPLAY) == "borderless":
            items(hwnd, PRESET, PRESETS, "desktop")
            profiles(hwnd, selected(hwnd, PROFILE))
            gui.EnableWindow(gui.GetDlgItem(hwnd, PRESET), False)
        return 1

    def command(hwnd, msg, wparam, lparam):
        cid, event = wparam & 0xffff, wparam >> 16
        try:
            if cid == c.IDCANCEL:
                gui.EndDialog(hwnd, 0)
            elif cid == SETTINGS:
                workspace = gui.GetDlgItemText(hwnd, WORKSPACE).strip().strip('"')
                edit_settings(hwnd, kit, controls=Path(workspace or default_workspace) / "play" / "anyps5-input.ini")
            elif cid in (FOLDER, INSTALL_FOLDER):
                title = "Select the folder containing eboot.bin" if cid == FOLDER else "Select the installation folder"
                path = browse(hwnd, title)
                if path:
                    gui.SetDlgItemText(hwnd, GAME if cid == FOLDER else WORKSPACE, str(path))
            elif cid == ARCHIVE:
                try:
                    path, _, _ = gui.GetOpenFileNameW(hwndOwner=hwnd, Title="Select Saros game files",
                        Filter="Saros game files\0*.zar;eboot.bin\0\0", Flags=c.OFN_FILEMUSTEXIST | c.OFN_NOCHANGEDIR)
                except gui.error as error:
                    if error.winerror != 0:
                        raise
                else:
                    gui.SetDlgItemText(hwnd, GAME, path)
            elif cid == DISPLAY and event == c.CBN_SELCHANGE:
                borderless = selected(hwnd, DISPLAY) == "borderless"
                gui.EnableWindow(gui.GetDlgItem(hwnd, PRESET), not borderless)
                if borderless:
                    items(hwnd, PRESET, PRESETS, "desktop")
                    profiles(hwnd, selected(hwnd, PROFILE))
            elif cid == PRESET and event == c.CBN_SELCHANGE:
                profiles(hwnd, selected(hwnd, PROFILE))
            elif cid == PROFILE and event == c.CBN_SELCHANGE:
                gui.SetDlgItemText(hwnd, DESCRIPTION, DESCRIPTIONS[selected(hwnd, PROFILE)])
            elif cid in (c.IDOK, PREPARE, VERIFY):
                game = gui.GetDlgItemText(hwnd, GAME).strip().strip('"')
                if not game:
                    raise ValueError("Choose your Saros game folder, eboot.bin or .zar archive.")
                args.game = discover(Path(game))
                args.game_option = None
                workspace = gui.GetDlgItemText(hwnd, WORKSPACE).strip().strip('"')
                args.workspace = Path(workspace).resolve() if workspace else default_workspace
                args.in_place = bool(gui.SendMessage(gui.GetDlgItem(hwnd, LINK), c.BM_GETCHECK, 0, 0))
                args.preset, args.profile = selected(hwnd, PRESET), selected(hwnd, PROFILE)
                args.display, args.aim = selected(hwnd, DISPLAY), selected(hwnd, AIM)
                args.prepare_only, args.check = cid == PREPARE, cid == VERIFY
                save_config(config, args, default_workspace)
                if args.workspace == default_workspace:
                    args.workspace = None
                gui.EndDialog(hwnd, 1)
        except (OSError, ValueError, gui.error) as error:
            gui.MessageBox(hwnd, str(error), "Play Saros", c.MB_OK | c.MB_ICONWARNING)
        return 1

    callbacks = {c.WM_INITDIALOG: initialize, c.WM_COMMAND: command,
                 c.WM_CLOSE: lambda hwnd, *_: gui.EndDialog(hwnd, 0)}
    return bool(gui.DialogBoxIndirect(gui.GetModuleHandle(None), dialog_template(), 0, callbacks))
