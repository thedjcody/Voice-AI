// Offline launcher. Static CRT, only Windows system DLLs are needed before Python is ready.
#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <setupapi.h>
#include <bcrypt.h>
#include <shlobj.h>
#include <filesystem>
#include <fstream>
#include <vector>
#include <string>
#include <unordered_map>
#include <stdexcept>

namespace fs = std::filesystem;
using std::wstring;
struct Item { const wchar_t *id, *name; uint64_t bytes; const wchar_t *hash; };
struct Cabinet { const wchar_t *name, *hash; const Item *items; size_t count; };
#include "payload.h"

static const wchar_t *local(const wchar_t *en, const wchar_t *es, const wchar_t *pt) {
    switch (PRIMARYLANGID(GetUserDefaultUILanguage())) {
        case LANG_PORTUGUESE: return pt;
        case LANG_SPANISH: return es;
        default: return en;
    }
}

static bool validHash(const fs::path &file, const wchar_t *expected) {
    std::ifstream stream(file, std::ios::binary);
    if (!stream) return false;
    BCRYPT_HASH_HANDLE hash{};
    if (BCryptCreateHash(BCRYPT_SHA256_ALG_HANDLE, &hash, nullptr, 0, nullptr, 0, 0)) return false;
    std::vector<unsigned char> block(512 * 1024);
    unsigned char digest[32]{};
    bool success = true;
    while (stream) {
        stream.read(reinterpret_cast<char *>(block.data()), block.size());
        if (stream.gcount() && BCryptHashData(hash, block.data(), static_cast<ULONG>(stream.gcount()), 0)) {
            success = false;
            break;
        }
    }
    success = success && stream.eof() && !BCryptFinishHash(hash, digest, sizeof(digest), 0);
    BCryptDestroyHash(hash);
    const wchar_t *hex = L"0123456789abcdef";
    wstring value;
    for (auto byte : digest) {
        value += hex[byte >> 4];
        value += hex[byte & 15];
    }
    return success && value == expected;
}

struct Progress {
    IProgressDialog *dialog{};
    void show(const wchar_t *name, unsigned index) {
        if (!dialog && SUCCEEDED(CoCreateInstance(CLSID_ProgressDialog, nullptr, CLSCTX_INPROC_SERVER,
                                                 IID_PPV_ARGS(&dialog)))) {
            dialog->SetTitle(L"Voice AI");
            dialog->SetLine(1, local(L"Preparing local components…", L"Preparando los componentes locales…",
                                     L"Preparando os componentes locais…"), FALSE, nullptr);
            dialog->StartProgressDialog(nullptr, nullptr, PROGDLG_NOCANCEL | PROGDLG_NOTIME, nullptr);
        }
        if (dialog) {
            dialog->SetLine(2, name, FALSE, nullptr);
            dialog->SetProgress(index, static_cast<DWORD>(std::size(packs) + 1));
        }
    }
    ~Progress() {
        if (dialog) {
            dialog->StopProgressDialog();
            dialog->Release();
        }
    }
};

using Targets = std::unordered_map<wstring, fs::path>;
static UINT CALLBACK extract(void *context, UINT message, UINT_PTR first, UINT_PTR) {
    if (message == SPFILENOTIFY_FILEINCABINET) {
        auto &targets = *static_cast<Targets *>(context);
        auto &entry = *reinterpret_cast<FILE_IN_CABINET_INFO_W *>(first);
        auto it = targets.find(entry.NameInCabinet);
        if (it == targets.end()) return FILEOP_SKIP;
        if (wcscpy_s(entry.FullTargetName, it->second.c_str())) return FILEOP_ABORT;
        return FILEOP_DOIT;
    }
    if (message == SPFILENOTIFY_FILEEXTRACTED)
        return reinterpret_cast<FILEPATHS_W *>(first)->Win32Error;
    if (message == SPFILENOTIFY_NEEDNEWCABINET) return ERROR_CANCELLED;
    return NO_ERROR;
}

static DWORD launch(const fs::path &exe, const wstring &arg, bool wait) {
    wstring cmd = L"\"" + exe.wstring() + L"\" " + arg;
    STARTUPINFOW info{};
    info.cb = sizeof(info);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(exe.c_str(), cmd.data(), nullptr, nullptr, FALSE, 0, nullptr,
                        exe.parent_path().c_str(), &info, &process))
        throw exe.wstring();
    CloseHandle(process.hThread);
    DWORD code = 0;
    if (wait) {
        WaitForSingleObject(process.hProcess, INFINITE);
        GetExitCodeProcess(process.hProcess, &code);
    }
    CloseHandle(process.hProcess);
    return code;
}

static void prepare(const fs::path &base, bool quiet) {
    Progress progress;
    const auto root = base / L"_runtime";
    const auto marker = root / L".verified";
    fs::create_directories(root);
    bool changed = !fs::exists(marker);
    unsigned index = 0;
    for (const auto &pack : packs) {
        ++index;
        auto version = root / (wstring(L".") + pack.name);
        wstring last;
        std::wifstream(version) >> last;
        Targets targets;
        for (size_t i = 0; i < pack.count; ++i) {
            const Item &item = pack.items[i];
            auto path = root / item.name;
            path.make_preferred();
            if (path.native().size() + 6 >= MAX_PATH)
                throw wstring(local(L"Extract the ZIP to a shorter path.", L"Extrae el ZIP en una ruta más corta.",
                                    L"Extraia o ZIP em um caminho mais curto."));
            if (fs::is_regular_file(path)) {
                if (wstring(item.name).find(L"_internal/assets/idiomas/") == 0) continue;
                if (last == pack.hash && fs::file_size(path) == item.bytes &&
                    (fs::last_write_time(path) <= fs::last_write_time(version) || validHash(path, item.hash)))
                    continue;
            }
            fs::create_directories(path.parent_path());
            auto part = path.wstring() + L".part";
            fs::remove(part);
            targets.emplace(item.id, part);
        }
        if (targets.empty()) continue;
        changed = true;
        fs::remove(marker);
        if (!quiet) progress.show(pack.name, index - 1);
        auto cab = base / L"packages" / (wstring(pack.name) + L".cab");
        if (!validHash(cab, pack.hash) ||
            !SetupIterateCabinetW(cab.c_str(), 0, extract, &targets)) throw cab.wstring();
        for (size_t i = 0; i < pack.count; ++i) {
            const Item &item = pack.items[i];
            auto it = targets.find(item.id);
            if (it == targets.end()) continue;
            const auto &part = it->second;
            if (!validHash(part, item.hash) ||
                !MoveFileExW(part.c_str(), (root / item.name).c_str(), MOVEFILE_REPLACE_EXISTING))
                throw part.wstring();
        }
        std::wofstream(version) << pack.hash;
    }
    if (changed) {
        if (!quiet) progress.show(L"Python · Tcl/Tk · Audio", index);
        if (launch(root / L"Voice AI.exe", L"--check-runtime", true))
            throw wstring(L"Python / Tcl/Tk / Audio.  %TEMP%\\VoiceAI-check-*.log");
        std::ofstream(marker) << "OK";
    }
}

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR arguments, int) {
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32);
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    wchar_t path[MAX_PATH]{};
    GetModuleFileNameW(nullptr, path, MAX_PATH);
    auto base = fs::path(path).parent_path();
    wstring arg = arguments;
    bool test = arg == L"--smoke-test" || arg == L"--check-runtime";
    auto guard = CreateMutexW(nullptr, FALSE, L"Local\\Astra.VoiceAI.PortableSetup");
    if (!guard) return 1;
    DWORD lock = WaitForSingleObject(guard, INFINITE);
    if (lock != WAIT_OBJECT_0 && lock != WAIT_ABANDONED) return 1;
    wstring error;
    int result = 1;
    try {
        prepare(base, test);
        result = static_cast<int>(launch(base / L"_runtime" / L"Voice AI.exe", test ? arg : L"", test));
    } catch (const wstring &detail) {
        error = detail;
    } catch (const std::exception &e) {
        error = fs::path(e.what()).wstring();
    }
    ReleaseMutex(guard);
    CloseHandle(guard);
    if (!error.empty()) {
        if (test) std::wofstream(base / L"bootstrap-error.log") << error;
        else {
            auto message = local(
                L"Voice AI could not start. Extract the entire ZIP to a writable folder and check free space.",
                L"Voice AI no pudo iniciarse. Extrae el ZIP completo en una carpeta con permiso de escritura y revisa el espacio libre.",
                L"Não foi possível iniciar o Voice AI. Extraia o ZIP completo em uma pasta com permissão de gravação e confira o espaço livre.");
            MessageBoxW(nullptr, (wstring(message) + L"\n\n" + error).c_str(), L"Voice AI", MB_ICONERROR);
        }
    }
    CoUninitialize();
    return result;
}
