#include "graphics/host_gpu/renderer/upscaler/streamlineFg.h"

#include "common/logging/log.h"
#include "graphics/host_gpu/graphicContext.h"

#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <filesystem>
#include <mutex>

#if KYTY_PLATFORM == KYTY_PLATFORM_WINDOWS
#include <windows.h>
#include <vulkan/vulkan_win32.h>
#include <sl.h>
#include <sl_consts.h>
#include <sl_core_api.h>
#include <sl_dlss.h>
#include <sl_dlss_g.h>
#include <sl_pcl.h>
#include <sl_reflex.h>
#endif

namespace Libs::Graphics::StreamlineFg {

#if KYTY_PLATFORM == KYTY_PLATFORM_WINDOWS
namespace {

constexpr const char* kProjectId = "a10e2777-9818-4681-b625-25d71ae45d72";

using PFun_slDLSSSetOptions   = sl::Result(const sl::ViewportHandle& viewport, const sl::DLSSOptions& options);
using PFun_slDLSSGSetOptions  = sl::Result(const sl::ViewportHandle& viewport, const sl::DLSSGOptions& options);
using PFun_slDLSSGGetState    = sl::Result(const sl::ViewportHandle& viewport, sl::DLSSGState& state,
                                           const sl::DLSSGOptions* options);
using PFun_slReflexSetOptions = sl::Result(const sl::ReflexOptions& options);
using PFun_slReflexSleep      = sl::Result(const sl::FrameToken& frame);
using PFun_slPCLSetMarker     = sl::Result(sl::PCLMarker marker, const sl::FrameToken& frame);

HMODULE g_module = nullptr;

PFun_slInit*               g_slInit               = nullptr;
PFun_slShutdown*           g_slShutdown           = nullptr;
PFun_slGetNewFrameToken*   g_slGetNewFrameToken   = nullptr;
PFun_slSetConstants*       g_slSetConstants       = nullptr;
PFun_slSetTagForFrame*     g_slSetTagForFrame     = nullptr;
PFun_slEvaluateFeature*    g_slEvaluateFeature    = nullptr;
PFun_slGetFeatureFunction* g_slGetFeatureFunction = nullptr;

PFun_slDLSSSetOptions*     g_slDLSSSetOptions     = nullptr;
PFun_slDLSSGSetOptions*    g_slDLSSGSetOptions    = nullptr;
PFun_slDLSSGGetState*      g_slDLSSGGetState      = nullptr;
PFun_slReflexSetOptions*   g_slReflexSetOptions   = nullptr;
PFun_slReflexSleep*        g_slReflexSleep        = nullptr;
PFun_slPCLSetMarker*       g_slPCLSetMarker       = nullptr;

std::atomic<bool>     g_active {false};
std::atomic<bool>     g_dlss_configured {false};
std::atomic<bool>     g_dlssg_enabled {false};
std::mutex            g_mutex;
uint32_t                   g_frame_index {0};
std::deque<sl::FrameToken*> g_sim_token_queue;
sl::FrameToken*            g_sim_token {nullptr};
std::deque<sl::FrameToken*> g_token_queue;
sl::FrameToken*            g_present_token {nullptr};
std::wstring               g_plugin_dir;

void LogCallback(sl::LogType type, const char* msg) {
	if (msg == nullptr || *msg == '\0') return;
	if (type == sl::LogType::eError || type == sl::LogType::eWarn) {
		std::fprintf(stderr, "[Streamline] %s", msg);
		if (msg[std::strlen(msg) - 1] != '\n') std::fprintf(stderr, "\n");
		std::fflush(stderr);
	}
}

template <typename Fn>
bool LoadSym(Fn*& out, const char* name) {
	out = reinterpret_cast<Fn*>(reinterpret_cast<void*>(::GetProcAddress(g_module, name)));
	return out != nullptr;
}

sl::float4x4 Identity4x4() {
	sl::float4x4 m {};
	m.row[0] = {1.0f, 0.0f, 0.0f, 0.0f};
	m.row[1] = {0.0f, 1.0f, 0.0f, 0.0f};
	m.row[2] = {0.0f, 0.0f, 1.0f, 0.0f};
	m.row[3] = {0.0f, 0.0f, 0.0f, 1.0f};
	return m;
}

sl::Resource MakeVkResource(const Dlss::Resource& r, VkImageLayout layout, VkImageUsageFlags usage) {
	sl::Resource res(sl::ResourceType::eTex2d, static_cast<void*>(r.image), nullptr,
	                 static_cast<void*>(r.view), static_cast<uint32_t>(layout));
	res.width        = r.width;
	res.height       = r.height;
	res.nativeFormat = static_cast<uint32_t>(r.format);
	res.mipLevels    = 1;
	res.arrayLayers  = 1;
	res.flags        = 0;
	res.usage        = static_cast<uint32_t>(usage);
	return res;
}

} // namespace

PFN_vkGetInstanceProcAddr Load() {
	const char* fg_env = std::getenv("KYTY_DLSS_FG");
	if (fg_env == nullptr || fg_env[0] != '1') {
		return nullptr;
	}
	const char* dir_env = std::getenv("KYTY_STREAMLINE_FOLDER");
	if (dir_env == nullptr || dir_env[0] == '\0') {
		Log::WriteToConsoleAndLog("WARNING: Streamline: KYTY_STREAMLINE_FOLDER not set; DLSS-G disabled.\n");
		return nullptr;
	}
	const std::filesystem::path folder(dir_env);
	g_plugin_dir               = folder.wstring();
	const auto interposer_path = (folder / L"sl.interposer.dll").wstring();

	g_module = ::LoadLibraryW(interposer_path.c_str());
	if (g_module == nullptr) {
		Log::WriteToConsoleAndLog(
		    fmt::format("WARNING: Streamline: failed to load {} (err={}); DLSS-G disabled.\n",
		                (folder / "sl.interposer.dll").string(), ::GetLastError()));
		return nullptr;
	}

	if (!LoadSym(g_slInit, "slInit") || !LoadSym(g_slShutdown, "slShutdown") ||
	    !LoadSym(g_slGetNewFrameToken, "slGetNewFrameToken") ||
	    !LoadSym(g_slSetConstants, "slSetConstants") ||
	    !LoadSym(g_slSetTagForFrame, "slSetTagForFrame") ||
	    !LoadSym(g_slEvaluateFeature, "slEvaluateFeature") ||
	    !LoadSym(g_slGetFeatureFunction, "slGetFeatureFunction")) {
		Log::WriteToConsoleAndLog("WARNING: Streamline: missing core exports in sl.interposer.dll.\n");
		::FreeLibrary(g_module);
		g_module = nullptr;
		return nullptr;
	}

	auto gipa = reinterpret_cast<PFN_vkGetInstanceProcAddr>(
	    reinterpret_cast<void*>(::GetProcAddress(g_module, "vkGetInstanceProcAddr")));
	if (gipa == nullptr) {
		Log::WriteToConsoleAndLog("WARNING: Streamline: missing vkGetInstanceProcAddr in sl.interposer.dll.\n");
		::FreeLibrary(g_module);
		g_module = nullptr;
		return nullptr;
	}

	static const sl::Feature features[] = {sl::kFeatureDLSS, sl::kFeatureDLSS_G,
	                                       sl::kFeatureReflex, sl::kFeaturePCL};
	const wchar_t*           paths[]    = {g_plugin_dir.c_str()};

	sl::Preferences pref {};
	pref.showConsole        = false;
	pref.logLevel           = sl::LogLevel::eDefault;
	pref.pathsToPlugins     = paths;
	pref.numPathsToPlugins  = 1;
	pref.logMessageCallback = &LogCallback;
	pref.flags              = sl::PreferenceFlags::eDisableCLStateTracking |
	                          sl::PreferenceFlags::eUseFrameBasedResourceTagging;
	pref.featuresToLoad     = features;
	pref.numFeaturesToLoad  = 4;
	pref.engine             = sl::EngineType::eCustom;
	pref.engineVersion      = "1.0";
	pref.projectId          = kProjectId;
	pref.renderAPI          = sl::RenderAPI::eVulkan;

	const auto res = g_slInit(pref, sl::kSDKVersion);
	if (res != sl::Result::eOk) {
		Log::WriteToConsoleAndLog(
		    fmt::format("WARNING: Streamline: slInit failed (result={}); DLSS-G disabled.\n",
		                static_cast<int>(res)));
		::FreeLibrary(g_module);
		g_module = nullptr;
		return nullptr;
	}

	g_active.store(true, std::memory_order_release);
	Log::WriteToConsoleAndLog(fmt::format("Streamline: slInit succeeded from {}\n", folder.string()));
	return gipa;
}

void InitDevice(const GraphicContext&) {
	if (!g_active.load(std::memory_order_acquire)) {
		return;
	}
	void* fn = nullptr;
	if (g_slGetFeatureFunction(sl::kFeatureDLSS, "slDLSSSetOptions", fn) == sl::Result::eOk) {
		g_slDLSSSetOptions = reinterpret_cast<PFun_slDLSSSetOptions*>(fn);
	}
	if (g_slGetFeatureFunction(sl::kFeatureDLSS_G, "slDLSSGSetOptions", fn) == sl::Result::eOk) {
		g_slDLSSGSetOptions = reinterpret_cast<PFun_slDLSSGSetOptions*>(fn);
	}
	if (g_slGetFeatureFunction(sl::kFeatureDLSS_G, "slDLSSGGetState", fn) == sl::Result::eOk) {
		g_slDLSSGGetState = reinterpret_cast<PFun_slDLSSGGetState*>(fn);
	}
	if (g_slGetFeatureFunction(sl::kFeatureReflex, "slReflexSetOptions", fn) == sl::Result::eOk) {
		g_slReflexSetOptions = reinterpret_cast<PFun_slReflexSetOptions*>(fn);
	}
	if (g_slGetFeatureFunction(sl::kFeatureReflex, "slReflexSleep", fn) == sl::Result::eOk) {
		g_slReflexSleep = reinterpret_cast<PFun_slReflexSleep*>(fn);
	}
	if (g_slGetFeatureFunction(sl::kFeaturePCL, "slPCLSetMarker", fn) == sl::Result::eOk) {
		g_slPCLSetMarker = reinterpret_cast<PFun_slPCLSetMarker*>(fn);
	}

	if (g_slReflexSetOptions != nullptr) {
		sl::ReflexOptions reflex {};
		reflex.mode = sl::ReflexMode::eLowLatencyWithBoost;
		const auto r = g_slReflexSetOptions(reflex);
		Log::WriteToConsoleAndLog(
		    fmt::format("Streamline: Reflex LowLatency+Boost init result={}\n", static_cast<int>(r)));
	}

	Log::WriteToConsoleAndLog(fmt::format(
	    "Streamline: device ready (dlss={} dlssg={} reflex={} pcl={})\n",
	    g_slDLSSSetOptions != nullptr, g_slDLSSGSetOptions != nullptr,
	    g_slReflexSetOptions != nullptr, g_slPCLSetMarker != nullptr));
}

void DisableFeatures() {
	if (!g_active.load(std::memory_order_acquire)) {
		return;
	}
	std::lock_guard lock(g_mutex);
	const sl::ViewportHandle viewport(0);
	if (g_slDLSSGSetOptions != nullptr && g_dlssg_enabled.exchange(false, std::memory_order_acq_rel)) {
		sl::DLSSGOptions opts {};
		opts.mode = sl::DLSSGMode::eOff;
		g_slDLSSGSetOptions(viewport, opts);
	}
	if (g_slReflexSetOptions != nullptr) {
		sl::ReflexOptions reflex {};
		reflex.mode = sl::ReflexMode::eOff;
		g_slReflexSetOptions(reflex);
	}
	g_dlss_configured.store(false, std::memory_order_release);
	g_sim_token_queue.clear();
	g_sim_token = nullptr;
	g_token_queue.clear();
	g_present_token = nullptr;
}

void Shutdown() {
	if (!g_active.exchange(false, std::memory_order_acq_rel)) {
		return;
	}
	if (g_slShutdown != nullptr) {
		g_slShutdown();
	}
	if (g_module != nullptr) {
		::FreeLibrary(g_module);
		g_module = nullptr;
	}
}

bool Active() noexcept {
	return g_active.load(std::memory_order_acquire);
}

void ReplaceSurface(vk::Instance instance, vk::SurfaceKHR& surface) {
	if (!g_active.load(std::memory_order_acquire) || instance == nullptr) {
		return;
	}
	struct FindCtx {
		DWORD pid;
		HWND  hwnd;
		LONG  best_area;
	} ctx {::GetCurrentProcessId(), nullptr, 0};
	::EnumWindows(
	    [](HWND h, LPARAM lp) -> BOOL {
		    auto* c   = reinterpret_cast<FindCtx*>(lp);
		    DWORD pid = 0;
		    ::GetWindowThreadProcessId(h, &pid);
		    if (pid != c->pid || !::IsWindowVisible(h)) return TRUE;
		    RECT r {};
		    if (::GetClientRect(h, &r)) {
			    const LONG area = (r.right - r.left) * (r.bottom - r.top);
			    if (area > c->best_area) {
				    c->best_area = area;
				    c->hwnd      = h;
			    }
		    }
		    return TRUE;
	    },
	    reinterpret_cast<LPARAM>(&ctx));
	if (ctx.hwnd == nullptr) {
		Log::WriteToConsoleAndLog("WARNING: Streamline: could not find game HWND for vkCreateWin32SurfaceKHR.\n");
		return;
	}
	auto create_fn = reinterpret_cast<PFN_vkCreateWin32SurfaceKHR>(
	    VULKAN_HPP_DEFAULT_DISPATCHER.vkGetInstanceProcAddr(static_cast<VkInstance>(instance),
	                                                        "vkCreateWin32SurfaceKHR"));
	if (create_fn == nullptr) {
		Log::WriteToConsoleAndLog("WARNING: Streamline: vkCreateWin32SurfaceKHR not found.\n");
		return;
	}
	VkWin32SurfaceCreateInfoKHR ci {};
	ci.sType                = VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR;
	ci.hinstance            = ::GetModuleHandleW(nullptr);
	ci.hwnd                 = ctx.hwnd;
	VkSurfaceKHR sl_surface = VK_NULL_HANDLE;
	const VkResult vr       = create_fn(static_cast<VkInstance>(instance), &ci, nullptr, &sl_surface);
	if (vr != VK_SUCCESS || sl_surface == VK_NULL_HANDLE) {
		Log::WriteToConsoleAndLog(fmt::format("WARNING: Streamline: vkCreateWin32SurfaceKHR failed ({}).\n",
		                                      static_cast<int>(vr)));
		return;
	}
	if (surface != nullptr) {
		instance.destroySurfaceKHR(surface, nullptr);
	}
	surface = vk::SurfaceKHR(sl_surface);
	Log::WriteToConsoleAndLog(fmt::format("Streamline: recreated Win32 VkSurfaceKHR for HWND=0x{:x}\n",
	                                      reinterpret_cast<uintptr_t>(ctx.hwnd)));
}

void OnGuestFrameStart() {
	if (!g_active.load(std::memory_order_acquire) || g_slGetNewFrameToken == nullptr) return;
	sl::FrameToken* next_token = nullptr;
	{
		std::lock_guard lock(g_mutex);
		if (g_sim_token != nullptr && g_slPCLSetMarker != nullptr) {
			g_slPCLSetMarker(sl::PCLMarker::eSimulationEnd, *g_sim_token);
		}
		const uint32_t frame_id = ++g_frame_index;
		if (g_slGetNewFrameToken(next_token, &frame_id) != sl::Result::eOk || next_token == nullptr) {
			return;
		}
	}
	static const bool reflex_sleep_on = [] {
		const char* v = std::getenv("KYTY_REFLEX_SLEEP");
		return v == nullptr || v[0] != '0';
	}();
	if (reflex_sleep_on && g_slReflexSleep != nullptr) {
		g_slReflexSleep(*next_token);
	}
	std::lock_guard lock(g_mutex);
	if (g_slPCLSetMarker != nullptr) {
		g_slPCLSetMarker(sl::PCLMarker::eSimulationStart, *next_token);
	}
	g_sim_token = next_token;
	while (g_sim_token_queue.size() >= 2) {
		g_sim_token_queue.pop_front();
	}
	g_sim_token_queue.push_back(next_token);
}

bool EvaluateDlssAndFg(vk::CommandBuffer command, const Pssr::Request& request,
                       const Dlss::Inputs& inputs, bool reset) {
	if (!g_active.load(std::memory_order_acquire) || g_slDLSSSetOptions == nullptr ||
	    g_slEvaluateFeature == nullptr) {
		return false;
	}
	std::lock_guard lock(g_mutex);

	sl::FrameToken* token = nullptr;
	if (!g_sim_token_queue.empty()) {
		token = g_sim_token_queue.front();
		g_sim_token_queue.pop_front();
	} else {
		const uint32_t frame_id = ++g_frame_index;
		if (g_slGetNewFrameToken(token, &frame_id) != sl::Result::eOk || token == nullptr) {
			return false;
		}
	}
	// FIFO queue prevents Frame N+1 on kytyGpuExecute from clobbering Frame N's token
	// before FlipCompletionThread runs BeforePresent()/AfterPresent().
	// Cap at 2 so tokens never age past Streamline's 3-frame constant ring.
	while (g_token_queue.size() >= 2) {
		g_token_queue.pop_front();
	}
	g_token_queue.push_back(token);

	if (g_slPCLSetMarker != nullptr) {
		g_slPCLSetMarker(sl::PCLMarker::eRenderSubmitStart, *token);
	}

	const sl::ViewportHandle viewport(0);

	sl::Constants consts {};
	consts.cameraViewToClip       = Identity4x4();
	consts.clipToCameraView       = Identity4x4();
	consts.clipToPrevClip         = Identity4x4();
	consts.prevClipToClip         = Identity4x4();
	consts.jitterOffset           = {request.jitter[0], request.jitter[1]};
	consts.mvecScale              = {request.width > 0 ? request.motion_scale[0] / static_cast<float>(request.width) : 1.0f,
	                                 request.height > 0 ? request.motion_scale[1] / static_cast<float>(request.height) : 1.0f};
	consts.cameraPinholeOffset    = {0.0f, 0.0f};
	consts.cameraPos              = {0.0f, 0.0f, 0.0f};
	consts.cameraUp               = {0.0f, 0.0f, 1.0f};
	consts.cameraRight            = {1.0f, 0.0f, 0.0f};
	consts.cameraFwd              = {0.0f, 1.0f, 0.0f};
	consts.cameraNear             = 10.0f;
	consts.cameraFar              = 100000.0f;
	consts.cameraFOV              = 1.22173f;
	consts.cameraAspectRatio      = inputs.output.height > 0
	                                    ? static_cast<float>(inputs.output.width) / static_cast<float>(inputs.output.height)
	                                    : 16.0f / 9.0f;
	consts.depthInverted          = sl::Boolean::eTrue;
	consts.cameraMotionIncluded   = sl::Boolean::eTrue;
	consts.motionVectors3D        = sl::Boolean::eFalse;
	consts.reset                  = reset ? sl::Boolean::eTrue : sl::Boolean::eFalse;
	consts.orthographicProjection = sl::Boolean::eFalse;
	consts.motionVectorsDilated   = sl::Boolean::eFalse;
	consts.motionVectorsJittered  = sl::Boolean::eFalse;
	g_slSetConstants(consts, *token, viewport);

	sl::Resource depth_res = MakeVkResource(
	    inputs.depth, VK_IMAGE_LAYOUT_GENERAL,
	    VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT);
	sl::Resource mv_res = MakeVkResource(
	    inputs.motion, VK_IMAGE_LAYOUT_GENERAL,
	    VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT);
	sl::Resource color_in_res = MakeVkResource(
	    inputs.color, VK_IMAGE_LAYOUT_GENERAL,
	    VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT);
	sl::Resource color_out_res = MakeVkResource(
	    inputs.output, VK_IMAGE_LAYOUT_GENERAL,
	    VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT);
	const sl::Extent render_ext {request.y, request.x, request.width, request.height};
	const sl::Extent output_ext {0, 0, inputs.output.width, inputs.output.height};

	sl::ResourceTag tags[4] = {
	    sl::ResourceTag {&depth_res, sl::kBufferTypeDepth, sl::ResourceLifecycle::eOnlyValidNow, &render_ext},
	    sl::ResourceTag {&mv_res, sl::kBufferTypeMotionVectors, sl::ResourceLifecycle::eOnlyValidNow, &render_ext},
	    sl::ResourceTag {&color_in_res, sl::kBufferTypeScalingInputColor, sl::ResourceLifecycle::eOnlyValidNow, &render_ext},
	    sl::ResourceTag {&color_out_res, sl::kBufferTypeScalingOutputColor, sl::ResourceLifecycle::eOnlyValidNow, &output_ext},
	};
	g_slSetTagForFrame(*token, viewport, tags, 4u, static_cast<VkCommandBuffer>(command));

	if (!g_dlss_configured.exchange(true, std::memory_order_acq_rel)) {
		if (g_slReflexSetOptions != nullptr) {
			sl::ReflexOptions reflex {};
			reflex.mode = sl::ReflexMode::eLowLatencyWithBoost;
			g_slReflexSetOptions(reflex);
		}
		sl::DLSSPreset preset = sl::DLSSPreset::ePresetM;
		if (const char* p = std::getenv("KYTY_DLSS_PRESET"); p != nullptr && p[0] >= 'A' && p[0] <= 'O') {
			preset = static_cast<sl::DLSSPreset>(p[0] - 'A' + 1);
		}
		sl::DLSSOptions dlss_opts {};
		dlss_opts.mode                   = sl::DLSSMode::eMaxQuality;
		dlss_opts.outputWidth            = inputs.output.width;
		dlss_opts.outputHeight           = inputs.output.height;
		dlss_opts.preExposure            = 1.0f;
		dlss_opts.colorBuffersHDR        = sl::Boolean::eTrue;
		dlss_opts.useAutoExposure        = sl::Boolean::eTrue;
		dlss_opts.qualityPreset          = preset;
		dlss_opts.balancedPreset         = preset;
		dlss_opts.performancePreset      = preset;
		dlss_opts.ultraPerformancePreset = preset;
		dlss_opts.dlaaPreset             = preset;
		const auto r = g_slDLSSSetOptions(viewport, dlss_opts);
		Log::WriteToConsoleAndLog(fmt::format(
		    "Streamline: DLSS-SR Quality configured ({}x{} -> {}x{}, preset={}, autoExp=true, result={})\n",
		    request.width, request.height, inputs.output.width, inputs.output.height,
		    static_cast<uint32_t>(preset), static_cast<int>(r)));
	}

	const sl::BaseStructure* eval_inputs[] = {&viewport};
	const auto eval_res = g_slEvaluateFeature(sl::kFeatureDLSS, *token, eval_inputs, 1,
	                                          static_cast<VkCommandBuffer>(command));
	if (eval_res != sl::Result::eOk) {
		static std::atomic<bool> logged_err {false};
		if (!logged_err.exchange(true, std::memory_order_relaxed)) {
			Log::WriteToConsoleAndLog(fmt::format(
			    "WARNING: Streamline: slEvaluateFeature(DLSS) failed (result={})\n",
			    static_cast<int>(eval_res)));
		}
		return false;
	}

	if (g_slDLSSGSetOptions != nullptr && !g_dlssg_enabled.exchange(true, std::memory_order_acq_rel)) {
		uint32_t req_mult = 2;
		if (const char* mult_env = std::getenv("KYTY_DLSS_FG_MULT"); mult_env != nullptr && mult_env[0] != '\0') {
			const unsigned long parsed = std::strtoul(mult_env, nullptr, 10);
			if (parsed >= 2 && parsed <= 4) req_mult = static_cast<uint32_t>(parsed);
		}
		uint32_t num_gen = req_mult - 1u; // 1 = 2x, 2 = 3x, 3 = 4x
		sl::DLSSGOptions opts {};
		opts.mode                 = sl::DLSSGMode::eOn;
		opts.numFramesToGenerate  = num_gen;
		opts.queueParallelismMode = sl::DLSSGQueueParallelismMode::eBlockNoClientQueues;
		opts.mvecDepthWidth       = request.width;
		opts.mvecDepthHeight     = request.height;
		opts.colorWidth          = inputs.output.width;
		opts.colorHeight         = inputs.output.height;
		opts.mvecBufferFormat    = static_cast<uint32_t>(inputs.motion.format);
		opts.depthBufferFormat   = static_cast<uint32_t>(inputs.depth.format);
		uint32_t max_gen = 1u;
		if (g_slDLSSGGetState != nullptr) {
			sl::DLSSGState st {};
			if (g_slDLSSGGetState(viewport, st, &opts) == sl::Result::eOk && st.numFramesToGenerateMax >= 1u) {
				max_gen = st.numFramesToGenerateMax;
			}
		}
		if (opts.numFramesToGenerate > max_gen) {
			opts.numFramesToGenerate = max_gen;
		}
		const auto r = g_slDLSSGSetOptions(viewport, opts);
		Log::WriteToConsoleAndLog(fmt::format(
		    "Streamline: DLSS-G {}x enabled (requested {}x, GPU max {}x, {}x{} -> {}x{}, result={})\n",
		    opts.numFramesToGenerate + 1u, req_mult, max_gen + 1u,
		    request.width, request.height, inputs.output.width, inputs.output.height,
		    static_cast<int>(r)));
	}

	if (g_slPCLSetMarker != nullptr) {
		g_slPCLSetMarker(sl::PCLMarker::eRenderSubmitEnd, *token);
	}
	return true;
}

void BeforePresent() {
	if (!g_active.load(std::memory_order_acquire)) return;
	std::lock_guard lock(g_mutex);
	if (!g_token_queue.empty()) {
		g_present_token = g_token_queue.front();
		g_token_queue.pop_front();
	} else if (g_slGetNewFrameToken != nullptr) {
		uint32_t fi = ++g_frame_index;
		g_present_token = nullptr;
		g_slGetNewFrameToken(g_present_token, &fi);
	}
	if (g_present_token != nullptr && g_slPCLSetMarker != nullptr) {
		g_slPCLSetMarker(sl::PCLMarker::ePresentStart, *g_present_token);
	}
}

void AfterPresent() {
	if (!g_active.load(std::memory_order_acquire)) return;
	sl::FrameToken* token = nullptr;
	uint32_t        frame_now = 0;
	{
		std::lock_guard lock(g_mutex);
		token           = g_present_token;
		g_present_token = nullptr;
		frame_now       = g_frame_index;
		if (token != nullptr && g_slPCLSetMarker != nullptr) {
			g_slPCLSetMarker(sl::PCLMarker::ePresentEnd, *token);
		}
	}
	static auto     last_log   = std::chrono::steady_clock::now();
	static uint32_t last_frame = 0;
	const auto      now        = std::chrono::steady_clock::now();
	const auto      elapsed_ms = std::chrono::duration_cast<std::chrono::milliseconds>(now - last_log).count();
	if (elapsed_ms >= 5000) {
		const uint32_t df       = frame_now - last_frame;
		const double   base_fps = static_cast<double>(df) * 1000.0 / static_cast<double>(elapsed_ms);
		uint32_t       gen      = 0;
		if (g_slDLSSGGetState != nullptr) {
			sl::DLSSGState st {};
			if (g_slDLSSGGetState(sl::ViewportHandle(0), st, nullptr) == sl::Result::eOk) {
				gen = st.numFramesActuallyPresented;
			}
		}
		Log::WriteToConsoleAndLog(fmt::format(
		    "Streamline: base_fps={:.1f} dlssg_presented_per_frame={} est_output_fps={:.1f}\n",
		    base_fps, gen, base_fps * static_cast<double>(gen > 0 ? gen : 1u)));
		last_log   = now;
		last_frame = frame_now;
	}
}

#else

PFN_vkGetInstanceProcAddr Load() { return nullptr; }
void InitDevice(const GraphicContext&) {}
void Shutdown() {}
bool Active() noexcept { return false; }
void ReplaceSurface(vk::Instance, vk::SurfaceKHR&) {}
bool EvaluateDlssAndFg(vk::CommandBuffer, const Pssr::Request&, const Dlss::Inputs&, bool) { return false; }
void OnGuestFrameStart() {}
void BeforePresent() {}
void AfterPresent() {}

#endif

} // namespace Libs::Graphics::StreamlineFg
