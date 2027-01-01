# Native KBM + Xbox Controller Hotswap + Pause Menu Clicking & Windows Host Fixes

Adds native PC input polish and Windows host improvements cleanly separated from the renderer and optional launcher:

## Included Changes
1. **Native PC Input & Pause Menu Support (`drop_in/pc_settings.py`, `drop_in/play.py`):**
   - True 1:1 Direct Mouse aiming (eliminates stick-emulation drift/tail).
   - Native mouse cursor & clicking support in the in-game Pause Menu and Settings tabs (plus proper cursor hide on resume).
   - Official Xbox controller integration (fixes right-stick deadzone/mapping and stuck vibration) with seamless KBM ↔ Controller hot-swapping and dynamic button-prompt switching.
2. **Windows Host Fixes (`host-files/` mirrors the RC3 `saros-host` source tree):**
   - **Native HDR10 Host Metadata (`HostHdr.cpp`):** Passes true HDR10 display luminance/metadata through `libSceAgcDriver`.
   - **Smooth Cutscene Playback (`AvPlayer.hpp`, `Player.cpp`):** Fixes video/cutscene stutter during intro and in-game AV playback.
   - **Platform & Synchronization Fixes (`Process.cpp`, `Platform.cpp`, `WaitRegMem.cpp`, `QueueEndOfPipeAction.cpp`).**
