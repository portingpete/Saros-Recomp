# Saros PC Kit v0.4.0 RC3

The portable kit includes the December 8 compute compilation handoff, VideoOut frame pacing, the guest read/write lock fast path, and the prologue movie player's deferred decoder cleanup. It also includes the AMD and shader-cache fixes and the bundled-language support from the Windows launcher branch. The renderer translates the player's own shaders at runtime. The local development build additionally embedded pretranslated replacement programs and used a warmed, machine-specific cache.

A local development test stopped producing frames about 34 seconds into a prologue route while the process stayed open. The cause remains unresolved. The November 30 benchmark figures on the project page describe the earlier development renderer.

## Rebuild RC3

Start from fresh copies of the [v0.2.0 source archives](https://github.com/portingpete/Saros-Recomp/releases/tag/v0.2.0-windows-drop-in). Each patch in this directory applies directly to its specified base. Run `git -c core.autocrlf=false apply --whitespace=nowarn <absolute-patch-path>` from the stated directory.

1. Extract **Saros-Windows-Renderer-Source.zip**. Verify the extracted source using its `verify_source.py`, then apply [renderer.patch](renderer.patch) at the archive root. Run its `build.py` with the LLVM-MinGW, CMake, Ninja and glslang inputs described in the [renderer build guide](../renderer-nov27/README.md). Use the resulting `build/kyty_gpu.prx` for the performance profile.
2. Extract **Saros-Windows-Host-Source.zip**. Follow its `SOURCE-BUILD.md` to run `sources/prepare-host-source.py`. Apply [host.patch](host.patch) inside the resulting `src` directory before compiling the libc, libkernel and native AVPlayer targets. Use the base host kit for the other unchanged modules.
3. Apply [videoout.patch](videoout.patch) in the host archive's `sources/videoout-rebuild` directory. Run its `build.py --compiler-bin <WinLibs-bin> --output <output-dir>` and use that VideoOut module.
4. Use the Classic renderer from the base kit. For the relinker, follow step 4 of the [November 30 instructions](../renderer-nov30/README.md#rebuild-from-the-published-sources).
5. Follow the [Windows kit assembly instructions](../../drop_in/README.md#building-a-kit) with [release-manifest.json](release-manifest.json) and the performance renderer produced in step 1. The manifest identifies the shipped binaries. For independently compiled binaries, supply their actual digests to the assembler.
