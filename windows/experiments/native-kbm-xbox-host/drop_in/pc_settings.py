"""Translate player choices into settings consumed by the guest, VideoOut and renderer."""
import configparser
import ctypes
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

from drop_in import prompt_icons

FILE = "settings.ini"
PAK = "pakchunk0-ps5_7_P.pak"
ENTRY = "Guest/Config/PS5/PS5DeviceProfiles.ini"
SECTION = "[SarosNativeFXAA DeviceProfile]"
ON_OFF = {"default": "Game setting", "off": "Off"}
DLSS_PCTS = {
    "dlaa": 100.0,
    "quality": 66.7,
    "balanced": 58.0,
    "performance": 50.0,
    "ultra_perf": 33.3,
}


class Option:
    def __init__(self, section, key, label, choices, apply, default="default"):
        self.section, self.key, self.label, self.choices, self.apply, self.default = section, key, label, choices, apply, default


def cvar(*lines):
    return {"cvar": list(lines)}


OPTIONS = [
    Option("display", "vsync", "Vertical sync", {"off": "Off", "on": "On"},
           {"off": {"env": {"KYTY_PRESENT_MODE": "immediate"}, "video": {"bUseVSync": "False"}},
            "on": {"env": {"KYTY_PRESENT_MODE": "fifo"}, "video": {"bUseVSync": "True"}}}, default="off"),
    Option("display", "frame_limit", "Frame-rate limit",
           {"default": "Preset", **{n: n + " FPS" for n in ("30", "60", "90", "120", "144", "165", "240")}, "0": "Uncapped"},
           {limit: {**cvar("t.MaxFPS=" + limit), "video": {"FrameRateLimit": limit + ".000000"}} for limit in ("30", "60", "90", "120", "144", "165", "240", "0")}),
    Option("display", "refresh_rate", "Exclusive refresh rate",
           {"default": "Display default", **{hz: hz + " Hz" for hz in ("60", "75", "100", "120", "144", "165", "240", "360")}},
           {hz: {"env": {"SAROS_DISPLAY_HZ": hz}} for hz in ("60", "75", "100", "120", "144", "165", "240", "360")}),
    Option("display", "language", "Language",
           {"default": "System default (English)", "auto": "Match Windows locale",
            "1": "English (US)", "18": "English (UK)",
            "2": "French (Français)", "22": "French (Canada)",
            "4": "German (Deutsch)", "5": "Italian (Italiano)",
            "3": "Spanish (Spain)", "20": "Spanish (LatAm)",
            "7": "Portuguese (Portugal)", "17": "Portuguese (Brazil)",
            "16": "Polish (Polski)", "8": "Russian", "0": "Japanese",
            "21": "Arabic", "9": "Korean", "11": "Simplified Chinese",
            "10": "Traditional Chinese", "6": "Dutch", "12": "Finnish",
            "13": "Swedish", "14": "Danish", "15": "Norwegian", "27": "Thai"},
           {code: {"env": {"ANYPS5_LANGUAGE": code}} for code in (
               "auto", "1", "18", "2", "22", "4", "5", "3", "20", "7", "17",
               "16", "8", "0", "21", "9", "11", "10", "6", "12", "13", "14", "15", "27")}),
    Option("display", "skip_intro", "Skip opening logos", {"off": "Off", "on": "On"},
           {"on": {"env": {"SAROS_SKIP_INTRO": "1"}}}, default="on"),
    Option("display", "hdr", "Native HDR10 output", {"auto": "Auto (HDR10 PQ)", "sdr": "Force SDR"},
           {"auto": {"env": {"KYTY_HDR": "1"}},
            "sdr": {"env": {"KYTY_HDR": "0", "APS5_FORCE_SDR": "1"}}}, default="auto"),
    Option("display", "gsync", "G-Sync / VRR", {"on": "On (Unpaced VRR)", "off": "Off"},
           {"on": {"env": {"APS5_UNPACED_FLIPS": "1", "SAROS_FLIP_PACING": "0", "KYTY_PRESENT_MODE": "immediate"}},
            "off": {}}, default="on"),
    Option("graphics", "preset", "Quality preset",
           {"epic": "Epic (PS5 Pro)", "high": "High", "medium": "Medium", "low": "Low", "custom": "Custom"},
           {}, default="epic"),
    Option("graphics", "fov", "Gameplay field of view",
           {"default": "Game camera", **{str(n): str(n) + "°" for n in range(60, 121)}},
           {str(n): {"env": {"SAROS_CAMERA_FOV": str(n)}} for n in range(60, 121)}),
    Option("graphics", "screen_shake", "Camera shake", ON_OFF,
           {"off": {"env": {"SAROS_DISABLE_CAMERA_SHAKE": "1"}}}),
    Option("graphics", "texture_filter", "Texture filtering",
           {"default": "Original", "nearest": "Nearest", "bilinear": "Bilinear", "trilinear": "Trilinear"},
           {n: {"filter": n} for n in ("nearest", "bilinear", "trilinear")}),
    Option("graphics", "anti_aliasing", "Anti-aliasing",
           {"default": "FXAA (profile default)", "taa": "Temporal (TAA)", "tsr": "Temporal super resolution (TSR)", "off": "Off"},
           {"taa": cvar("r.AntiAliasingMethod=2"), "tsr": cvar("r.AntiAliasingMethod=4"), "off": cvar("r.AntiAliasingMethod=0")},
           default="taa"),
    Option("graphics", "shadows", "Shadow quality",
           {"default": "Epic (PS5 Pro)", "0": "Low", "1": "Medium", "2": "High", "3": "Epic"},
           {
               "0": {"group": {"sg.ShadowQuality": "3"}, **cvar(
                   "r.Shadow.Virtual.SMRT.RayCountDirectional=1",
                   "r.Shadow.Virtual.SMRT.RayCountLocal=1",
                   "r.Shadow.Virtual.SMRT.SamplesPerRayDirectional=2",
                   "r.Shadow.Virtual.SMRT.SamplesPerRayLocal=1",
                   "r.Shadow.Virtual.ResolutionLodBiasDirectional=2.0",
                   "r.Shadow.Virtual.ResolutionLodBiasLocal=2.0",
                   "r.Shadow.Virtual.MaxPhysicalPages=1024",
                   "r.VolumetricFog.GridPixelSize=32",
                   "r.VolumetricFog.GridSizeZ=32",
               )},
               "1": {"group": {"sg.ShadowQuality": "3"}, **cvar(
                   "r.Shadow.Virtual.SMRT.RayCountDirectional=2",
                   "r.Shadow.Virtual.SMRT.RayCountLocal=1",
                   "r.Shadow.Virtual.SMRT.SamplesPerRayDirectional=2",
                   "r.Shadow.Virtual.SMRT.SamplesPerRayLocal=2",
                   "r.Shadow.Virtual.ResolutionLodBiasDirectional=1.0",
                   "r.Shadow.Virtual.ResolutionLodBiasLocal=1.0",
                   "r.VolumetricFog.GridPixelSize=24",
                   "r.VolumetricFog.GridSizeZ=48",
               )},
               "2": {"group": {"sg.ShadowQuality": "3"}, **cvar(
                   "r.Shadow.Virtual.SMRT.RayCountDirectional=2",
                   "r.Shadow.Virtual.SMRT.RayCountLocal=2",
                   "r.Shadow.Virtual.SMRT.SamplesPerRayDirectional=2",
                   "r.Shadow.Virtual.SMRT.SamplesPerRayLocal=2",
                   "r.VolumetricFog.GridPixelSize=16",
                   "r.VolumetricFog.GridSizeZ=64",
               )},
               "3": {"group": {"sg.ShadowQuality": "3"}},
           }, default="3"),
    Option("graphics", "gi", "Global illumination (Lumen)",
           {"default": "Epic (PS5 Pro)", "0": "Low", "1": "Medium", "2": "High", "3": "Epic"},
           {
               "0": {"group": {"sg.GlobalIlluminationQuality": "3"}, **cvar(
                   "r.Lumen.ScreenProbeGather.DownsampleFactor=64",
                   "r.Lumen.ScreenProbeGather.TracingOctahedronResolution=4",
                   "r.Lumen.ScreenProbeGather.RadianceCache.NumProbesToTraceBudget=100",
                   "r.Lumen.ScreenProbeGather.ScreenSpaceBentNormal=0",
               )},
               "1": {"group": {"sg.GlobalIlluminationQuality": "3"}, **cvar(
                   "r.Lumen.ScreenProbeGather.DownsampleFactor=48",
                   "r.Lumen.ScreenProbeGather.TracingOctahedronResolution=6",
                   "r.Lumen.ScreenProbeGather.RadianceCache.NumProbesToTraceBudget=150",
               )},
               "2": {"group": {"sg.GlobalIlluminationQuality": "3"}, **cvar(
                   "r.Lumen.ScreenProbeGather.DownsampleFactor=40",
                   "r.Lumen.ScreenProbeGather.RadianceCache.NumProbesToTraceBudget=220",
               )},
               "3": {"group": {"sg.GlobalIlluminationQuality": "3"}},
           }, default="3"),
    Option("graphics", "reflections", "Reflection quality",
           {"default": "Epic (PS5 Pro)", "0": "Low", "1": "Medium", "2": "High", "3": "Epic"},
           {
               "0": {"group": {"sg.ReflectionQuality": "3"}, **cvar("r.Lumen.Reflections.DownsampleFactor=4")},
               "1": {"group": {"sg.ReflectionQuality": "3"}, **cvar("r.Lumen.Reflections.DownsampleFactor=4")},
               "2": {"group": {"sg.ReflectionQuality": "3"}, **cvar("r.Lumen.Reflections.DownsampleFactor=3")},
               "3": {"group": {"sg.ReflectionQuality": "3"}},
           }, default="3"),
    Option("graphics", "effects", "Effects & volumetrics",
           {"default": "Epic (PS5 Pro)", "0": "Low", "1": "Medium", "2": "High", "3": "Epic"},
           {
               "0": {"group": {"sg.EffectsQuality": "3"}, **cvar(
                   "r.TranslucencyLightingVolumeDim=24",
                   "r.TranslucencyVolumeBlur=0",
                   "r.RefractionQuality=0",
                   "r.EmitterSpawnRateScale=0.35",
                   "r.ParticleLightQuality=0",
                   "r.SkyAtmosphere.FastSkyLUT.SampleCountMax=16.0",
                   "r.SkyAtmosphere.SampleCountMax=16.0",
                   "fx.Niagara.QualityLevel=0",
                   "r.HeterogeneousVolumes.DownsampleFactor=4",
                   "r.HeterogeneousVolumes.MaxStepCount=128",
               )},
               "1": {"group": {"sg.EffectsQuality": "3"}, **cvar(
                   "r.TranslucencyLightingVolumeDim=32",
                   "r.TranslucencyVolumeBlur=0",
                   "r.EmitterSpawnRateScale=0.5",
                   "r.ParticleLightQuality=0",
                   "r.SkyAtmosphere.FastSkyLUT.SampleCountMax=32.0",
                   "r.SkyAtmosphere.SampleCountMax=32.0",
                   "fx.Niagara.QualityLevel=1",
                   "r.HeterogeneousVolumes.DownsampleFactor=2",
                   "r.HeterogeneousVolumes.MaxStepCount=256",
               )},
               "2": {"group": {"sg.EffectsQuality": "3"}, **cvar(
                   "r.TranslucencyLightingVolumeDim=48",
                   "r.EmitterSpawnRateScale=0.75",
                   "r.ParticleLightQuality=1",
                   "r.SkyAtmosphere.FastSkyLUT.SampleCountMax=64.0",
                   "r.SkyAtmosphere.SampleCountMax=64.0",
                   "fx.Niagara.QualityLevel=2",
                   "r.HeterogeneousVolumes.DownsampleFactor=2",
                   "r.HeterogeneousVolumes.MaxStepCount=256",
               )},
               "3": {"group": {"sg.EffectsQuality": "3"}},
           }, default="3"),
    Option("graphics", "rt_reflections", "Hardware RT reflections",
           {"on": "On (PS5 Pro RT)", "off": "Off (SSR only)"},
           {"off": cvar("Hmq.Reflections.Trace.RTMode=0")}, default="on"),
    Option("graphics", "ambient_occlusion", "Ambient occlusion", ON_OFF,
           {"off": cvar("r.AmbientOcclusionLevels=0", "r.Lumen.ScreenProbeGather.ShortRangeAO=0")}),
    Option("graphics", "anisotropic", "Anisotropic filtering",
           {"default": "Game default", "1": "Off", "2": "2x", "4": "4x", "8": "8x", "16": "16x"},
           {level: cvar("r.MaxAnisotropy=" + level) for level in ("1", "2", "4", "8", "16")}),
    Option("graphics", "motion_blur", "Motion blur", ON_OFF, {"off": cvar("r.MotionBlurQuality=0")}),
    Option("graphics", "bloom", "Bloom", ON_OFF, {"off": cvar("r.BloomQuality=0")}),
    Option("graphics", "depth_of_field", "Depth of field", ON_OFF, {"off": cvar("r.DepthOfFieldQuality=0")}),
    Option("graphics", "film_grain", "Film grain", ON_OFF, {"off": cvar("r.FilmGrain=0")}),
    Option("graphics", "chromatic_aberration", "Chromatic aberration", ON_OFF, {"off": cvar("r.SceneColorFringeQuality=0")}),
    Option("graphics", "vignette", "Vignette", ON_OFF, {"off": cvar("r.Tonemapper.Quality=1")}),
    Option("graphics", "lens_flare", "Lens flare", ON_OFF, {"off": cvar("r.LensFlareQuality=0")}),
    Option("upscaling", "upscaler", "Upscaler",
           {"dlss": "NVIDIA DLSS", "native": "Native (No Upscaling)"},
           {"dlss": {"env": {"KYTY_PSSR_UPSCALER": "DLSS"}},
            "native": {"env": {"KYTY_PSSR_UPSCALER": "LINEAR"}}}, default="dlss"),
    Option("upscaling", "dlss_mode", "DLSS quality mode",
           {"dlaa": "DLAA (100%)", "quality": "Quality (66.7%)", "balanced": "Balanced (58%)",
            "performance": "Performance (50%)", "ultra_perf": "Ultra Performance (33.3%)"},
           {}, default="quality"),
    Option("upscaling", "dlss_preset", "DLSS model preset",
           {p: f"Preset {p}" + (" (DLSS 4 — Recommended)" if p == "K" else " (DLSS 4.5)" if p == "M" else "")
            for p in ("A", "B", "C", "D", "E", "J", "K", "L", "M")},
           {p: {"env": {"KYTY_DLSS_PRESET": p}} for p in ("A", "B", "C", "D", "E", "J", "K", "L", "M")}, default="K"),
    Option("upscaling", "frame_gen", "DLSS Frame Generation",
           {"on": "2x (with Reflex Boost)", "3x": "3x Multi-Frame Gen (RTX 50-series)",
            "4x": "4x Multi-Frame Gen (RTX 50-series)", "off": "Off"},
           {"on": {"env": {"KYTY_DLSS_FG": "1", "KYTY_DLSS_FG_MULT": "2", "KYTY_REFLEX_SLEEP": "1"}},
            "3x": {"env": {"KYTY_DLSS_FG": "1", "KYTY_DLSS_FG_MULT": "3", "KYTY_REFLEX_SLEEP": "1"}},
            "4x": {"env": {"KYTY_DLSS_FG": "1", "KYTY_DLSS_FG_MULT": "4", "KYTY_REFLEX_SLEEP": "1"}},
            "off": {"env": {"KYTY_DLSS_FG": "0"}}}, default="on"),
    Option("debug", "frame_census", "Frame Census benchmark log",
           {"off": "Off", "on": "On (Detailed frame-time log)"},
           {"on": {"env": {"KYTY_FRAME_CENSUS": "1"}},
            "off": {"env": {"KYTY_FRAME_CENSUS": "0"}}}, default="off"),
    Option("input", "mouse_look", "Mouse aiming",
           {"default": "Direct camera input", "stick": "Virtual right stick"}, {"stick": {"aim": "stick"}}),
    Option("input", "prompts", "Button prompts",
           {"default": "Automatic", "keyboard": "Keyboard and mouse", "controller": "Controller"},
           {n: {"prompts": n} for n in ("keyboard", "controller")}),
    Option("input", "mouse_sensitivity", "Mouse sensitivity",
           {"default": "Use input file", "0.5": "0.5x", "0.75": "0.75x", "1": "1x", "1.25": "1.25x", "1.5": "1.5x", "2": "2x", "3": "3x"},
           {value: {"input": {"MouseSensitivity": value}} for value in ("0.5", "0.75", "1", "1.25", "1.5", "2", "3")}),
]


# Where the game's program keeps the cvars that can be changed while it runs: the address of the variable object
# (the pointer at +16 leads to the two stored values, game thread and render thread) or, for "ref", of the bound
# global itself; the type; and the value the performance profile runs with, which "default" writes back.
# These addresses apply to the verified late-frame-pointer conversion of PPSA07631 01.000.000.
GAME_SHA256 = "6a87f5e2031b16683217cf7eb8d1fc3a659385f884de096373f29b02a393cffa"
LIVE = {
    "r.MotionBlurQuality": (0x920e600, "auto", "i", 4),
    "r.BloomQuality": (0x920e588, "auto", "i", 5),
    "r.DepthOfFieldQuality": (0x920e678, "auto", "i", 2),
    "r.FilmGrain": (0x9393250, "auto", "i", 1),
    "r.SceneColorFringeQuality": (0x920e5a0, "auto", "i", 1),
    "r.Tonemapper.Quality": (0x941efd8, "auto", "i", 5),
    "r.LensFlareQuality": (0x93794c0, "auto", "i", 2),
    "r.AntiAliasingMethod": (0x941ef30, "auto", "i", 1),
    "r.AmbientOcclusionLevels": (0x9305e50, "auto", "i", -1),
    "r.Lumen.ScreenProbeGather.ShortRangeAO": (0x91d6438, "ref", "i", 1),
    "t.MaxFPS": (0x9427cb8, "auto", "f", 120),
}


def live_defaults(game, launch_values):
    """What "default" means for each live cvar in this run: the value the game holds for an option that was at its
    default when the game started, else the value measured with the performance profile."""
    defaults = {name: row[3] for name, row in LIVE.items()}
    for option in OPTIONS:
        if is_live(option) and launch_values.get((option.section, option.key), option.default) == option.default:
            for name in {line.split("=")[0] for part in option.apply.values() for line in part.get("cvar", [])}:
                defaults[name] = game.read(name)[0]
    return defaults


def is_live(option):
    """True when every choice of the option is made of cvars that can be written into the running game, or of lines
    of the input file, which the running game watches."""
    for part in option.apply.values():
        if not part or set(part) - {"cvar", "video", "input"} or any(line.split("=")[0] not in LIVE for line in part.get("cvar", [])):
            return False
    return bool(option.apply)


class Game:
    """The memory of a running game, for reading and writing its cvars."""

    def __init__(self, pid):
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.OpenProcess.restype = ctypes.c_void_p
        self.handle = ctypes.c_void_p(self.kernel.OpenProcess(0x0038 | 0x1000, False, pid))
        if not self.handle.value:
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        self.kernel.CloseHandle(self.handle)

    def _move(self, function, address, value):
        done = ctypes.c_size_t()
        moved = function(self.handle, ctypes.c_void_p(address), ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(done))
        if not moved or done.value != ctypes.sizeof(value):
            raise ctypes.WinError(ctypes.get_last_error())
        return value

    def _values(self, name):
        address, kind, scalar, _ = LIVE[name]
        ctype = ctypes.c_float if scalar == "f" else ctypes.c_int32
        if kind == "auto":
            address = self._move(self.kernel.ReadProcessMemory, address + 16, ctypes.c_uint64()).value
            if not 0x10000 <= address < 0x7fffffff0000:
                raise ValueError(name + " is not where it is expected in this game")
        return address, (ctype * (2 if kind == "auto" else 1))()

    def read(self, name):
        address, values = self._values(name)
        return list(self._move(self.kernel.ReadProcessMemory, address, values))

    def write(self, name, value):
        address, values = self._values(name)
        before = list(self._move(self.kernel.ReadProcessMemory, address, values))
        if len(set(before)) != 1 or not -16 <= before[0] <= 100000:
            raise ValueError(name + " does not hold a plausible value in this game")
        for i in range(len(values)):
            values[i] = float(value) if isinstance(values[i], float) else int(float(value))
        self._move(self.kernel.WriteProcessMemory, address, values)
        return before[0]


def apply_live(game, before, after, defaults):
    """Write what changed from the values `before` to `after` into the running game.

    defaults: cvar name -> the value read from the game before anything was written, used when a choice goes back to
    "default". Returns (labels applied, labels that wait for the next start).
    """
    applied_now, later = [], []
    for option in OPTIONS:
        key = option.section, option.key
        if before.get(key, option.default) == after.get(key, option.default):
            continue
        if not is_live(option):
            later.append(option.label)
            continue
        wanted = dict(defaults)
        names = {line.split("=")[0] for part in option.apply.values() for line in part.get("cvar", [])}
        for line in option.apply.get(after[key], {}).get("cvar", []):
            name, _, value = line.partition("=")
            wanted[name] = value
        for name in names:
            if name in wanted:
                game.write(name, wanted[name])
        applied_now.append(option.label)
    return applied_now, later


def load(kit):
    """The chosen value of every option; a missing or unknown value reads as the option's default."""
    config = configparser.ConfigParser(interpolation=None)
    config.read(os.environ.get("SAROS_SETTINGS_FILE") or Path(kit) / FILE, encoding="utf-8-sig")
    values = {}
    for option in OPTIONS:
        value = config.get(option.section, option.key, fallback=option.default).strip().lower()
        values[option.section, option.key] = value if value in option.choices else option.default
    return values


def save(kit, values):
    target = Path(os.environ.get("SAROS_SETTINGS_FILE") or Path(kit) / FILE)
    config = configparser.ConfigParser(interpolation=None)
    config.read(target, encoding="utf-8-sig")
    for option in OPTIONS:
        if not config.has_section(option.section):
            config.add_section(option.section)
        config[option.section][option.key] = values.get((option.section, option.key), option.default)
    with tempfile.NamedTemporaryFile(dir=target.parent, mode="w", encoding="utf-8", newline="\n", delete=False) as stream:
        temporary = Path(stream.name)
        config.write(stream)
    try:
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def applied(values, kind):
    """Everything the chosen values apply of one kind: a list of cvar lines, else a dict."""
    out = [] if kind == "cvar" else {}
    for option in OPTIONS:
        part = option.apply.get(values.get((option.section, option.key), option.default), {}).get(kind)
        if part:
            out.extend(part) if kind == "cvar" else out.update(part)
    return out


def profile_with(data, lines, texture_groups):
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    start = data.index(SECTION.encode())
    end = data.find(b"\n[", start)
    end = len(data) if end == -1 else end
    additions = [b"+CVars=" + line.encode("ascii") for line in lines]
    return data[:end].rstrip(b"\r\n") + newline + newline.join(additions + texture_groups) + newline + data[end:]


def filter_groups(config, mode):
    filters = {"nearest": (b"point", b"point"), "bilinear": (b"linear", b"point"),
               "trilinear": (b"linear", b"linear")}
    spatial, mip = filters[mode]
    rows = []
    for line in config.splitlines():
        if not re.match(rb"^\+?TextureLODGroups=\(Group=TEXTUREGROUP_(World|Character|Weapon|Vehicle|Terrain|Foliage|Props)", line):
            continue
        row = re.sub(rb"MinMagFilter=\w+", b"MinMagFilter=" + spatial, line)
        row = re.sub(rb"MipFilter=\w+", b"MipFilter=" + mip, row)
        rows.append(b"+" + row.lstrip(b"+"))
    if not rows:
        raise ValueError("No world texture groups in the game's device profile")
    return rows


def high_vblank(limit, size):
    """A faster guest flip clock is needed only when the cap exceeds the preset."""
    if limit == "0":
        return "360"
    preset_hz = 60 if size == (1280, 720) else 120
    return limit if limit != "default" and int(limit) > preset_hz else None


def build_pak(repak, original, profile_pak, destination, values, controls, keyboard, size):
    """Pack only locally derived overrides; keep the original game archive read-only."""
    def get(pak, entry):
        return subprocess.check_output([repak, "get", pak, entry], creationflags=subprocess.CREATE_NO_WINDOW)
    mode = values["graphics", "texture_filter"]
    groups = filter_groups(get(original, "Guest/Config/DefaultDeviceProfiles.ini"), mode) if mode != "default" else []
    lines = applied(values, "cvar")
    upscaler = values.get(("upscaling", "upscaler"), "dlss")
    dlss_mode = values.get(("upscaling", "dlss_mode"), "quality")
    pct = 100.0 if upscaler == "native" else DLSS_PCTS.get(dlss_mode, 66.7)
    pct_str = f"{pct:.1f}".rstrip("0").rstrip(".") if pct == int(pct) else f"{pct:.1f}"
    lod_min = -math.log2(pct / 100.0) - 1.0 if pct > 0 else -0.67807190
    lines += ["r.SetRes=%dx%df" % size, "r.DynamicRes.OperationMode=0",
              f"r.DynamicRes.MinScreenPercentage={pct_str}", f"r.DynamicRes.MaxScreenPercentage={pct_str}",
              f"r.ScreenPercentage={pct_str}", "r.FidelityFX.FI.Enabled=0",
              f"r.Nanite.ViewMeshLODBias.Min={lod_min:.8f}",
              "r.GTSyncType=0", "rhi.SyncSlackMS=0"]
    if high_vblank(values["display", "frame_limit"], size):
        lines += ["rhi.EnableConsole120Fps=1", "rhi.SyncInterval=0"]
    entries = {ENTRY: profile_with(get(profile_pak, ENTRY), lines, groups)}
    prompts = values["input", "prompts"]
    if prompts == "keyboard":
        bindings = controls.read_text(encoding="utf-8-sig")
        entries[prompt_icons.ENTRY] = prompt_icons.remap(get(original, prompt_icons.ENTRY), prompt_icons.bindings(bindings))
        label = prompt_icons.move_keys(bindings)
        listing = subprocess.check_output([repak, "list", original], text=True, creationflags=subprocess.CREATE_NO_WINDOW).splitlines()
        for entry in listing:
            if entry.startswith("Guest/Content/Localization/Game/") and entry.endswith("/Game.locres"):
                data = get(original, entry)
                updated = prompt_icons.movement_tutorial(data, label)
                if updated != data:
                    entries[entry] = updated
    if destination.exists():
        try:
            listing = subprocess.check_output([repak, "list", destination], text=True, creationflags=subprocess.CREATE_NO_WINDOW).splitlines()
            if set(listing) == entries.keys() and all(get(destination, key) == data for key, data in entries.items()):
                return
        except subprocess.CalledProcessError:
            pass  # Replace a damaged generated archive with a freshly packed copy.
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        root = Path(folder) / "src"
        for key, data in entries.items():
            path = root / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        pak = Path(folder) / "settings.pak"
        subprocess.run([repak, "pack", "--version", "V11", "--mount-point", "../../../", "--path-hash-seed", "0",
                        root, pak], check=True, stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        os.replace(pak, destination)


def write_input(path, values):
    """Set the lines of the input file that settings own, keeping everything else the player wrote there."""
    wanted = applied(values, "input")
    path = Path(path)
    if not wanted or not path.is_file():
        return
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    for key, value in wanted.items():
        line = f"{key} = {value}"
        text, count = re.subn(rf"(?im)^[ \t]*{re.escape(key)}[ \t]*=[^\r\n]*", line, text)
        if not count:
            text = text.rstrip("\r\n") + newline + line + newline
    content = text.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")
    if content != raw:
        atomic_input(path, content)


def atomic_input(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
