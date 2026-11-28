// payload.h —— 安装包内嵌资源的清单解析与解压（可移植，Mac 可单测）
//
// 清单二进制布局（小端，由 build.py 生成）：
//   u32 magic = 'STB1'(0x31425453)  u32 count
//   每个条目：u32 resId, u32 nameLen(UTF-16 码元数), UTF-16LE name,
//             u64 rawSize, u64 compSize, u8 sha256[32]
#pragma once
#include <cstdint>
#include <string>
#include <vector>

namespace payload {

struct Entry {
    uint32_t resId = 0;
    std::wstring name;          // 相对文件名
    uint64_t rawSize = 0;
    uint64_t compSize = 0;
    uint8_t sha256[32] = {};
};

// 解析清单；数据越界/魔法不符返回 false
bool ParseManifest(const uint8_t* data, size_t size, std::vector<Entry>& out);

// zlib uncompress 一次性解压；失败返回 false
bool InflateBlob(const uint8_t* src, size_t srcSize, uint64_t rawSize,
                 std::vector<uint8_t>& out);

}  // namespace payload