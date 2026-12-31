// Owner artwork is a private package asset, never embedded into public source.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>
namespace mkwvk::loading_ui {
struct Artwork { uint32_t width=0,height=0; std::vector<unsigned char> rgba; };
inline bool read_artwork(const char* path,Artwork& out) {
    FILE* f=std::fopen(path,"rb");
    if (!f) return false;
    unsigned char header[16];
    bool ok=std::fread(header,1,sizeof header,f)==sizeof header && std::memcmp(header,"LDRGBA01",8)==0;
    const auto u32=[](const unsigned char* b) { return uint32_t(b[0]) | uint32_t(b[1])<<8 | uint32_t(b[2])<<16 | uint32_t(b[3])<<24; };
    Artwork a;
    if (ok) {
        a.width=u32(header+8); a.height=u32(header+12);
        ok=a.width>0 && a.height>0 && a.width<=4096 && a.height<=4096;
    }
    if (ok) {
        a.rgba.resize(size_t(a.width)*a.height*4);
        ok=std::fread(a.rgba.data(),1,a.rgba.size(),f)==a.rgba.size() && std::fgetc(f)==EOF && !std::ferror(f);
    }
    std::fclose(f);
    if (ok) out=std::move(a);
    return ok;
}
}
