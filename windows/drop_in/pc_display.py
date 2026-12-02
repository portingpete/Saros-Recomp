"""Display modes and the two resolution values in the locally relinked title."""
import hashlib
import struct

DEFAULT_SIZE = (2560, 1440)
PRESETS = {"720p60": (1280, 720), "1080p": (1920, 1080), "1440p120": DEFAULT_SIZE,
           "2560x1080": (2560, 1080), "3440x1440": (3440, 1440), "2160p": (3840, 2160)}
SIZE_WORDS = (0x20BEEE9, 0x20BEF0A)


def display_size(preset, mode):
    if mode == "borderless" or preset == "desktop":
        import win32api
        import win32con
        desktop = win32api.EnumDisplaySettings(None, win32con.ENUM_CURRENT_SETTINGS)
        size = desktop.PelsWidth, desktop.PelsHeight
    else:
        size = PRESETS[preset]
    if not all(320 <= n <= 8192 for n in size):
        raise ValueError(f"Unsupported display dimensions {size}")
    return size


def supports_exclusive(size, hz):
    import win32api
    index = 0
    while True:
        try:
            mode = win32api.EnumDisplaySettings(None, index)
        except win32api.error:
            return False
        if (mode.PelsWidth, mode.PelsHeight) == size and (not hz or mode.DisplayFrequency == hz):
            return True
        index += 1


def verified_title(path, size, canonical_sha, *, resize=False):
    """Verify every byte against the published native title except its two checked dimensions."""
    image = bytearray(path.read_bytes())
    if len(image) < SIZE_WORDS[-1] + 4:
        return False
    for offset, current, canonical in zip(SIZE_WORDS, size, DEFAULT_SIZE):
        if image[offset-3:offset] != bytes.fromhex("41c707"):
            return False
        if not resize and struct.unpack_from("<I", image, offset)[0] != current:
            return False
        struct.pack_into("<I", image, offset, canonical)
    if hashlib.sha256(image).hexdigest() != canonical_sha:
        return False
    if resize:
        for offset, value in zip(SIZE_WORDS, size):
            struct.pack_into("<I", image, offset, value)
        path.write_bytes(image)  # The caller owns this freshly verified, unpublished conversion.
    return True
