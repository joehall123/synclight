// payload.cpp —— 见 payload.h。只依赖 zlib，Win32 与 Mac 均可编译。
#include "payload.h"

#include <cstring>
#include "zlib.h"

namespace payload {
namespace {

struct Reader {
    const uint8_t* p;
    size_t left;
    bool ok = true;

    bool take(void* dst, size_t n) {
        if (!ok || left < n) { ok = false; return false; }
        memcpy(dst, p, n);
        p += n;
        left -= n;
        return true;
    }
    uint32_t u32() { uint32_t v = 0; take(&v, 4); return v; }
    uint64_t u64() { uint64_t v = 0; take(&v, 8); return v; }
};

// UTF-16LE 码元序列 → wstring（正确处理代理对；Windows wchar_t 为 16 位，
// Mac 为 32 位，这里统一按码点追加，两侧行为一致）
void AppendUtf16(std::wstring& out, const uint16_t* units, size_t n) {
    for (size_t i = 0; i < n; ++i) {
        uint32_t cp = units[i];
        if (cp >= 0xD800 && cp <= 0xDBFF && i + 1 < n &&
            units[i + 1] >= 0xDC00 && units[i + 1] <= 0xDFFF) {
            cp = 0x10000 + ((cp - 0xD800) << 10) + (units[++i] - 0xDC00);
        }
        out.push_back(static_cast<wchar_t>(cp));
    }
}

}  // namespace

bool ParseManifest(const uint8_t* data, size_t size, std::vector<Entry>& out) {
    out.clear();
    Reader r{data, size};
    if (r.u32() != 0x31425453u) return false;  // 'STB1'
    uint32_t count = r.u32();
    if (!r.ok || count > 4096) return false;
    for (uint32_t i = 0; i < count; ++i) {
        Entry e;
        e.resId = r.u32();
        uint32_t nameLen = r.u32();
        if (!r.ok || nameLen > 1024) return false;
        std::vector<uint16_t> units(nameLen);
        if (nameLen && !r.take(units.data(), nameLen * 2)) return false;
        AppendUtf16(e.name, units.data(), nameLen);
        e.rawSize = r.u64();
        e.compSize = r.u64();
        if (!r.take(e.sha256, 32)) return false;
        if (e.rawSize > 512ull * 1024 * 1024 || e.compSize > 512ull * 1024 * 1024)
            return false;
        out.push_back(std::move(e));
    }
    return r.ok;
}

bool InflateBlob(const uint8_t* src, size_t srcSize, uint64_t rawSize,
                 std::vector<uint8_t>& out) {
    if (rawSize > 512ull * 1024 * 1024) return false;
    out.resize(static_cast<size_t>(rawSize));
    uLongf destLen = static_cast<uLongf>(rawSize);
    int rc = uncompress(out.data(), &destLen, src, static_cast<uLong>(srcSize));
    return rc == Z_OK && destLen == rawSize;
}

}  // namespace payload