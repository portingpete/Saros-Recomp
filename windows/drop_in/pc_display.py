"""Display modes and the two resolution values in the locally relinked title."""
import hashlib
import os
from pathlib import Path
import struct
import tempfile

DEFAULT_SIZE = (2560, 1440)
PRESETS = {"720p60": (1280, 720), "1080p": (1920, 1080), "1440p120": DEFAULT_SIZE,
           "2560x1080": (2560, 1080), "3440x1440": (3440, 1440), "2160p": (3840, 2160)}
SIZE_WORDS = (0x20BEEE9, 0x20BEF0A)
SIZE_PREFIX = bytes.fromhex("41c707")
GPUMSG_CLAMP_OFFSET = 0xA68AB8
GPUMSG_CLAMP_OLD = bytes.fromhex("440f4cea")  # cmovl r13d, edx
GPUMSG_CLAMP_NEW = bytes.fromhex("440f42ea")  # cmovb r13d, edx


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


def verified_title(path, size, canonical_sha, *, resize=False, patch_gpumsg=False,
                   size_words=..., size_prefix=SIZE_PREFIX, base_size=DEFAULT_SIZE):
    """Verify every byte against the canonical title except its checked dimensions and optional GPUMessage clamp fix."""
    path = Path(path)
    image = bytearray(path.read_bytes())
    words = SIZE_WORDS if size_words is ... else size_words
    if words is None:
        return hashlib.sha256(image).hexdigest() == canonical_sha
    prefix_len = len(size_prefix)
    if len(image) < max(words) + 4 or min(words) < prefix_len:
        return False
    for offset, current, canonical in zip(words, size, base_size):
        if image[offset - prefix_len:offset] != size_prefix:
            return False
        if not resize and struct.unpack_from("<I", image, offset)[0] != current:
            return False
        struct.pack_into("<I", image, offset, canonical)
    check_gpumsg = words == SIZE_WORDS and len(image) >= GPUMSG_CLAMP_OFFSET + 4
    has_gpumsg_patch = False
    if check_gpumsg:
        clamp_slice = bytes(image[GPUMSG_CLAMP_OFFSET:GPUMSG_CLAMP_OFFSET + 4])
        has_gpumsg_patch = clamp_slice == GPUMSG_CLAMP_NEW
        if has_gpumsg_patch:
            image[GPUMSG_CLAMP_OFFSET:GPUMSG_CLAMP_OFFSET + 4] = GPUMSG_CLAMP_OLD
        elif patch_gpumsg and clamp_slice != GPUMSG_CLAMP_OLD:
            return False
    elif patch_gpumsg:
        return False
    if hashlib.sha256(image).hexdigest() != canonical_sha:
        return False
    if resize or (patch_gpumsg and not has_gpumsg_patch):
        for offset, value in zip(words, size):
            struct.pack_into("<I", image, offset, value)
        if patch_gpumsg or has_gpumsg_patch:
            image[GPUMSG_CLAMP_OFFSET:GPUMSG_CLAMP_OFFSET + 4] = GPUMSG_CLAMP_NEW
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            staging = Path(stream.name)
            stream.write(image)
        try:
            os.replace(staging, path)  # The caller owns this freshly verified, unpublished conversion.
        finally:
            staging.unlink(missing_ok=True)
    return True
