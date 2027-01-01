# Optional Native Dark Win32 Launcher for Saros PC Kit

> **Note:** This launcher is **completely optional** and does not replace or modify the default upstream launcher unless explicitly installed.

## Screenshots

### Play & Telemetry Overview
![Play & Telemetry Overview](screenshots/launcher-play.png)

### Graphics Settings (with DLSS Anti-Double-AA Lock)
![Graphics Settings](screenshots/launcher-graphics.png)

### Upscaling, Frame Generation & Hardware RT
![Upscaling & RT](screenshots/launcher-upscaling.png)

## Features
- **Native Win32 Host (`saros_launcher_host.cpp` + `play_saros_stub.cpp`):** Zero Edge browser chrome/branding, zero flashing CMD windows, single-instance focus, minimizes cleanly to the taskbar when Play is clicked.
- **Dark Theme UI (`modern_launcher.py` + `launcher_ui.html`):** 34 working options including:
  - Graphics Presets (`Low / Medium / High / Epic`) with automatic `Anti-Aliasing (Base)` lockout when DLSS 4 is active (`Handled by DLSS 4 — no double-AA`)
  - Full Upscaling & Frame Generation controls: toggle between `NVIDIA DLSS 4` and `Native / Linear (No DLSS — AMD / Intel)`, independent DLSS Quality Mode (`DLAA` through `Ultra Performance`), DLSS Model Preset letter (`A–K`), and `DLSS Frame Generation` (`2× with Reflex Boost` / `Off`) — automatically disables DLSS/FG controls when Native/Linear is selected
  - Display mode (`Exclusive Fullscreen / Windowed Borderless / Windowed`), resolution, refresh rate, FPS cap, V-Sync, HDR10
  - Input & QoL: True 1:1 Direct Mouse aiming, KBM / Xbox / DualSense button prompts, skip intro logos, game folder & save management

## Preset Benchmark Reference
**Test Scene:** After the prologue, up the elevator, looking out over the cliff edge into the distance.  
**Hardware / Stack:** RTX 4090 + Ryzen 9 9950X3D · `2560×1440` Native HDR10 PQ · DLSS 4 (Preset K) + Frame Gen 2× + Reflex · 10-second steady-state `[frame-census]` averages (`KYTY_FRAME_CENSUS=1`).

| Preset | Internal → Output (DLSS Mode) | Base FPS (Avg) | FG 2× Output FPS | Avg Frame Time |
| :--- | :--- | :---: | :---: | :---: |
| **Low** *(Epic Lumen/VSM/SSS base)* | `1280×720 → 2560×1440` (DLSS K — Performance 50%) | **39.79 FPS** | **~79.6 FPS** | **25.13 ms** |
| **Medium** | `1485×836 → 2560×1440` (DLSS K — Balanced 58%) | **37.28 FPS** | **~74.6 FPS** | **26.82 ms** |
| **High** | `1708×961 → 2560×1440` (DLSS K — Quality 66.7%) | **34.29 FPS** | **~68.6 FPS** | **29.16 ms** |
| **Epic** *(Retail PS5 Pro)* | `1708×961 → 2560×1440` (DLSS K — Quality 66.7%) | **33.30 FPS** | **~66.6 FPS** | **30.03 ms** |

> **Note:** `KYTY_FRAME_CENSUS=1` adds ~1.5–2 ms of profiling overhead. With Frame Census **OFF**, Epic averages **~35–36.4 Base FPS / ~70–73 FG 2× FPS** (~28–29 ms system latency).
