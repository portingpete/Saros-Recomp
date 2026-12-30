# Renderer Bug Fixes & ReBAR Performance Improvements (RC3 → RC4 Candidate)

Standalone Kyty Vulkan renderer bug fixes and GPU/CPU optimizations — independent of upscaler or launcher choice (verified on Windows 11 + AMD Ryzen 9 9950X3D + NVIDIA RTX 4090, `PPSA07631` `01.005.002`, 2560×1440 PS5 Pro Epic + HWRT, zero visual downgrades).

## Summary of Measured Gains
| Metric | RC3 Baseline | After |
|---|---:|---:|
| **Base Render FPS** | `~26.2 FPS` | **`36.4 FPS` (+39%)** |
| **RTX 4090 `scatter_upload`** | `3.5–5.6 ms/frame` | **`0.14–0.20 ms/frame` (-97%)** |
| **RTX 4090 `active` GPU time** | `28–37 ms/frame` | **`19.0–23.5 ms/frame`** |
| **`exec fault in dispatch`** | `11.6 ms/frame` | **`0.37 ms/frame` (-96.8%)** |
| **`lane protects`** | `14.5 ms/frame` | **`7.62 ms/frame` (-47.5%)** |
| **1-Frame Character Invisible Flicker** | Present | **Fixed permanently** |

---

## Included Changes (`renderer-files/` mirrors the RC3 Windows renderer source tree)

### 1. Fix 1-Frame Full-Character Invisible Flicker (Vulkan Sync Bug)
- **Files:** `renderCompute.cpp`, `tableXpr.inc`, `render.h`, `descriptors.cpp`
- **Root Cause:** After a compute skinning pass (`GPUSkinCache`) wrote skinned character vertices (`m_deferred_barrier_has_writes = true`), a subsequent read-only compute dispatch ran `NarrowComputeBarrier(COMPUTE → COMPUTE)` and cleared `m_deferred_barrier_has_writes = false`. Because `NarrowComputeBarrier` only makes writes visible to `eComputeShader` (not `eVertexInput` / `eAllGraphics`), `FlushDeferredDispatchBarrier()` skipped cache invalidation before the character draw, causing vertex fetch to read stale/zeroed vertices for 1 frame.
- **Fix:** Stop clearing `m_deferred_barrier_has_writes` after `NarrowComputeBarrier`; only clear it when a full `COMPUTE → ALL_COMMANDS` barrier runs. Also eliminate duplicate `fresh` `ALL_COMMANDS → COMPUTE` barriers on compute-only queue switches.

### 2. 512 MiB ReBAR VRAM Staging + 4× PCIe-MLP `buffer_scatter.comp` + Narrowed Barriers
- **Files:** `streamBuffer.cpp`, `buffer_scatter.comp`, `bufferCache.cpp`, `imageTransferBarrier.h`
- **Change:**
  - Allocate `MemoryUsage::Upload` (`m_staging_buffer`) with `VMA_MEMORY_USAGE_AUTO_PREFER_DEVICE` (`KYTY_REBAR_STAGING`, default ON; automatically falls back to host RAM if ReBAR is unavailable). Moves staging reads from 22 GB/s PCIe into 1,008 GB/s GDDR6X VRAM, slashing `scatter_upload` from **`4.5 ms → 0.16 ms`** (-97%).
  - Upgrade `buffer_scatter.comp` to 16 KiB workgroups (`ScatterJobBytes`), 4×-unrolled `uvec4` loads for memory-level parallelism, and head/tail dword peeling for same-mod-16 alignment; route single-buffer batches through ReBAR scatter.
  - Narrow `RecordBufferUpload`, `FlushUploadBatch`, and `ImageTransfer::Record` barriers away from `eAllCommands` to explicit producer/consumer stages.

### 3. SPIR-V Recompiler Read-Only Constant Cache & L1 Coherency Fix
- **Files:** `spirvEmitterModule.cpp`, `ShaderInfoCollection.cpp`, `SpirvLoopFuel.h`
- **Change:**
  - Decorate read-only internal SSBOs `shader_data` and `flattened_srt` with `spv::DecorationNonWritable` so NVIDIA's compiler can use the read-only constant cache (`LDG.E.CONSTANT`).
  - Remove redundant `info.coherent_buffers |= memory.coherent` in the BDA/FLAT/GLOBAL branch of `ShaderInfoCollection.cpp` (`EmitBdaPointerLoad` already emits per-access `DecorationCoherent` + `MemoryAccessVolatileMask`; setting `info.coherent_buffers` forced L1-bypassing `LDG.E.CG` on all bound `buffers[]`).

### 4. `SortCountPlan` (`01.005.002`) + Startup Compute-Hang Guard + AVX2 Kept-Busy Page-Hash Skip
- **Files:** `sortCountPlan.h`, `renderCompute.cpp`, `regionManager.h`, `memoryTracker.h`, `bufferCache.h`, `bufferCache.cpp`, `commandScheduler.cpp`
- **Change:**
  - Update `SortCountPlan` for `01.005.002` (`spirv_words == 4532`, tight per-stage `MaxRecordsForStages(1..15)`, stack-local `ResourceSnapshot` to prevent in-place mutation, drain `HostCopyQueue` instead of rejecting). Drops `exec fault in dispatch` from `11.6 → 0.37 ms/frame`.
  - Disable skipping compute shaders while compiling (`AsyncComputeCandidate`/`LeftOutWhileCompiling` return `false`) to prevent startup TDR hangs.
  - Add 128-bit AVX2 kept-busy page-hash skip (`SkipUnchangedKeptPage`) skipping ~80 GB of unchanged pages per run, enable `BdaDirtyRegions` filtering, and sort/coalesce `deferred_protects`.
