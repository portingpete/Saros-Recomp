"""The keyboard and mouse bindings window.

Bindings live in the installation's anyps5-input.ini as lines "Action = KEY:Name" or "Action = MOUSE:Button"; an
action may have several lines. This window lists the actions of the game, takes a new key or mouse button by having
it pressed, and rewrites only the lines of the changed action, so comments and everything else in the file stay.
Every change is written at once. A running game started by the launcher watches the file (ANYPS5_INPUT_WATCH=1)
and takes a change over within about a second.
"""
import array
import re
import time
from pathlib import Path

from drop_in.pc_settings import atomic_input

import win32con as c
import win32gui as gui

ACTIONS = [
    ("LeftStickUp", "Move forward"), ("LeftStickDown", "Move back"), ("LeftStickLeft", "Move left"),
    ("LeftStickRight", "Move right"), ("StickModifier", "Stick modifier (hold)"),
    ("R2", "Fire (R2)"), ("R1", "Shield / melee (R1)"), ("L2", "Power weapon (L2)"),
    ("Cross", "Jump / confirm (Cross)"), ("Circle", "Back (Circle)"), ("Triangle", "Interact (Triangle)"),
    ("Square", "Secondary interact (Square)"), ("L1", "Dash / sprint (L1)"), ("R3", "Reload (R3)"),
    ("L3", "L3 (with R3: overdrive)"), ("Down", "Scan (D-pad down)"), ("Up", "D-pad up"), ("Left", "D-pad left"),
    ("Right", "D-pad right"), ("TouchRight", "Touchpad, right side"), ("TouchLeft", "Touchpad, left side"),
    ("Options", "Pause menu (Options)"), ("RightStickUp", "Aim up"), ("RightStickDown", "Aim down"),
    ("RightStickLeft", "Aim left"), ("RightStickRight", "Aim right"),
    ("ToggleMouse", "Switch mouse between aiming and menus"),
]
PLAIN = {0x0e: "Backspace", 0x0f: "Tab", 0x1c: "Return", 0x1d: "Left Ctrl", 0x2a: "Left Shift", 0x36: "Right Shift",
         0x37: "Keypad *", 0x38: "Left Alt", 0x39: "Space", 0x3a: "CapsLock", 0x4a: "Keypad -", 0x4e: "Keypad +",
         0x0c: "-", 0x0d: "=", 0x1a: "[", 0x1b: "]", 0x27: ";", 0x28: "'", 0x29: "`", 0x2b: "\\", 0x33: ",", 0x34: ".",
         0x35: "/", 0x47: "Keypad 7", 0x48: "Keypad 8", 0x49: "Keypad 9", 0x4b: "Keypad 4", 0x4c: "Keypad 5",
         0x4d: "Keypad 6", 0x4f: "Keypad 1", 0x50: "Keypad 2", 0x51: "Keypad 3", 0x52: "Keypad 0", 0x53: "Keypad ."}
PLAIN.update({0x02 + i: key for i, key in enumerate("1234567890")})
PLAIN.update({0x10 + i: key for i, key in enumerate("QWERTYUIOP")})
PLAIN.update({0x1e + i: key for i, key in enumerate("ASDFGHJKL")})
PLAIN.update({0x2c + i: key for i, key in enumerate("ZXCVBNM")})
EXTENDED = {0x1c: "Keypad Enter", 0x1d: "Right Ctrl", 0x35: "Keypad /", 0x38: "Right Alt", 0x47: "Home", 0x48: "Up",
            0x49: "PageUp", 0x4b: "Left", 0x4d: "Right", 0x4f: "End", 0x50: "Down", 0x51: "PageDown", 0x52: "Insert",
            0x53: "Delete"}
LIST, CHANGE, ADD, CLEAR, RESET = 300, 301, 302, 303, 304
CLASS = "SarosKeyCapture"
XBUTTONDOWN = 0x020b
LINE = re.compile(r"^[ \t]*([A-Za-z0-9]+)[ \t]*=[ \t]*(.*?)[ \t]*$")
pending = {}


def read(path):
    """Action name -> the sources bound to it, in file order."""
    bound = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        match = LINE.match(line)
        if match and ":" in match.group(2):
            bound.setdefault(match.group(1), []).append(match.group(2))
    return bound


def write(path, action, sources):
    """Replace the lines of one action by one line per source, where its first line was (else at the end)."""
    path = Path(path)
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    out, placed = [], False
    for line in text.splitlines():
        match = LINE.match(line)
        if match and match.group(1) == action and ":" in match.group(2):
            if not placed:
                out.extend(f"{action} = {source}" for source in sources)
                placed = True
            continue
        out.append(line)
    if not placed:
        out.extend(f"{action} = {source}" for source in sources)
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    atomic_input(path, (newline.join(out) + newline).encode(encoding))


def shown(sources):
    names = [("Mouse " + s[6:]) if s.upper().startswith("MOUSE:") else s[4:] if s.upper().startswith("KEY:") else s
             for s in sources]
    return ", ".join(names) or "(none)"


def source_of(message, wparam, lparam):
    """The binding a window message stands for, "" for the cancelling Esc, None for a key that cannot be bound."""
    if message in (c.WM_KEYDOWN, c.WM_SYSKEYDOWN):
        scan, extended = (lparam >> 16) & 0xff, bool(lparam & (1 << 24))
        if scan == 0x01 and not extended:
            return ""
        name = (EXTENDED if extended else PLAIN).get(scan)
        return "KEY:" + name if name else None
    if message == XBUTTONDOWN:
        return "MOUSE:X%d" % ((wparam >> 16) & 0xffff)
    return {c.WM_LBUTTONDOWN: "MOUSE:Left", c.WM_RBUTTONDOWN: "MOUSE:Right", c.WM_MBUTTONDOWN: "MOUSE:Middle"}.get(message)


def taken(hwnd, message, wparam, lparam):
    source = source_of(message, wparam, lparam)
    if source is not None:
        pending["source"] = source
    return 1 if message == XBUTTONDOWN else 0


def capture(parent, label):
    """Ask for a key or mouse button in a small window; the binding, or None when Esc was pressed."""
    instance = gui.GetModuleHandle(None)
    if not pending.get("class"):
        window = gui.WNDCLASS()
        window.hInstance, window.lpszClassName = instance, CLASS
        window.hbrBackground, window.hCursor = c.COLOR_BTNFACE + 1, gui.LoadCursor(0, c.IDC_ARROW)
        window.lpfnWndProc = {message: taken for message in (c.WM_KEYDOWN, c.WM_SYSKEYDOWN, c.WM_LBUTTONDOWN,
                                                             c.WM_RBUTTONDOWN, c.WM_MBUTTONDOWN, XBUTTONDOWN)}
        window.lpfnWndProc[c.WM_SYSCHAR] = lambda *_: 0
        gui.RegisterClass(window)
        pending["class"] = True
    pending.pop("source", None)
    left, top, right, bottom = gui.GetWindowRect(parent)
    width, height = 380, 150
    hwnd = gui.CreateWindowEx(c.WS_EX_TOPMOST | c.WS_EX_DLGMODALFRAME, CLASS, "Saros controls",
                              c.WS_POPUP | c.WS_CAPTION, (left + right - width) // 2, (top + bottom - height) // 2,
                              width, height, parent, 0, instance, None)
    text = gui.CreateWindowEx(0, "STATIC", f"Press the key or mouse button for\n\n{label}\n\nEsc cancels. F1 to F12 are reserved.",
                              c.WS_CHILD | c.WS_VISIBLE | c.SS_CENTER, 10, 14, width - 26, height - 60, hwnd, 0, instance, None)
    gui.SendMessage(text, c.WM_SETFONT, gui.SendMessage(parent, c.WM_GETFONT, 0, 0), 1)
    pending["window"] = hwnd
    gui.EnableWindow(parent, False)
    gui.ShowWindow(hwnd, c.SW_SHOW)
    try:
        gui.SetForegroundWindow(hwnd)
        gui.SetFocus(hwnd)
    except gui.error:
        pass
    try:
        while "source" not in pending and gui.IsWindow(hwnd):
            if gui.PumpWaitingMessages():
                break
            time.sleep(0.01)
    finally:
        pending.pop("window", None)
        gui.EnableWindow(parent, True)
        if gui.IsWindow(hwnd):
            gui.DestroyWindow(hwnd)
        try:
            gui.SetForegroundWindow(parent)
        except gui.error:
            pass
    return pending.pop("source", None) or None


def template():
    style = c.WS_POPUP | c.WS_CAPTION | c.WS_SYSMENU | c.DS_SETFONT | c.DS_CENTER
    child = c.WS_CHILD | c.WS_VISIBLE
    tab = child | c.WS_TABSTOP
    listing = tab | c.WS_VSCROLL | c.WS_BORDER | c.LBS_NOTIFY | c.LBS_USETABSTOPS | c.LBS_NOINTEGRALHEIGHT
    return [["Saros controls", (0, 0, 330, 262), style, 0, (9, "Segoe UI")],
            ["LISTBOX", "", LIST, (10, 10, 240, 216), listing],
            ["BUTTON", "&Change…", CHANGE, (258, 10, 62, 17), tab | c.BS_DEFPUSHBUTTON],
            ["BUTTON", "&Add another…", ADD, (258, 31, 62, 17), tab],
            ["BUTTON", "C&lear", CLEAR, (258, 52, 62, 17), tab],
            ["BUTTON", "&Reset all…", RESET, (258, 84, 62, 17), tab],
            ["BUTTON", "Close", c.IDCANCEL, (258, 209, 62, 17), tab],
            ["STATIC", "Bindings update during play. Button icons use the first binding and update at the next launch.",
             -1, (10, 232, 310, 22), child]]


def edit(parent, path, defaults, after_reset=None, on_top=False):
    """The bindings window for the input file at path; defaults is the file Reset copies from.

    after_reset(path) is called after a reset, for lines other settings own (mouse sensitivity)."""
    path = Path(path)

    def fill(hwnd, keep=0):
        bound = read(path)
        control = gui.GetDlgItem(hwnd, LIST)
        gui.SendMessage(control, c.LB_RESETCONTENT, 0, 0)
        for action, label in ACTIONS:
            gui.SendMessage(control, c.LB_ADDSTRING, 0, f"{label}\t{shown(bound.get(action, []))}")
        gui.SendMessage(control, c.LB_SETCURSEL, keep, 0)

    def initialize(hwnd, *_):
        gui.SendMessage(gui.GetDlgItem(hwnd, LIST), c.LB_SETTABSTOPS, 1, array.array("i", [128]))
        fill(hwnd)
        if on_top:
            gui.SetWindowPos(hwnd, c.HWND_TOPMOST, 0, 0, 0, 0, c.SWP_NOSIZE | c.SWP_NOMOVE)
            try:
                gui.SetForegroundWindow(hwnd)
            except gui.error:
                pass
        return 1

    def bind(hwnd, index, add):
        action, label = ACTIONS[index]
        source = capture(hwnd, label)
        if not source:
            return
        bound = read(path)
        others = [other for name, other in ACTIONS if name != action and source in bound.get(name, [])]
        if others and gui.MessageBox(hwnd, f"{shown([source])} is already used for: {', '.join(others)}.\n\nUse it for both?",
                                     "Saros controls", c.MB_YESNO | c.MB_ICONQUESTION) != c.IDYES:
            return
        current = bound.get(action, [])
        write(path, action, current + [source] if add and source not in current else current if add else [source])

    def command(hwnd, msg, wparam, lparam):
        cid, event = wparam & 0xffff, wparam >> 16
        index = gui.SendMessage(gui.GetDlgItem(hwnd, LIST), c.LB_GETCURSEL, 0, 0)
        try:
            if cid == c.IDCANCEL:
                gui.EndDialog(hwnd, 0)
            elif cid in (CHANGE, ADD) or (cid == LIST and event == c.LBN_DBLCLK):
                bind(hwnd, index, cid == ADD)
                fill(hwnd, index)
            elif cid == CLEAR:
                write(path, ACTIONS[index][0], [])
                fill(hwnd, index)
            elif cid == RESET and gui.MessageBox(hwnd, "Put every binding back to the kit's defaults?", "Saros controls",
                                                 c.MB_YESNO | c.MB_ICONQUESTION) == c.IDYES:
                atomic_input(path, Path(defaults).read_bytes())
                if after_reset:
                    after_reset(path)
                fill(hwnd, index)
        except (OSError, ValueError, gui.error) as error:
            gui.MessageBox(hwnd, str(error), "Saros controls", c.MB_OK | c.MB_ICONWARNING)
        return 1

    callbacks = {c.WM_INITDIALOG: initialize, c.WM_COMMAND: command, c.WM_CLOSE: lambda hwnd, *_: gui.EndDialog(hwnd, 0)}
    gui.DialogBoxIndirect(gui.GetModuleHandle(None), template(), parent, callbacks)
