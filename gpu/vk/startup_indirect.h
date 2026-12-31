#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <limits>
namespace mkwvk::loading_ui {
// Reader must supply immutable submitted CPU arguments. Unknown/GPU-produced values remain unproven.
template<class Read> bool nonempty_indirect(uint64_t address,int maximum,int stride,bool indexed,bool mesh,uint64_t count_address,Read read) {
    if (!address || maximum<0 || stride<0) return false;
    uint32_t count=(uint32_t)std::max(maximum,1);
    if (count_address) {
        uint32_t actual=0;
        if (!read(count_address,&actual,sizeof actual)) return false;
        count=std::min(count,actual);
    }
    const uint64_t step=(uint64_t)std::max(stride,mesh ? 12 : indexed ? 20 : 16);
    // Boot proof is bounded; uncertain large batches wait for another qualifying producer.
    for (uint32_t i=0;i<std::min(count,64u);i++) {
        if (uint64_t(i)>(std::numeric_limits<uint64_t>::max()-address)/step) return false;
        const uint64_t at=address+uint64_t(i)*step;
        uint32_t words[3]{};const size_t bytes=mesh ? 12 : 8;
        if (at>std::numeric_limits<uint64_t>::max()-bytes || !read(at,words,bytes)) return false;
        if (words[0] && words[1] && (!mesh || words[2])) return true;
    }
    return false;
}
}
