# Windows drop-in launcher

Extract the assembled kit and drop a Saros folder, its `eboot.bin`, or a `.zar` onto **Play Saros.exe**. Double-click to open the Windows GUI. Select your game, installation and saves folder, resolution, gameplay profile, display mode and camera input. Click **Play** to start or resume. **Prepare files** builds the installation and **Verify / repair** checks it. The window remembers these choices. Use a decrypted dump of PPSA07631 version `01.000.000` or `01.005.002`. The launcher generates the Windows guest and display overlays from that input. It stores the prepared game, saves and logs in **Saros Windows** by default (or inside `RECOMPLAUNCHER_DATA` when launched from RecompLauncher).

The launcher supports drag-and-drop and these arguments.

```text
Play Saros.exe [game folder, eboot.bin or .zar]
Play Saros.exe --gui
Play Saros.exe --game PATH --profile fast
Play Saros.exe --game PATH --profile reduced-detail
Play Saros.exe --game PATH [--build-dir PATH] [--fullscreen | --windowed]
Play Saros.exe --game PATH --prepare-only
Play Saros.exe --game PATH --check
Play Saros.exe --game "D:\Games\Saros" --in-place --preset 720p60 --aim controller
Play Saros.exe --game "E:\Games\Saros.zar" --fullscreen
```

On a single NTFS volume, the launcher hard-links large content files. On different volumes the default folder setup copies them. Use `--in-place` to link the original files, including across volumes. Cross-volume links require Windows Developer Mode or the symbolic-link privilege. The launcher writes the generated Windows images, project descriptor (if missing), command line, profile overlays and saves into its workspace.

### PC settings and controls

Click **PC Settings** in the pause menu or press **F2**. The game draws this page with its own pause-menu widgets. Click a category, a setting and its value. Choices save immediately. **Back** returns one level and **Resume** returns to gameplay. Opening the display-mode chooser keeps the current mode. The pause menu accepts mouse input with either camera input mode. **Key bindings** accepts keys and mouse buttons for individual actions and supports alternate bindings. Bindings and sensitivity change during play. Mouse look sends relative movement directly to the game camera. Keyboard actions use the controller action mapping. The game builds button prompts from the first binding at the next launch using the player's own UI font. Choose **Controller** in the launcher for the original prompts and both sticks. **Pause > Settings > Audio** has separate master, music, sound-effects and dialogue levels. **Exit to Desktop** closes the game from the pause menu.

The performance profiles prepare known shaders from the local game during startup. They also build optimized compute pipelines in the background while the existing pipeline draws the effect. Shaders encountered for the first time can still cause a hitch.

Borderless uses the Windows desktop resolution. Exclusive fullscreen requests the selected resolution and refresh rate through SDL. An unavailable exclusive mode falls back to the desktop. Windowed uses the selected client size. Presets include 1280 x 720, 1920 x 1080, 2560 x 1440, 2560 x 1080, 3440 x 1440, 3840 x 2160 and desktop resolution. The pause panel can save a resolution and display mode for the next launch. High frame limits and uncapped mode take full effect on restart. Uncapped removes the game FPS limit and runs the guest display clock at 360 Hz. Frame generation stays off.

Graphics options cover gameplay FOV, anti-aliasing, scene texture filtering, anisotropy, shadows, ambient occlusion and post-processing. Nearest, bilinear and trilinear change world and character texture groups. Original preserves authored filtering. The vignette option lowers tonemapper quality and can also affect grain and dithering. The panel marks settings that require restarting. Display choices live in `display.ini`, PC settings in `settings.ini`, and bindings in the installation's `play/anyps5-input.ini`. The **Language** option selects the default console language (`ANYPS5_LANGUAGE`), and `libSceVideoOut.prx` unlocks all 12 bundled voice dialogue languages and 21 UI/subtitle languages on `01.000.000` so they can be switched in **Pause > Settings > Audio** and on the first-run setup screen.

### Gameplay profiles

| Profile | Behavior |
| --- | --- |
| Performance | Default at 1440p. Native FXAA, ray tracing disabled and standard performance detail. |
| Fast | Adds the transient render-target refresh optimization at the same detail settings. |
| Fast · reduced detail | Adds coarser Nanite geometry and lower scene detail. |
| Classic | Uses the earlier renderer and display profile. Available at all resolutions and selected automatically at 720p. |

Switching profiles within one installation keeps the saves. Each renderer builds its shader cache during play. The CLI accepts `--profile auto|performance|fast|reduced-detail|classic`. [Native movement measurements](../experiments/renderer-nov30/README.md)

### ZArchive

Drop a ZArchive on the executable, put it in **Game Files**, or pass it to `--game`. The archive must contain the decrypted title at its root or inside `app0`. The launcher mounts it read-only for preparation and play. Original assets are linked into the workspace and read from the compressed archive on demand. Keep the archive at the selected path. This mode requires a local NTFS workspace, permission to create symbolic links, the x64 .NET 10 runtime, Dokan 2, and `tools/SimpleXisoDrive.exe` from the 1.6.0 Windows x64 ZIP. [SimpleXisoDrive 1.6.0](https://github.com/purelogiccode/SimpleXisoDrive/releases/tag/release_1.6.0) · [Dokan](https://github.com/dokan-dev/dokany/releases) · [.NET 10 runtime](https://dotnet.microsoft.com/download/dotnet/10.0)

### Identifying a dump

The reference PPSA07631 01.000.000 decrypted SELF has SHA-256 `e718e782207d811f18bf5b667e3f25dfc28f45e7a00e1392bf21eee254879b3b`. The bundled `tools/unwrap_self.py` reconstructs a 191,497,732-byte ELF with SHA-256 `7340d93dc9e90a3590c00c49c73b2f26373696b29afa214aeb6fffd80e7afc24`. The reference records identify the input bytes and conversion tool. The original console extraction method is undocumented.

The launcher accepts both the reference `01.000.000` dump and variant `01.000.000` or `01.005.002` dumps (including alternative SELF-unwrapped ELF layouts and relinker output variants). Reference `01.000.000` builds continue to verify every byte against the published 41-file SHA-256 manifest and enable the `01.000.000` native pause-menu, direct-mouse, dynamic-prompt, and language-unlock hooks. Variant and `01.005.002` builds validate the ELF64 structure and generated PE64 images, dynamically patch display initializers and device profiles, record local per-file SHA-256 receipts in `prepared.json` for `--check` verification, and disable `01.000.000`-specific address hooks so virtual-stick mouse input and pak settings run cleanly. [Issue #4](https://github.com/portingpete/Saros-Recomp/issues/4)

For v0.4.0 RC3, follow the [RC3 source and build instructions](../experiments/pc-kit-rc3/README.md).

## Building a kit

The packaging script accepts a manifest with flat host library filenames and their SHA-256 digests under `files`, a digest under `relinker_sha256`, and optional per-game launch variables under `environment`. Use the host and renderer notices for the particular binaries being assembled. Corresponding-source archives and their build instructions belong alongside the release. Pass the rebuilt performance renderer with `--performance-renderer` (apply [the AMD and shader-cache renderer patch](pc-renderer-amd-cache.patch) on top of the performance renderer source for AMD RDNA subgroup/LDS/TDR fixes and persistent auxiliary/GPL pipeline caching). Apply [the PC VideoOut patch](pc-videoout.patch) inside the November 30 host VideoOut source directory before running its existing build. Use the resulting module and its SHA-256 in the kit manifest. For the corrected relinker use `"guest_framing": "late-frame-pointer"` in the JSON manifest and supply the new `relinker_sha256`. The assembler also copies `recomplauncher.json` to the top of the kit for RecompLauncher integration. [Release-candidate source and build notes](../experiments/renderer-nov30/README.md) The v0.1.0 release contains the original developer kit.

The assembler checks the pinned Python, pywin32 and repak archives and the original LF-encoded unwrap script before extraction. Pass `--xiso release_1.6.0_win-x64.zip` to include the verified mount helper and its license. The assembler compiles the Windows entry point with MinGW and checks imports using the embedded interpreter.

| Packaging input | Source |
| --- | --- |
| Windows x64 embedded Python 3.13.17 | [Python embeddable ZIP](https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip) |
| pywin32 311, cp313, win_amd64 | [pywin32 release files](https://pypi.org/project/pywin32/311/#files) |
| repak CLI v0.2.3, x86_64 Windows MSVC | [repak release](https://github.com/trumank/repak/releases/tag/v0.2.3) |
| AnyPS5 unwrap script | [Pinned source](https://github.com/simnJS/AnyPS5/blob/35419f3c75ae73354fa551f52415cbd07c9c562c/tools/unwrap_self.py) |

```powershell
python windows/drop_in/assemble.py --help
```

Run the launcher regressions with the kit's `tools/python/python.exe -I -B windows/drop_in/test_compatibility.py` from this checkout. To include the two-mount archive test, set `SAROS_TEST_KIT` to the assembled kit and `ZARCHIVE_EXE` to the Exzap ZArchive writer.
