// Portable SHA256 adapted from SpaceAnimalsRecomp pipeline_cache.h.
// Local asset integrity only; no private shader bytes are embedded here.
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#if defined(__x86_64__) && !defined(HYRULE_SHA256_PORTABLE)
#include <cpuid.h>
#include <immintrin.h>
#endif
namespace mkwvk::asset_hash {
class Sha256 {
    uint32_t h[8] = {0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    uint8_t block[64] = {};
    uint64_t bytes = 0;
    size_t used = 0;
    static uint32_t rotate(uint32_t x, unsigned n) { return x >> n | x << (32 - n); }
    static constexpr uint32_t k[64] = {
            0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
            0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
            0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
            0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
            0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
            0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
            0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
            0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
    void compress() {
        uint32_t w[64];
        for (size_t i = 0; i < 16; ++i)
            w[i] = uint32_t(block[i*4]) << 24 | uint32_t(block[i*4+1]) << 16 | uint32_t(block[i*4+2]) << 8 | block[i*4+3];
        for (size_t i = 16; i < 64; ++i) {
            uint32_t a = w[i-15], b = w[i-2];
            w[i] = w[i-16] + (rotate(a,7)^rotate(a,18)^(a>>3)) + w[i-7] + (rotate(b,17)^rotate(b,19)^(b>>10));
        }
        uint32_t a=h[0], b=h[1], c=h[2], d=h[3], e=h[4], f=h[5], g=h[6], j=h[7];
        for (size_t i = 0; i < 64; ++i) {
            uint32_t t1=j+(rotate(e,6)^rotate(e,11)^rotate(e,25))+((e&f)^((~e)&g))+k[i]+w[i];
            uint32_t t2=(rotate(a,2)^rotate(a,13)^rotate(a,22))+((a&b)^(a&c)^(b&c));
            j=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2;
        }
        h[0]+=a;h[1]+=b;h[2]+=c;h[3]+=d;h[4]+=e;h[5]+=f;h[6]+=g;h[7]+=j;
    }
#if defined(__x86_64__) && !defined(HYRULE_SHA256_PORTABLE)
    static bool hardware_available() {
        static const bool available = [] {
            unsigned a=0,b=0,c=0,d=0;
            if (!__get_cpuid(1,&a,&b,&c,&d) || !(c&(1u<<9)) || !(c&(1u<<19))) return false;
            return __get_cpuid_count(7,0,&a,&b,&c,&d) && (b&(1u<<29));
        }();
        return available;
    }
    // Hash complete blocks directly, retaining the state in registers. CPUID
    // gates the SHA/SSSE3/SSE4.1 instructions even in builds for older PCs.
    __attribute__((target("sha,ssse3,sse4.1")))
    void compress_blocks(const uint8_t* input,size_t count) {
        __m128i abcd=_mm_loadu_si128(reinterpret_cast<const __m128i*>(h));
        __m128i efgh=_mm_loadu_si128(reinterpret_cast<const __m128i*>(h+4));
        const __m128i tmp=_mm_shuffle_epi32(abcd,0xb1);
        efgh=_mm_shuffle_epi32(efgh,0x1b);
        __m128i abef=_mm_alignr_epi8(tmp,efgh,8);
        __m128i cdgh=_mm_blend_epi16(efgh,tmp,0xf0);
        const __m128i endian=_mm_set_epi64x(0x0c0d0e0f08090a0bLL,0x0405060700010203LL);
        while(count--) {
            const __m128i saved_abef=abef,saved_cdgh=cdgh;
            __m128i message[4];
            for(size_t n=0;n<4;++n)
                message[n]=_mm_shuffle_epi8(_mm_loadu_si128(reinterpret_cast<const __m128i*>(input+n*16)),endian);
            for(size_t group=0;group<16;++group) {
                const size_t slot=group&3;
                if(group>=4) {
                    message[slot]=_mm_sha256msg1_epu32(message[slot],message[(slot+1)&3]);
                    message[slot]=_mm_add_epi32(message[slot],_mm_alignr_epi8(message[(slot+3)&3],message[(slot+2)&3],4));
                    message[slot]=_mm_sha256msg2_epu32(message[slot],message[(slot+3)&3]);
                }
                __m128i rounds=_mm_add_epi32(message[slot],_mm_loadu_si128(reinterpret_cast<const __m128i*>(k+group*4)));
                cdgh=_mm_sha256rnds2_epu32(cdgh,abef,rounds);
                rounds=_mm_shuffle_epi32(rounds,0x0e);
                abef=_mm_sha256rnds2_epu32(abef,cdgh,rounds);
            }
            abef=_mm_add_epi32(abef,saved_abef);
            cdgh=_mm_add_epi32(cdgh,saved_cdgh);
            input+=64;
        }
        abef=_mm_shuffle_epi32(abef,0x1b);
        cdgh=_mm_shuffle_epi32(cdgh,0xb1);
        abcd=_mm_blend_epi16(abef,cdgh,0xf0);
        efgh=_mm_alignr_epi8(cdgh,abef,8);
        _mm_storeu_si128(reinterpret_cast<__m128i*>(h),abcd);
        _mm_storeu_si128(reinterpret_cast<__m128i*>(h+4),efgh);
    }
#endif
public:
    void update(const void* data, size_t size) {
        const auto* p = static_cast<const uint8_t*>(data);
        bytes += size;
        if (used) {
            size_t n = std::min(size, sizeof(block)-used);
            std::memcpy(block+used,p,n);used+=n;p+=n;size-=n;
            if (used != sizeof(block)) return;
            compress();used=0;
        }
#if defined(__x86_64__) && !defined(HYRULE_SHA256_PORTABLE)
        if (size>=64 && hardware_available()) {
            const size_t count=size/64;
            compress_blocks(p,count);p+=count*64;size-=count*64;
        }
#endif
        while(size>=64) { std::memcpy(block,p,64);compress();p+=64;size-=64; }
        if(size)std::memcpy(block,p,size);
        used=size;
    }
    void number(uint64_t n) {
        uint8_t p[8];for (size_t i=0;i<8;++i) p[i]=uint8_t(n>>(i*8));
        update(p,sizeof(p));
    }
    std::string finish() {
        const uint64_t bits=bytes*8;
        uint8_t tail[128] = {0x80};
        const size_t n = used < 56 ? 56-used : 120-used;
        update(tail,n);
        for (size_t i=0;i<8;++i) tail[i]=uint8_t(bits>>(56-i*8));
        update(tail,8);
        char result[65];
        for (size_t i=0;i<8;++i) std::snprintf(result+i*8,9,"%08x",h[i]);
        return result;
    }
};
}
