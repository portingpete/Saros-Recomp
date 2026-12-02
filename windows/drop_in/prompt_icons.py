"""Map controller characters to existing key and mouse glyphs in the player's GuestIcons font."""
import hashlib
import struct
import re
from html import escape

ENTRY = "Guest/Content/UI/Fonts/GuestIcons.ufont"
FONT_SHA = "0763d9e8727019c71fe374ebf842f8fb6c9ef8372ad57caea8cf6b02918b8a2f"
BUTTONS = {"Square": 0xE000, "Triangle": 0xE001, "Circle": 0xE002, "Cross": 0xE003,
           "L1": 0xE004, "L2": 0xE005, "R1": 0xE006, "R2": 0xE007,
           "Up": 0xE010, "Right": 0xE011, "Left": 0xE012, "Down": 0xE013,
           "TouchRight": 0xE018, "Options": 0xE019, "L3": 0xE020, "R3": 0xE021}
KEYS = {key: 0xE1AD + i for i, key in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
KEYS.update({key: 0xE1A3 + i for i, key in enumerate("1234567890")})
KEYS.update({f"Keypad {i}": 0xE212+i for i in range(10)})
KEYS.update(dict(zip(("Left Alt", "Right Alt", "'", "Down", "Left", "Right", "Up", "\\", "Backspace",
                      "CapsLock", "]", ",", "Left Ctrl", "Right Ctrl", "-", ".", "=", "/", "#", "`",
                      "Menu", ";", "Left Shift", "Right Shift", "Space", "Tab", "Windows", "[", "Return", "Escape"),
                     range(0xE1DF, 0xE1FD))))
KEYS.update(dict(zip(("Keypad .", "Keypad Enter", "NumLock", "Keypad -", "Keypad +", "Keypad /", "Keypad *",
                      "Delete", "End", "Home", "Insert", "PageDown", "PageUp"), range(0xE21C, 0xE229))))
MOUSE = {"Left": 0xE203, "Right": 0xE204, "Middle": 0xE205, "X1": 0xE20D, "X2": 0xE20E}


def bindings(text):
    result = {0xE008: 0xE208}
    for line in text.splitlines():
        action, _, source = line.partition("=")
        kind, _, name = source.strip().partition(":")
        glyph = (KEYS if kind == "KEY" else MOUSE if kind == "MOUSE" else {}).get(name.strip())
        if glyph and action.strip() in BUTTONS:
            result.setdefault(BUTTONS[action.strip()], glyph)
    for code in BUTTONS.values():
        result.setdefault(code, 0xE255)  # Empty keycap for an unbound action.
    return result


def checksum(data):
    padded = data + bytes(-len(data) % 4)
    return sum(x[0] for x in struct.iter_unpack(">I", padded)) & 0xffffffff


def remap(font, replacements):
    if hashlib.sha256(font).hexdigest() != FONT_SHA:
        raise ValueError("Unknown GuestIcons font")
    count = struct.unpack_from(">H", font, 4)[0]
    tables = {}
    for tag, _, offset, length in struct.iter_unpack(">4sIII", font[12:12 + 16*count]):
        tables[tag] = font[offset:offset + length]
    cmap = tables[b"cmap"]
    offset = struct.unpack_from(">I", cmap, 8)[0]
    size = struct.unpack_from(">H", cmap, offset + 6)[0] // 2
    ends = offset + 14
    starts = ends + size*2 + 2
    deltas = starts + size*2
    ranges = deltas + size*2
    def word(pos):
        return struct.unpack_from(">H", cmap, pos)[0]
    glyphs = {}
    for i in range(0, size*2, 2):
        start, end = word(starts+i), word(ends+i)
        for code in range(start, min(end+1, 0xffff)):
            delta, distance = word(deltas+i), word(ranges+i)
            raw = word(ranges+i+distance+2*(code-start)) if distance else code
            if raw:
                glyphs[code] = (raw + delta) & 0xffff
    mapped = {c: glyphs[replacements.get(c, c)] for c in glyphs}
    mapped[0xffff] = 0
    codes = sorted(mapped)
    n = len(codes)
    power = n.bit_length()-1
    words = [4, 16+8*n, 0, n*2, 2 << power, power, 2*n-(2 << power), *codes, 0, *codes,
             *((mapped[c]-c) & 0xffff for c in codes), *([0]*n)]
    tables[b"cmap"] = struct.pack(">HHHHIHHI", 0, 2, 0, 3, 20, 3, 1, 20) + struct.pack(f">{len(words)}H", *words)
    tables[b"head"] = tables[b"head"][:8] + bytes(4) + tables[b"head"][12:]
    header = bytearray(font[:12] + bytes(16*count))
    payload = bytearray()
    for i, (tag, data) in enumerate(tables.items()):
        offset = len(header)+len(payload)
        struct.pack_into(">4sIII", header, 12+16*i, tag, checksum(data), offset, len(data))
        if tag == b"head":
            adjustment = offset+8
        payload.extend(data + bytes(-len(data)%4))
    result = header + payload
    struct.pack_into(">I", result, adjustment, (0xb1b0afba-checksum(result)) & 0xffffffff)
    return bytes(result)



def move_keys(text):
    keys = {}
    for line in text.splitlines():
        action, _, source = line.partition("=")
        kind, _, name = source.strip().partition(":")
        if kind in ("KEY", "MOUSE"):
            keys.setdefault(action.strip(), name.strip() if kind == "KEY" else "Mouse " + name.strip())
    return " ".join("[" + escape(keys.get("LeftStick"+direction, "—")) + "]" for direction in ("Up", "Left", "Down", "Right"))


def movement_tutorial(data, label):
    """Change the compound movement prompt in the locale's string pool, retaining its keys and reference counts."""
    if len(data) < 25 or data[16] != 3:
        raise ValueError("Unsupported game localization resource")
    pool = struct.unpack_from("<q", data, 17)[0]
    if pool == -1:
        return data
    count = struct.unpack_from("<I", data, pool)[0]
    cursor = pool + 4
    result = bytearray(data[:cursor])
    pattern = re.compile(r'<input\s+action="Move"\s*/>', re.I)
    for _ in range(count):
        start = cursor
        length = struct.unpack_from("<i", data, cursor)[0]
        cursor += 4
        size = -2*length if length < 0 else length
        raw = data[cursor:cursor+size]
        cursor += size + 4  # Reference count follows each FString.
        if cursor > len(data):
            raise ValueError("Truncated localization resource")
        codec = "utf-16-le" if length < 0 else "latin1"
        text = raw.decode(codec)
        if pattern.search(text):
            changed = pattern.sub(lambda _: label, text).encode("utf-16-le")
            result.extend(struct.pack("<i", -(len(changed)//2)))
            result.extend(changed)
            result.extend(data[cursor-4:cursor])
        else:
            result.extend(data[start:cursor])
    if cursor != len(data):
        raise ValueError("Unexpected localization string pool length")
    return bytes(result)
