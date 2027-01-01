// Native Win32 WebView2 Host for SAROS PC Launcher
// Zero Edge browser chrome, zero CMD windows, single-instance native Win11 dark app.
#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <dwmapi.h>
#include <objbase.h>
#include <shellapi.h>
#include <shlwapi.h>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#include <algorithm>

#ifndef DWMWA_USE_IMMERSIVE_DARK_MODE
#define DWMWA_USE_IMMERSIVE_DARK_MODE 20
#endif

static const wchar_t* kWindowClass = L"SarosPCLauncherNativeWnd";
static const wchar_t* kWindowTitle = L"SAROS \x2014 PC Launcher";
static const wchar_t* kMutexName   = L"Local\\SarosPCLauncherSingleInstance";

// Minimal COM interface declarations matching Microsoft WebView2.h vtable layout
struct ICoreWebView2Settings : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE get_IsScriptEnabled(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_IsScriptEnabled(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_IsWebMessageEnabled(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_IsWebMessageEnabled(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_AreDefaultScriptDialogsEnabled(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_AreDefaultScriptDialogsEnabled(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_IsStatusBarEnabled(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_IsStatusBarEnabled(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_AreDevToolsEnabled(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_AreDevToolsEnabled(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_AreDefaultContextMenusEnabled(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_AreDefaultContextMenusEnabled(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_AreHostObjectsAllowed(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_AreHostObjectsAllowed(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_IsZoomControlEnabled(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_IsZoomControlEnabled(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_IsBuiltInErrorPageEnabled(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_IsBuiltInErrorPageEnabled(BOOL) = 0;
};

struct ICoreWebView2 : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE get_Settings(ICoreWebView2Settings**) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_Source(LPWSTR*) = 0;
    virtual HRESULT STDMETHODCALLTYPE Navigate(LPCWSTR) = 0;
};

struct ICoreWebView2Controller : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE get_IsVisible(BOOL*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_IsVisible(BOOL) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_Bounds(RECT*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_Bounds(RECT) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_ZoomFactor(double*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_ZoomFactor(double) = 0;
    virtual HRESULT STDMETHODCALLTYPE add_ZoomFactorChanged(void*, void*) = 0;
    virtual HRESULT STDMETHODCALLTYPE remove_ZoomFactorChanged(long long) = 0;
    virtual HRESULT STDMETHODCALLTYPE SetBoundsAndZoomFactor(RECT, double) = 0;
    virtual HRESULT STDMETHODCALLTYPE MoveFocus(int) = 0;
    virtual HRESULT STDMETHODCALLTYPE add_MoveFocusRequested(void*, void*) = 0;
    virtual HRESULT STDMETHODCALLTYPE remove_MoveFocusRequested(long long) = 0;
    virtual HRESULT STDMETHODCALLTYPE add_GotFocus(void*, void*) = 0;
    virtual HRESULT STDMETHODCALLTYPE remove_GotFocus(long long) = 0;
    virtual HRESULT STDMETHODCALLTYPE add_LostFocus(void*, void*) = 0;
    virtual HRESULT STDMETHODCALLTYPE remove_LostFocus(long long) = 0;
    virtual HRESULT STDMETHODCALLTYPE add_AcceleratorKeyPressed(void*, void*) = 0;
    virtual HRESULT STDMETHODCALLTYPE remove_AcceleratorKeyPressed(long long) = 0;
    virtual HRESULT STDMETHODCALLTYPE get_ParentWindow(HWND*) = 0;
    virtual HRESULT STDMETHODCALLTYPE put_ParentWindow(HWND) = 0;
    virtual HRESULT STDMETHODCALLTYPE NotifyParentWindowPositionChanged() = 0;
    virtual HRESULT STDMETHODCALLTYPE Close() = 0;
    virtual HRESULT STDMETHODCALLTYPE get_CoreWebView2(ICoreWebView2**) = 0;
};

struct ICoreWebView2CreateCoreWebView2ControllerCompletedHandler : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE Invoke(HRESULT, ICoreWebView2Controller*) = 0;
};

struct ICoreWebView2Environment : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE CreateCoreWebView2Controller(
        HWND, ICoreWebView2CreateCoreWebView2ControllerCompletedHandler*) = 0;
};

struct ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE Invoke(HRESULT, ICoreWebView2Environment*) = 0;
};

using CreateWebViewEnvInternalFn = HRESULT(STDAPICALLTYPE*)(
    bool, int, PCWSTR, IUnknown*,
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler*);

static HWND                     g_hwnd       = nullptr;
static ICoreWebView2Controller* g_controller = nullptr;
static ICoreWebView2*           g_webview    = nullptr;
static std::wstring             g_url;

struct ControllerHandler : ICoreWebView2CreateCoreWebView2ControllerCompletedHandler {
    LONG ref = 1;
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID, void** ppv) override {
        *ppv = this; AddRef(); return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&ref); }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG r = InterlockedDecrement(&ref);
        if (r == 0) delete this;
        return r;
    }
    HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, ICoreWebView2Controller* ctrl) override {
        if (FAILED(hr) || !ctrl) return S_OK;
        g_controller = ctrl;
        g_controller->AddRef();
        g_controller->get_CoreWebView2(&g_webview);
        if (g_webview) {
            ICoreWebView2Settings* settings = nullptr;
            if (SUCCEEDED(g_webview->get_Settings(&settings)) && settings) {
                settings->put_IsStatusBarEnabled(FALSE);
                settings->put_AreDevToolsEnabled(FALSE);
                settings->put_AreDefaultContextMenusEnabled(FALSE);
                settings->put_IsZoomControlEnabled(FALSE);
                settings->put_IsBuiltInErrorPageEnabled(FALSE);
                settings->Release();
            }
            RECT rc {};
            GetClientRect(g_hwnd, &rc);
            g_controller->put_Bounds(rc);
            g_controller->put_IsVisible(TRUE);
            g_webview->Navigate(g_url.c_str());
        }
        return S_OK;
    }
};

struct EnvHandler : ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler {
    LONG ref = 1;
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID, void** ppv) override {
        *ppv = this; AddRef(); return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&ref); }
    ULONG STDMETHODCALLTYPE Release() override {
        ULONG r = InterlockedDecrement(&ref);
        if (r == 0) delete this;
        return r;
    }
    HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, ICoreWebView2Environment* env) override {
        if (FAILED(hr) || !env) return S_OK;
        auto* ch = new ControllerHandler();
        env->CreateCoreWebView2Controller(g_hwnd, ch);
        ch->Release();
        return S_OK;
    }
};

static std::wstring FindEmbeddedWebViewDll() {
    const wchar_t* roots[] = {
        L"C:\\Program Files (x86)\\Microsoft\\EdgeWebView\\Application",
        L"C:\\Program Files\\Microsoft\\EdgeWebView\\Application",
    };
    for (const wchar_t* root : roots) {
        std::wstring pattern = std::wstring(root) + L"\\*";
        WIN32_FIND_DATAW fd {};
        HANDLE h = FindFirstFileW(pattern.c_str(), &fd);
        if (h == INVALID_HANDLE_VALUE) continue;
        std::vector<std::wstring> versions;
        do {
            if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) &&
                fd.cFileName[0] >= L'0' && fd.cFileName[0] <= L'9') {
                std::wstring dll = std::wstring(root) + L"\\" + fd.cFileName + L"\\EBWebView\\x64\\EmbeddedBrowserWebView.dll";
                if (GetFileAttributesW(dll.c_str()) != INVALID_FILE_ATTRIBUTES) {
                    versions.push_back(dll);
                }
            }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
        if (!versions.empty()) {
            std::sort(versions.begin(), versions.end());
            return versions.back();
        }
    }
    return L"";
}

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_SIZE:
        if (g_controller) {
            RECT rc {};
            GetClientRect(hwnd, &rc);
            g_controller->put_Bounds(rc);
        }
        return 0;
    case WM_MOVE:
        if (g_controller) g_controller->NotifyParentWindowPositionChanged();
        return 0;
    case WM_DESTROY:
        if (g_controller) { g_controller->Close(); g_controller->Release(); g_controller = nullptr; }
        if (g_webview) { g_webview->Release(); g_webview = nullptr; }
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE, PWSTR, int) {
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argc < 3) {
        if (argv) LocalFree(argv);
        return 1;
    }
    g_url = argv[1];
    std::wstring userDataDir = argv[2];
    std::wstring iconPath = (argc >= 4) ? argv[3] : L"";
    LocalFree(argv);

    SetProcessDPIAware();
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);

    HICON hIconBig = nullptr, hIconSmall = nullptr;
    if (!iconPath.empty()) {
        ExtractIconExW(iconPath.c_str(), 0, &hIconBig, &hIconSmall, 1);
    }

    WNDCLASSEXW wc {};
    wc.cbSize        = sizeof(wc);
    wc.lpfnWndProc   = WndProc;
    wc.hInstance     = hInst;
    wc.lpszClassName = kWindowClass;
    wc.hCursor       = LoadCursorW(nullptr, IDC_ARROW);
    wc.hbrBackground = CreateSolidBrush(RGB(10, 11, 15));
    wc.hIcon         = hIconBig;
    wc.hIconSm       = hIconSmall;
    RegisterClassExW(&wc);

    int w = 1180, h = 760;
    int sw = GetSystemMetrics(SM_CXSCREEN);
    int sh = GetSystemMetrics(SM_CYSCREEN);
    int x = (sw - w) / 2;
    int y = (sh - h) / 2;

    g_hwnd = CreateWindowExW(
        0, kWindowClass, kWindowTitle,
        WS_OVERLAPPEDWINDOW,
        x, y, w, h,
        nullptr, nullptr, hInst, nullptr);
    if (!g_hwnd) return 2;

    BOOL dark = TRUE;
    DwmSetWindowAttribute(g_hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, &dark, sizeof(dark));
    ShowWindow(g_hwnd, SW_SHOW);
    UpdateWindow(g_hwnd);

    std::wstring dllPath = FindEmbeddedWebViewDll();
    if (dllPath.empty()) {
        MessageBoxW(g_hwnd, L"Microsoft Edge WebView2 Runtime not found.", L"SAROS Launcher", MB_ICONERROR);
        return 3;
    }
    HMODULE mod = LoadLibraryW(dllPath.c_str());
    if (!mod) return 4;
    auto fn = reinterpret_cast<CreateWebViewEnvInternalFn>(
        GetProcAddress(mod, "CreateWebViewEnvironmentWithOptionsInternal"));
    if (!fn) return 5;

    auto* eh = new EnvHandler();
    HRESULT hr = fn(true, 0, userDataDir.c_str(), nullptr, eh);
    eh->Release();
    if (FAILED(hr)) return 6;

    MSG msg {};
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    CoUninitialize();
    return 0;
}
