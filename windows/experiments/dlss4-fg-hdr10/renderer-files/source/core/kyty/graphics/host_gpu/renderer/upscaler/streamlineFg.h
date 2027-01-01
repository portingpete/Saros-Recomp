#ifndef EMULATOR_SRC_GRAPHICS_HOST_GPU_RENDERER_UPSCALER_STREAMLINE_FG_H_
#define EMULATOR_SRC_GRAPHICS_HOST_GPU_RENDERER_UPSCALER_STREAMLINE_FG_H_

#include "graphics/guest_gpu/pssr.h"
#include "graphics/host_gpu/renderer/upscaler/dlss.h"
#include "graphics/host_gpu/vulkanCommon.h"

namespace Libs::Graphics {
struct GraphicContext;
}

namespace Libs::Graphics::StreamlineFg {

// Loads sl.interposer.dll and calls slInit() if KYTY_DLSS_FG=1 and KYTY_STREAMLINE_FOLDER is set.
// Returns Streamline's vkGetInstanceProcAddr if active, or nullptr to use native Vulkan.
[[nodiscard]] PFN_vkGetInstanceProcAddr Load();

// Initializes DLSS-G + Reflex feature functions after VkDevice creation.
void InitDevice(const GraphicContext& graphics);

// Disables DLSS-G and Reflex before swapchain/device teardown (must run before vkDestroySwapchainKHR).
void DisableFeatures();

// Shuts down Streamline after vkDestroyInstance().
void Shutdown();

[[nodiscard]] bool Active() noexcept;

// Replaces an externally created VkSurfaceKHR (e.g. from SDL2) with one created through
// sl.interposer.dll's vkCreateWin32SurfaceKHR so sl.dlss_g knows the surface -> HWND mapping.
void ReplaceSurface(vk::Instance instance, vk::SurfaceKHR& surface);

// Called inside the PSSR command buffer to run Streamline DLSS-SR (Preset M)
// AND tag Depth + MotionVectors for Streamline DLSS-G 2x Frame Generation.
[[nodiscard]] bool EvaluateDlssAndFg(vk::CommandBuffer command, const Pssr::Request& request,
                                     const Dlss::Inputs& inputs, bool reset);

// Called on the guest thread at each frame boundary (GuestGpu::SuspendPoint) for true
// NVIDIA Reflex Low Latency pacing (eSimulationEnd -> slReflexSleep -> eSimulationStart).
void OnGuestFrameStart();

// Called around vkQueuePresentKHR in Swapchain::Present() for Reflex/PCL markers + pacing.
void BeforePresent();
void AfterPresent();

}

#endif
