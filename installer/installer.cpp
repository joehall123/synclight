// installer.cpp —— Syncthing 托盘 + Syncthing 一体化安装包（Win32 C++）
//
// 同一份源码构建两个产物（见 build.py）：
//   默认                  → 安装器（内嵌压缩 payload 与卸载器）
//   -DBUILD_UNINSTALLER   → 卸载器（不含 payload，安装时释放到安装目录）
//
// 设计对照原 NSIS 版：
//   · 装到 %LOCALAPPDATA%\Programs\Syncthing（当前用户，无需管理员）
//   · 托盘查找顺序第 2 位即同目录 syncthing.exe，装完即可管理
//   · 两条 HKCU Run 自启：SyncthingTray（托盘）+ Syncthing（同步服务）
//   · 卸载默认保留配置与索引；Run 项只删指向本安装目录的
//   · 全程原生 API，不依赖 PowerShell / NSIS 运行时

#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <commctrl.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <tlhelp32.h>
#include <bcrypt.h>

#include <cstdint>
#include <cstring>
#include <filesystem>
#include <string>
#include <vector>

#include "payload.h"

namespace fs = std::filesystem;

// ── 常量 ────────────────────────────────────────────────────────────────
static const wchar_t* kTrayExe   = L"Syncthing托盘_v1.0.0.exe";
static const wchar_t* kStExe     = L"syncthing.exe";
#ifndef BUILD_UNINSTALLER
static const wchar_t* kStVersion = L"2.1.7";
static const wchar_t* kTitle     = L"Syncthing 托盘 一体化安装包";
static const int RES_UNINSTALLER = 2000;  // RCDATA：卸载器 exe（仅安装器内嵌）
#endif
static const wchar_t* kRunKey    = L"Software\\Microsoft\\Windows\\CurrentVersion\\Run";
static const wchar_t* kArpKey    = L"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\SyncthingTray";
static const wchar_t* kAppKey    = L"Software\\SyncthingTray";

static const int RES_MANIFEST    = 1000;  // RCDATA：清单

// ── 通用小工具 ──────────────────────────────────────────────────────────
#ifndef BUILD_UNINSTALLER
static std::wstring WinErrMsg(DWORD err) {
    wchar_t* buf = nullptr;
    FormatMessageW(FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM |
                       FORMAT_MESSAGE_IGNORE_INSERTS,
                   nullptr, err, 0, (LPWSTR)&buf, 0, nullptr);
    std::wstring s = buf ? buf : L"未知错误";
    if (buf) LocalFree(buf);
    while (!s.empty() && (s.back() == L'\r' || s.back() == L'\n')) s.pop_back();
    return s;
}
#endif  // !BUILD_UNINSTALLER

static bool StartsWithInsensitive(const std::wstring& s, const std::wstring& prefix) {
    return s.size() >= prefix.size() &&
           _wcsnicmp(s.c_str(), prefix.c_str(), prefix.size()) == 0;
}

#ifdef BUILD_UNINSTALLER
static bool ContainsInsensitive(const std::wstring& s, const std::wstring& sub) {
    std::wstring a = s, b = sub;
    CharLowerBuffW(a.data(), (DWORD)a.size());
    CharLowerBuffW(b.data(), (DWORD)b.size());
    return a.find(b) != std::wstring::npos;
}
#endif

static std::wstring KnownFolder(REFKNOWNFOLDERID id) {
    PWSTR p = nullptr;
    std::wstring out;
    if (SUCCEEDED(SHGetKnownFolderPath(id, 0, nullptr, &p)) && p) {
        out = p;
        CoTaskMemFree(p);
    }
    return out;
}

static std::wstring LocalAppData() {
    wchar_t buf[2048];
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", buf, (DWORD)(sizeof(buf) / sizeof(buf[0])));
    return n ? std::wstring(buf, n) : std::wstring();
}

#ifdef BUILD_UNINSTALLER
static std::wstring ExePath() {
    wchar_t buf[2048];
    DWORD n = GetModuleFileNameW(nullptr, buf, (DWORD)(sizeof(buf) / sizeof(buf[0])));
    return std::wstring(buf, n);
}

static std::wstring ExeDir() {
    std::wstring p = ExePath();
    size_t pos = p.find_last_of(L'\\');
    return pos == std::wstring::npos ? std::wstring() : p.substr(0, pos);
}
#endif

// ── 进程 ────────────────────────────────────────────────────────────────
struct ProcInfo {
    DWORD pid;
    std::wstring name;
    std::wstring path;
};

static std::vector<ProcInfo> ListProcesses() {
    std::vector<ProcInfo> out;
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return out;
    PROCESSENTRY32W pe{};
    pe.dwSize = sizeof(pe);
    if (Process32FirstW(snap, &pe)) {
        do {
            ProcInfo pi{pe.th32ProcessID, pe.szExeFile, std::wstring()};
            HANDLE h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pi.pid);
            if (h) {
                wchar_t buf[2048];
                DWORD n = (DWORD)(sizeof(buf) / sizeof(buf[0]));
                if (QueryFullProcessImageNameW(h, 0, buf, &n)) pi.path.assign(buf, n);
                CloseHandle(h);
            }
            out.push_back(std::move(pi));
        } while (Process32NextW(snap, &pe));
    }
    CloseHandle(snap);
    return out;
}

// 找出从安装目录运行的本套件进程（排除自身——卸载器就住在安装目录里）。
// 同时按文件名过滤：用户若把安装位置指到宽目录，绝不误杀无关程序。
static std::vector<ProcInfo> FindOwnProcesses(const std::wstring& dir) {
    std::wstring prefix = dir;
    if (!prefix.empty() && prefix.back() != L'\\') prefix += L'\\';
    DWORD self = GetCurrentProcessId();
    std::vector<ProcInfo> out;
    for (const auto& p : ListProcesses()) {
        bool ownName = _wcsicmp(p.name.c_str(), kStExe) == 0 ||
                       _wcsicmp(p.name.c_str(), kTrayExe) == 0 ||
                       _wcsicmp(p.name.c_str(), L"uninstall.exe") == 0;
        if (ownName && p.pid != self && !p.path.empty() &&
            StartsWithInsensitive(p.path, prefix))
            out.push_back(p);
    }
    return out;
}

#ifndef BUILD_UNINSTALLER
static bool AnySyncthingRunning() {
    for (const auto& p : ListProcesses())
        if (_wcsicmp(p.name.c_str(), L"syncthing.exe") == 0) return true;
    return false;
}
#endif  // !BUILD_UNINSTALLER

static void KillProcesses(const std::vector<ProcInfo>& procs) {
    for (const auto& p : procs) {
        HANDLE h = OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, FALSE, p.pid);
        if (h) {
            TerminateProcess(h, 0);
            WaitForSingleObject(h, 3000);
            CloseHandle(h);
        }
    }
    Sleep(600);  // 等文件句柄释放
}

static bool RunProcess(const std::wstring& cmd, const std::wstring& cwd, bool hidden) {
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{};
    std::vector<wchar_t> buf(cmd.begin(), cmd.end());
    buf.push_back(0);
    BOOL ok = CreateProcessW(nullptr, buf.data(), nullptr, nullptr, FALSE,
                             hidden ? (CREATE_NO_WINDOW | DETACHED_PROCESS) : 0,
                             nullptr, cwd.empty() ? nullptr : cwd.c_str(), &si, &pi);
    if (ok) {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }
    return ok;
}

#ifndef BUILD_UNINSTALLER
static bool StartSyncthing(const std::wstring& dir) {
    if (AnySyncthingRunning()) return true;  // 已有实例（含别路径的）就不重复起
    return RunProcess(L"\"" + dir + L"\\" + kStExe + L"\" --no-browser --no-restart", dir, true);
}
#endif  // !BUILD_UNINSTALLER

// ── 注册表 ──────────────────────────────────────────────────────────────
#ifndef BUILD_UNINSTALLER
static bool RegSetStr(const wchar_t* key, const wchar_t* name, const std::wstring& value) {
    HKEY h;
    if (RegCreateKeyExW(HKEY_CURRENT_USER, key, 0, nullptr, 0, KEY_SET_VALUE,
                        nullptr, &h, nullptr) != ERROR_SUCCESS)
        return false;
    LSTATUS r = RegSetValueExW(h, name, 0, REG_SZ, (const BYTE*)value.c_str(),
                               (DWORD)((value.size() + 1) * sizeof(wchar_t)));
    RegCloseKey(h);
    return r == ERROR_SUCCESS;
}

static bool RegSetDword(const wchar_t* key, const wchar_t* name, DWORD value) {
    HKEY h;
    if (RegCreateKeyExW(HKEY_CURRENT_USER, key, 0, nullptr, 0, KEY_SET_VALUE,
                        nullptr, &h, nullptr) != ERROR_SUCCESS)
        return false;
    LSTATUS r = RegSetValueExW(h, name, 0, REG_DWORD, (const BYTE*)&value, sizeof(value));
    RegCloseKey(h);
    return r == ERROR_SUCCESS;
}
#endif  // !BUILD_UNINSTALLER

static std::wstring RegGetStr(const wchar_t* key, const wchar_t* name) {
    wchar_t buf[2048];
    DWORD cb = sizeof(buf);
    std::wstring out;
    if (RegGetValueW(HKEY_CURRENT_USER, key, name, RRF_RT_REG_SZ, nullptr, buf, &cb) ==
            ERROR_SUCCESS && cb >= sizeof(wchar_t))
        out.assign(buf, cb / sizeof(wchar_t) - 1);
    return out;
}

// 只删指向本安装目录的自启项，不误伤用户自建条目
#ifdef BUILD_UNINSTALLER
static void RegDeleteRunIfUnder(const wchar_t* name, const std::wstring& dir) {
    std::wstring v = RegGetStr(kRunKey, name);
    if (!v.empty() && ContainsInsensitive(v, dir)) {
        HKEY h;
        if (RegOpenKeyExW(HKEY_CURRENT_USER, kRunKey, 0, KEY_SET_VALUE, &h) == ERROR_SUCCESS) {
            RegDeleteValueW(h, name);
            RegCloseKey(h);
        }
    }
}
#endif

// ── 资源 / 文件 / 校验 ──────────────────────────────────────────────────
static bool LoadRes(int id, std::vector<uint8_t>& out) {
    HRSRC h = FindResourceW(nullptr, MAKEINTRESOURCEW(id), RT_RCDATA);
    if (!h) return false;
    DWORD size = SizeofResource(nullptr, h);
    HGLOBAL g = LoadResource(nullptr, h);
    if (!g || !size) return false;
    const uint8_t* p = (const uint8_t*)LockResource(g);
    if (!p) return false;
    out.assign(p, p + size);
    return true;
}

#ifndef BUILD_UNINSTALLER
static bool WriteBytes(const fs::path& file, const uint8_t* data, size_t size,
                       std::wstring& err) {
    SetFileAttributesW(file.c_str(), FILE_ATTRIBUTE_NORMAL);  // 去只读，允许覆盖
    HANDLE h = CreateFileW(file.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        err = WinErrMsg(GetLastError());
        return false;
    }
    DWORD written = 0;
    BOOL ok = WriteFile(h, data, (DWORD)size, &written, nullptr);
    DWORD lastErr = GetLastError();
    CloseHandle(h);
    if (!ok || written != size) {
        err = WinErrMsg(ok ? ERROR_DISK_FULL : lastErr);
        return false;
    }
    return true;
}

static bool Sha256(const uint8_t* data, size_t size, uint8_t out[32]) {
    BCRYPT_ALG_HANDLE alg = nullptr;
    BCRYPT_HASH_HANDLE hash = nullptr;
    bool ok = false;
    if (BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, nullptr, 0) == 0) {
        if (BCryptCreateHash(alg, &hash, nullptr, 0, nullptr, 0, 0) == 0) {
            if (BCryptHashData(hash, (PUCHAR)data, (ULONG)size, 0) == 0 &&
                BCryptFinishHash(hash, out, 32, 0) == 0)
                ok = true;
            BCryptDestroyHash(hash);
        }
        BCryptCloseAlgorithmProvider(alg, 0);
    }
    return ok;
}

static bool CreateShortcut(const std::wstring& target, const std::wstring& lnk,
                           const std::wstring& workDir) {
    IShellLinkW* link = nullptr;
    HRESULT hr = CoCreateInstance(CLSID_ShellLink, nullptr, CLSCTX_INPROC_SERVER,
                                  IID_IShellLinkW, (void**)&link);
    if (FAILED(hr)) return false;
    link->SetPath(target.c_str());
    link->SetWorkingDirectory(workDir.c_str());
    link->SetIconLocation(target.c_str(), 0);
    IPersistFile* pf = nullptr;
    hr = link->QueryInterface(IID_IPersistFile, (void**)&pf);
    if (SUCCEEDED(hr)) {
        hr = pf->Save(lnk.c_str(), TRUE);
        pf->Release();
    }
    link->Release();
    return SUCCEEDED(hr);
}
#endif  // !BUILD_UNINSTALLER

// ── 环境检查 ────────────────────────────────────────────────────────────
#ifndef BUILD_UNINSTALLER
static bool IsWin10OrNewer() {
    struct Ver {
        DWORD size, major, minor, build, platform;
        wchar_t csd[128];
    };
    typedef LONG(WINAPI * RtlGetVersionFn)(Ver*);
    HMODULE ntdll = GetModuleHandleW(L"ntdll.dll");
    if (!ntdll) return false;
    RtlGetVersionFn fn = (RtlGetVersionFn)(void*)GetProcAddress(ntdll, "RtlGetVersion");
    if (!fn) return false;
    Ver v{};
    v.size = sizeof(v);
    return fn(&v) == 0 && v.major >= 10;
}

static bool EnvSupported() {
    SYSTEM_INFO si;
    GetNativeSystemInfo(&si);
    if (si.wProcessorArchitecture != PROCESSOR_ARCHITECTURE_AMD64) {
        MessageBoxW(nullptr, L"本安装包仅支持 64 位 Windows（x64）。", kTitle,
                    MB_OK | MB_ICONSTOP);
        return false;
    }
    if (!IsWin10OrNewer()) {
        MessageBoxW(nullptr, L"需要 Windows 10 或更高版本。", kTitle, MB_OK | MB_ICONSTOP);
        return false;
    }
    return true;
}
#endif  // !BUILD_UNINSTALLER

// ── 安装逻辑 ────────────────────────────────────────────────────────────
#ifndef BUILD_UNINSTALLER
struct InstallParams {
    HWND hwnd;
    std::wstring dir;
    bool desktop, autoTray, autoSync;
};

static const UINT WM_APP_PROGRESS = WM_APP + 1;  // wParam=千分比, lParam=wchar_t*
static const UINT WM_APP_DONE     = WM_APP + 2;  // wParam=成败,   lParam=错误串或空

static void PostProgress(HWND hwnd, int permille, const std::wstring& text) {
    PostMessageW(hwnd, WM_APP_PROGRESS, (WPARAM)permille, (LPARAM)_wcsdup(text.c_str()));
}

static bool InstallSteps(const InstallParams& p, std::wstring& err) {
    const fs::path dir(p.dir);
    const std::wstring trayPath = p.dir + L"\\" + kTrayExe;
    const std::wstring stPath   = p.dir + L"\\" + kStExe;
    const std::wstring uninstPath = p.dir + L"\\uninstall.exe";

    PostProgress(p.hwnd, 10, L"正在准备目录…");
    std::error_code ec;
    fs::create_directories(dir, ec);
    if (ec) {
        err = L"创建安装目录失败（如改到系统目录需管理员权限）：\n" +
              WinErrMsg((DWORD)ec.value());
        return false;
    }

    std::vector<uint8_t> manifestBlob;
    std::vector<payload::Entry> entries;
    if (!LoadRes(RES_MANIFEST, manifestBlob) ||
        !payload::ParseManifest(manifestBlob.data(), manifestBlob.size(), entries)) {
        err = L"内置清单缺失或损坏，安装包不完整。";
        return false;
    }

    uint64_t total = 0, doneBytes = 0;
    for (const auto& e : entries) total += e.rawSize;
    if (total == 0) { err = L"内置清单为空。"; return false; }

    for (const auto& e : entries) {
        PostProgress(p.hwnd, (int)(doneBytes * 850 / total), L"正在释放：" + e.name);
        std::vector<uint8_t> blob, raw;
        if (!LoadRes((int)e.resId, blob)) { err = L"读取内置资源失败：" + e.name; return false; }
        if (!payload::InflateBlob(blob.data(), blob.size(), e.rawSize, raw)) {
            err = L"解压失败：" + e.name;
            return false;
        }
        uint8_t digest[32];
        if (!Sha256(raw.data(), raw.size(), digest) || memcmp(digest, e.sha256, 32) != 0) {
            err = L"SHA256 校验失败：" + e.name;
            return false;
        }
        if (!WriteBytes(dir / e.name, raw.data(), raw.size(), err)) {
            err = L"写入失败：" + e.name + L"\n" + err;
            return false;
        }
        doneBytes += e.rawSize;
    }

    PostProgress(p.hwnd, 870, L"正在写入卸载程序…");
    std::vector<uint8_t> uninst;
    if (!LoadRes(RES_UNINSTALLER, uninst) ||
        !WriteBytes(fs::path(uninstPath), uninst.data(), uninst.size(), err)) {
        err = L"写入卸载程序失败。\n" + err;
        return false;
    }

    PostProgress(p.hwnd, 900, L"正在创建快捷方式…");
    std::wstring programs = KnownFolder(FOLDERID_Programs);
    std::wstring desktop  = KnownFolder(FOLDERID_Desktop);
    if (!programs.empty()) {
        std::wstring sm = programs + L"\\Syncthing 托盘";
        fs::create_directories(fs::path(sm), ec);
        CreateShortcut(trayPath, sm + L"\\Syncthing 托盘.lnk", p.dir);
        CreateShortcut(uninstPath, sm + L"\\卸载 Syncthing 托盘.lnk", p.dir);
    }
    if (p.desktop && !desktop.empty())
        CreateShortcut(trayPath, desktop + L"\\Syncthing 托盘.lnk", p.dir);

    PostProgress(p.hwnd, 930, L"正在写入启动项…");
    if (p.autoTray)
        RegSetStr(kRunKey, L"SyncthingTray", L"\"" + trayPath + L"\" --autostart");
    if (p.autoSync)
        RegSetStr(kRunKey, L"Syncthing", L"\"" + stPath + L"\" --no-browser --no-restart");

    uint64_t sizeKb = total / 1024 + 500;
    RegSetStr(kArpKey, L"DisplayName", std::wstring(L"Syncthing 托盘（含 Syncthing v") + kStVersion + L"）");
    RegSetStr(kArpKey, L"DisplayVersion", L"1.0.0");
    RegSetStr(kArpKey, L"Publisher", L"Syncthing 托盘项目");
    RegSetStr(kArpKey, L"DisplayIcon", trayPath);
    RegSetStr(kArpKey, L"UninstallString", L"\"" + uninstPath + L"\"");
    RegSetStr(kArpKey, L"InstallLocation", p.dir);
    RegSetStr(kArpKey, L"Comments", L"托盘状态灯 + Syncthing 同步服务，装完即可管理");
    RegSetDword(kArpKey, L"NoModify", 1);
    RegSetDword(kArpKey, L"NoRepair", 1);
    RegSetDword(kArpKey, L"EstimatedSize", (DWORD)sizeKb);
    RegSetStr(kAppKey, L"InstallDir", p.dir);

    PostProgress(p.hwnd, 970, L"正在启动同步服务…");
    StartSyncthing(p.dir);  // 失败非致命：托盘菜单里可手动启动

    PostProgress(p.hwnd, 1000, L"完成");
    return true;
}

static DWORD WINAPI InstallWorker(LPVOID param) {
    InstallParams p = *(InstallParams*)param;
    delete (InstallParams*)param;
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    std::wstring err;
    bool ok = InstallSteps(p, err);
    CoUninitialize();
    PostMessageW(p.hwnd, WM_APP_DONE, (WPARAM)(ok ? 1 : 0),
                 (LPARAM)(err.empty() ? nullptr : _wcsdup(err.c_str())));
    return 0;
}

// ── 界面 ────────────────────────────────────────────────────────────────
enum {
    IDC_TITLE = 101, IDC_INFO, IDC_PATHLABEL, IDC_PATH, IDC_BROWSE,
    IDC_CHK_DESKTOP, IDC_CHK_AUTOTRAY, IDC_CHK_AUTOSYNC, IDC_NOTE,
    IDC_INSTALL, IDC_CANCEL,
    IDC_PROG_STATUS, IDC_PROGRESS,
    IDC_DONE, IDC_DONEINFO, IDC_CHK_LAUNCH, IDC_FINISH,
};

static const int kPanel1[] = {IDC_TITLE, IDC_INFO, IDC_PATHLABEL, IDC_PATH, IDC_BROWSE,
                              IDC_CHK_DESKTOP, IDC_CHK_AUTOTRAY, IDC_CHK_AUTOSYNC,
                              IDC_NOTE, IDC_INSTALL, IDC_CANCEL};
static const int kPanel2[] = {IDC_PROG_STATUS, IDC_PROGRESS};
static const int kPanel3[] = {IDC_DONE, IDC_DONEINFO, IDC_CHK_LAUNCH, IDC_FINISH};

static HINSTANCE g_inst = nullptr;
static HFONT g_font = nullptr, g_fontTitle = nullptr;
static bool g_installing = false;
static int g_panel = 1;
static std::wstring g_installDir;

static HWND MakeCtl(HWND parent, const wchar_t* cls, const wchar_t* text, DWORD style,
                    int x, int y, int w, int h, int id, HFONT font = nullptr) {
    HWND c = CreateWindowExW(0, cls, text, WS_CHILD | style, x, y, w, h, parent,
                             (HMENU)(INT_PTR)id, g_inst, nullptr);
    SendMessageW(c, WM_SETFONT, (WPARAM)(font ? font : g_font), TRUE);
    return c;
}

static void ShowPanel(HWND hwnd, int n) {
    g_panel = n;
    auto set = [&](const int* ids, size_t count, bool show) {
        for (size_t i = 0; i < count; ++i)
            ShowWindow(GetDlgItem(hwnd, ids[i]), show ? SW_SHOW : SW_HIDE);
    };
    set(kPanel1, sizeof(kPanel1) / sizeof(int), n == 1);
    set(kPanel2, sizeof(kPanel2) / sizeof(int), n == 2);
    set(kPanel3, sizeof(kPanel3) / sizeof(int), n == 3);
}

static void CreateControls(HWND hwnd) {
    MakeCtl(hwnd, L"STATIC", kTitle, SS_LEFT, 16, 14, 448, 24, IDC_TITLE, g_fontTitle);
    MakeCtl(hwnd, L"STATIC",
            L"将一次性安装：\r\n"
            L"  · Syncthing 托盘 v1.0.0 —— 托盘状态灯与启动/停止管理\r\n"
            L"  · Syncthing v2.1.7（Windows x64 官方原版）\r\n"
            L"装完即可用托盘直接管理同步，无需单独下载。",
            SS_LEFT, 16, 46, 448, 66, IDC_INFO);
    MakeCtl(hwnd, L"STATIC", L"安装位置：", SS_LEFT, 16, 122, 448, 18, IDC_PATHLABEL);
    MakeCtl(hwnd, L"EDIT", L"", WS_BORDER | ES_AUTOHSCROLL, 16, 142, 356, 24, IDC_PATH);
    MakeCtl(hwnd, L"BUTTON", L"浏览…", BS_PUSHBUTTON, 380, 141, 84, 26, IDC_BROWSE);
    MakeCtl(hwnd, L"BUTTON", L"创建桌面快捷方式", BS_AUTOCHECKBOX, 16, 180, 448, 20, IDC_CHK_DESKTOP);
    MakeCtl(hwnd, L"BUTTON", L"开机自动启动托盘（推荐）", BS_AUTOCHECKBOX, 16, 204, 448, 20, IDC_CHK_AUTOTRAY);
    MakeCtl(hwnd, L"BUTTON", L"开机自动启动同步服务（推荐）", BS_AUTOCHECKBOX, 16, 228, 448, 20, IDC_CHK_AUTOSYNC);
    MakeCtl(hwnd, L"STATIC",
            L"默认装到当前用户目录，无需管理员权限。\r\n已有的 Syncthing 配置与同步文件夹不会被改动。",
            SS_LEFT, 16, 258, 448, 36, IDC_NOTE);
    MakeCtl(hwnd, L"BUTTON", L"安装", BS_DEFPUSHBUTTON, 268, 312, 96, 30, IDC_INSTALL);
    MakeCtl(hwnd, L"BUTTON", L"取消", BS_PUSHBUTTON, 372, 312, 92, 30, IDC_CANCEL);

    MakeCtl(hwnd, L"STATIC", L"正在准备…", SS_LEFT, 16, 120, 448, 20, IDC_PROG_STATUS);
    HWND prog = MakeCtl(hwnd, PROGRESS_CLASSW, L"", PBS_SMOOTH, 16, 148, 448, 18, IDC_PROGRESS);
    SendMessageW(prog, PBM_SETRANGE32, 0, 1000);

    MakeCtl(hwnd, L"STATIC", L"安装完成！", SS_LEFT, 16, 100, 448, 28, IDC_DONE, g_fontTitle);
    MakeCtl(hwnd, L"STATIC",
            L"同步服务已在后台启动，托盘图标稍后显示状态。\r\n"
            L"双击托盘图标可打开 Web 界面，添加设备与同步文件夹。\r\n"
            L"新电脑需在 Web 界面配对设备后才会开始同步。",
            SS_LEFT, 16, 136, 448, 60, IDC_DONEINFO);
    MakeCtl(hwnd, L"BUTTON", L"立即启动 Syncthing 托盘", BS_AUTOCHECKBOX, 16, 210, 448, 20, IDC_CHK_LAUNCH);
    MakeCtl(hwnd, L"BUTTON", L"完成", BS_DEFPUSHBUTTON, 372, 312, 92, 30, IDC_FINISH);

    // 默认值
    std::wstring dir = RegGetStr(kAppKey, L"InstallDir");  // 升级场景沿用上次位置
    if (dir.empty()) dir = LocalAppData() + L"\\Programs\\Syncthing";
    SetDlgItemTextW(hwnd, IDC_PATH, dir.c_str());
    CheckDlgButton(hwnd, IDC_CHK_DESKTOP, BST_CHECKED);
    CheckDlgButton(hwnd, IDC_CHK_AUTOTRAY, BST_CHECKED);
    CheckDlgButton(hwnd, IDC_CHK_AUTOSYNC, BST_CHECKED);
    CheckDlgButton(hwnd, IDC_CHK_LAUNCH, BST_CHECKED);
}

static void OnBrowse(HWND hwnd) {
    wchar_t name[MAX_PATH];
    BROWSEINFOW bi{};
    bi.hwndOwner = hwnd;
    bi.pszDisplayName = name;
    bi.lpszTitle = L"选择安装位置";
    bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE;
    PIDLIST_ABSOLUTE pidl = SHBrowseForFolderW(&bi);
    if (pidl) {
        wchar_t path[MAX_PATH];
        if (SHGetPathFromIDListW(pidl, path)) SetDlgItemTextW(hwnd, IDC_PATH, path);
        CoTaskMemFree(pidl);
    }
}

static void OnInstall(HWND hwnd) {
    wchar_t buf[2048];
    GetDlgItemTextW(hwnd, IDC_PATH, buf, (int)(sizeof(buf) / sizeof(buf[0])));
    std::wstring dir = buf;
    while (!dir.empty() && dir.back() == L' ') dir.pop_back();
    while (dir.size() > 3 && dir.back() == L'\\') dir.pop_back();  // 保留 "C:\" 根目录形式
    if (dir.empty()) {
        MessageBoxW(hwnd, L"请填写安装位置。", kTitle, MB_OK | MB_ICONWARNING);
        return;
    }

    auto own = FindOwnProcesses(dir);
    if (!own.empty()) {
        if (MessageBoxW(hwnd,
                        L"检测到 Syncthing 或托盘正在运行。\n\n"
                        L"继续安装将先关闭它们（同步会短暂暂停），安装完成后自动重新启动。\n\n是否继续？",
                        kTitle, MB_YESNO | MB_ICONQUESTION) != IDYES)
            return;
        KillProcesses(own);
    }

    InstallParams* p = new InstallParams{
        hwnd, dir,
        IsDlgButtonChecked(hwnd, IDC_CHK_DESKTOP) == BST_CHECKED,
        IsDlgButtonChecked(hwnd, IDC_CHK_AUTOTRAY) == BST_CHECKED,
        IsDlgButtonChecked(hwnd, IDC_CHK_AUTOSYNC) == BST_CHECKED};
    g_installDir = dir;
    g_installing = true;
    ShowPanel(hwnd, 2);
    HANDLE th = CreateThread(nullptr, 0, InstallWorker, p, 0, nullptr);
    if (th) CloseHandle(th);
}

static void OnFinish(HWND hwnd) {
    if (IsDlgButtonChecked(hwnd, IDC_CHK_LAUNCH) == BST_CHECKED)
        RunProcess(L"\"" + g_installDir + L"\\" + kTrayExe + L"\"", g_installDir, false);
    DestroyWindow(hwnd);
}

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    switch (msg) {
        case WM_CREATE:
            CreateControls(hwnd);
            ShowPanel(hwnd, 1);
            return 0;
        case WM_COMMAND:
            switch (LOWORD(wParam)) {
                case IDC_BROWSE: OnBrowse(hwnd); return 0;
                case IDC_INSTALL: OnInstall(hwnd); return 0;
                case IDOK:
                    if (g_panel == 1) OnInstall(hwnd);
                    else if (g_panel == 3) OnFinish(hwnd);
                    return 0;
                case IDC_CANCEL:
                case IDCANCEL:
                    if (!g_installing) DestroyWindow(hwnd);
                    return 0;
                case IDC_FINISH: OnFinish(hwnd); return 0;
            }
            return 0;
        case WM_APP_PROGRESS: {
            wchar_t* text = (wchar_t*)lParam;
            if (text) {
                SetDlgItemTextW(hwnd, IDC_PROG_STATUS, text);
                free(text);
            }
            SendDlgItemMessageW(hwnd, IDC_PROGRESS, PBM_SETPOS, wParam, 0);
            return 0;
        }
        case WM_APP_DONE: {
            g_installing = false;
            wchar_t* err = (wchar_t*)lParam;
            if (wParam) {
                ShowPanel(hwnd, 3);
            } else {
                MessageBoxW(hwnd, err ? err : L"安装失败（未知原因）。", kTitle,
                            MB_OK | MB_ICONSTOP);
                ShowPanel(hwnd, 1);
            }
            if (err) free(err);
            return 0;
        }
        case WM_CLOSE:
            if (g_installing) return 0;  // 安装中不允许关窗，避免留下半成品
            DestroyWindow(hwnd);
            return 0;
        case WM_DESTROY:
            PostQuitMessage(0);
            return 0;
    }
    return DefWindowProcW(hwnd, msg, wParam, lParam);
}
#endif  // !BUILD_UNINSTALLER

// ── 入口 ────────────────────────────────────────────────────────────────
#ifndef BUILD_UNINSTALLER

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE, PWSTR, int) {
    if (!EnvSupported()) return 1;

    HANDLE mutex = CreateMutexW(nullptr, TRUE, L"SyncthingTrayBundleInstaller");
    if (GetLastError() == ERROR_ALREADY_EXISTS) {
        MessageBoxW(nullptr, L"安装程序已在运行。", kTitle, MB_OK | MB_ICONINFORMATION);
        return 0;
    }

    g_inst = hInst;
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    INITCOMMONCONTROLSEX icc{sizeof(icc), ICC_PROGRESS_CLASS};
    InitCommonControlsEx(&icc);

    g_font = CreateFontW(-12, 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET,
                         OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
                         DEFAULT_PITCH, L"Microsoft YaHei UI");
    g_fontTitle = CreateFontW(-16, 0, 0, 0, FW_BOLD, 0, 0, 0, DEFAULT_CHARSET,
                              OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
                              DEFAULT_PITCH, L"Microsoft YaHei UI");

    WNDCLASSW wc{};
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hInst;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.hIcon = LoadIconW(hInst, MAKEINTRESOURCEW(1));
    wc.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    wc.lpszClassName = L"STBundleInstaller";
    RegisterClassW(&wc);

    DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    RECT r{0, 0, 480, 360};
    AdjustWindowRect(&r, style, FALSE);
    int w = r.right - r.left, h = r.bottom - r.top;
    int x = (GetSystemMetrics(SM_CXSCREEN) - w) / 2;
    int y = (GetSystemMetrics(SM_CYSCREEN) - h) / 2;
    HWND hwnd = CreateWindowExW(0, wc.lpszClassName, kTitle, style, x, y, w, h,
                                nullptr, nullptr, hInst, nullptr);
    if (!hwnd) return 1;
    ShowWindow(hwnd, SW_SHOW);
    UpdateWindow(hwnd);

    MSG msg;
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        if (!IsDialogMessageW(hwnd, &msg)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }

    DeleteObject(g_font);
    DeleteObject(g_fontTitle);
    CoUninitialize();
    if (mutex) CloseHandle(mutex);
    return (int)msg.wParam;
}

#else  // BUILD_UNINSTALLER —— 卸载器

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int) {
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    const std::wstring dir = ExeDir();
    const wchar_t* title = L"卸载 Syncthing 托盘";

    auto own = FindOwnProcesses(dir);  // 已排除自身
    if (!own.empty()) {
        if (MessageBoxW(nullptr,
                        L"卸载将关闭正在运行的 Syncthing 与托盘，同步会停止。\n\n是否继续？",
                        title, MB_YESNO | MB_ICONQUESTION) != IDYES)
            return 0;
        KillProcesses(own);
    } else {
        if (MessageBoxW(nullptr, L"确定要卸载 Syncthing 托盘（含 Syncthing）吗？",
                        title, MB_YESNO | MB_ICONQUESTION) != IDYES)
            return 0;
    }

    // 按内置清单删除释放过的文件
    std::vector<uint8_t> manifestBlob;
    std::vector<payload::Entry> entries;
    if (LoadRes(RES_MANIFEST, manifestBlob) &&
        payload::ParseManifest(manifestBlob.data(), manifestBlob.size(), entries)) {
        for (const auto& e : entries) DeleteFileW((fs::path(dir) / e.name).c_str());
    }

    // 快捷方式
    std::wstring programs = KnownFolder(FOLDERID_Programs);
    std::wstring desktop  = KnownFolder(FOLDERID_Desktop);
    if (!desktop.empty()) DeleteFileW((desktop + L"\\Syncthing 托盘.lnk").c_str());
    if (!programs.empty()) {
        std::wstring sm = programs + L"\\Syncthing 托盘";
        DeleteFileW((sm + L"\\Syncthing 托盘.lnk").c_str());
        DeleteFileW((sm + L"\\卸载 Syncthing 托盘.lnk").c_str());
        RemoveDirectoryW(sm.c_str());
    }

    // 注册表：自启项只删指向本目录的
    RegDeleteRunIfUnder(L"SyncthingTray", dir);
    RegDeleteRunIfUnder(L"Syncthing", dir);
    RegDeleteKeyW(HKEY_CURRENT_USER, kArpKey);
    RegDeleteKeyW(HKEY_CURRENT_USER, kAppKey);

    // 配置与索引默认保留：删除会丢失本机设备身份与配对关系
    if (MessageBoxW(nullptr,
                    L"是否同时删除 Syncthing 配置与托盘数据？\n\n"
                    L"  %LOCALAPPDATA%\\Syncthing（设备身份、配对、同步索引）\n"
                    L"  %LOCALAPPDATA%\\SyncthingTray（托盘日志）\n\n"
                    L"选「否」保留，重装后可沿用原设备身份。\n同步文件夹里的文件不会被删除。",
                    title, MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2) == IDYES) {
        std::error_code ec;
        std::wstring la = LocalAppData();
        if (!la.empty()) {
            fs::remove_all(fs::path(la + L"\\Syncthing"), ec);
            fs::remove_all(fs::path(la + L"\\SyncthingTray"), ec);
        }
    }

    RemoveDirectoryW(dir.c_str());  // 仅当为空才成功；残留由自删除命令收尾
    MessageBoxW(nullptr, L"卸载完成。", title, MB_OK | MB_ICONINFORMATION);

    // 自删除：等本进程退出后删掉 uninstall.exe，再尝试移除空目录。
    // cwd 必须离开安装目录，否则 rd 会因目录被 cmd 占用而失败。
    std::wstring cmd = L"cmd.exe /c ping -n 2 127.0.0.1 >nul & del /f /q \"" +
                       ExePath() + L"\" & rd \"" + dir + L"\"";
    RunProcess(cmd, LocalAppData(), true);
    CoUninitialize();
    return 0;
}

#endif