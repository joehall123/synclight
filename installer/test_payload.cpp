// test_payload.cpp —— Mac 本机回环测试（不随安装包发布）
// 用与安装器完全相同的解析/解压代码处理 build.py 的产物，
// 解压结果与 payload/ 原始文件逐字节比对，验证数据管线。
// 编译：clang++ -std=c++17 -Izlib test_payload.cpp payload.cpp -lz -o build/test_payload
// 运行：./build/test_payload build payload
#include "payload.h"

#include <cstdio>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

static std::vector<uint8_t> ReadFile(const std::string& p) {
    std::ifstream f(p, std::ios::binary);
    return std::vector<uint8_t>((std::istreambuf_iterator<char>(f)),
                                std::istreambuf_iterator<char>());
}

// Mac 上 wstring 为 UTF-32，转 UTF-8 供文件系统使用
static std::string ToUtf8(const std::wstring& w) {
    std::string out;
    for (wchar_t wc : w) {
        uint32_t cp = (uint32_t)wc;
        if (cp < 0x80) {
            out += (char)cp;
        } else if (cp < 0x800) {
            out += (char)(0xC0 | (cp >> 6));
            out += (char)(0x80 | (cp & 0x3F));
        } else if (cp < 0x10000) {
            out += (char)(0xE0 | (cp >> 12));
            out += (char)(0x80 | ((cp >> 6) & 0x3F));
            out += (char)(0x80 | (cp & 0x3F));
        } else {
            out += (char)(0xF0 | (cp >> 18));
            out += (char)(0x80 | ((cp >> 12) & 0x3F));
            out += (char)(0x80 | ((cp >> 6) & 0x3F));
            out += (char)(0x80 | (cp & 0x3F));
        }
    }
    return out;
}

int main(int argc, char** argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: test_payload <build_dir> <payload_dir>\n");
        return 2;
    }
    const std::string build = argv[1], pay = argv[2];
    auto manifest = ReadFile(build + "/manifest.bin");
    std::vector<payload::Entry> entries;
    if (!payload::ParseManifest(manifest.data(), manifest.size(), entries)) {
        fprintf(stderr, "FAIL: 清单解析失败\n");
        return 1;
    }
    printf("清单：%zu 个条目\n", entries.size());
    int fails = 0;
    for (const auto& e : entries) {
        std::string name = ToUtf8(e.name);
        auto blob = ReadFile(build + "/blob_" + std::to_string(e.resId) + ".bin");
        if (blob.size() != e.compSize) {
            printf("FAIL %s：blob 大小不符\n", name.c_str());
            ++fails;
            continue;
        }
        std::vector<uint8_t> raw;
        if (!payload::InflateBlob(blob.data(), blob.size(), e.rawSize, raw)) {
            printf("FAIL %s：解压失败\n", name.c_str());
            ++fails;
            continue;
        }
        auto orig = ReadFile(pay + "/" + name);
        if (raw.size() != orig.size() || memcmp(raw.data(), orig.data(), raw.size()) != 0) {
            printf("FAIL %s：解压内容与原文件不一致\n", name.c_str());
            ++fails;
            continue;
        }
        printf("OK   %s（%llu 字节，逐字节一致）\n", name.c_str(),
               (unsigned long long)e.rawSize);
    }
    printf(fails ? "存在失败项\n" : "全部通过\n");
    return fails ? 1 : 0;
}