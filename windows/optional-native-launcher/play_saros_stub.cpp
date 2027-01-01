// Zero-console native Win32 GUI entry point for Play Saros.exe
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string>

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR cmdLine, int) {
    wchar_t exePath[MAX_PATH] {};
    DWORD n = GetModuleFileNameW(nullptr, exePath, MAX_PATH);
    if (n == 0 || n >= MAX_PATH) return 1;
    std::wstring dir(exePath);
    auto slash = dir.find_last_of(L"\\/");
    if (slash != std::wstring::npos) dir.resize(slash);

    std::wstring pyw = dir + L"\\tools\\python\\pythonw.exe";
    if (GetFileAttributesW(pyw.c_str()) == INVALID_FILE_ATTRIBUTES) {
        pyw = dir + L"\\tools\\python\\python.exe";
    }
    std::wstring script = dir + L"\\windows\\drop_in\\play.py";

    std::wstring args = L"\"" + pyw + L"\" -I -B \"" + script + L"\"";
    if (cmdLine && cmdLine[0] != L'\0') {
        args += L" ";
        args += cmdLine;
    }

    STARTUPINFOW si {};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi {};
    BOOL ok = CreateProcessW(
        pyw.c_str(),
        args.data(),
        nullptr, nullptr, FALSE,
        CREATE_NO_WINDOW,
        nullptr,
        dir.c_str(),
        &si, &pi);
    if (!ok) {
        MessageBoxW(nullptr, L"Failed to start Saros launcher runtime.", L"Play Saros", MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
