// Canonical translation options: queried by name, including PS5 file-backed getenv values.
// This header is part of HYRULE_SHADER_STAMP; adding a translated option changes source identity.
#pragma once
#include <cstring>
#include <cstdint>
namespace mkwvk {
inline constexpr const char* program_stamp_environment[] = {
    "EDEN_F32_ADD_TRACK",
    "EDEN_NX2_GM_COMPETING",
    "EDEN_NX2_GM_INLINE",
    "EDEN_NX2_GM_LEGACY",
    "EDEN_NX2_GM_NATIVE",
    "EDEN_NX2_GM_PORT_PROGS",
    "EDEN_NX2_GM_SPLIT",
    "EDEN_NX2_LOCAL_ZERO",
    "EDEN_NX2_TENSOR",
    "EDEN_NX2_UNDEF_ZERO",
    "RX_VK_ALL_GLOBAL_PROGS",
    "RX_VK_BLOCK_PROBE",
    "RX_VK_FOLLOW",
    "RX_VK_FOLLOW_GRAPHICS",
    "RX_VK_FOLLOW_STORES",
    "RX_VK_GP_TEST",
    "RX_VK_MARKERS",
    "RX_VK_MARKERS_V205",
    "RX_VK_MESH",
    "RX_VK_MESH_FIRST",
    "RX_VK_MESH_NOCULL",
    "RX_VK_MESH_NO_DEFAULTS",
    "RX_VK_MESH_NO_ZERO",
    "RX_VK_MISS_LOG",
    "RX_VK_MISS_LOG_PROG",
    "RX_VK_MMA_A_ORDER",
    "RX_VK_MMA_B_ORDER",
    "RX_VK_MMA_C_ORDER",
    "RX_VK_MMA_NO_COOP",
    "RX_VK_MMA_NO_LDSM_BARRIER",
    "RX_VK_MMA_SOFTWARE",
    "RX_VK_NAN_GUARD",
    "RX_VK_NATIVE_MMA",
    "RX_VK_NATIVE_MMA_KEYS",
    "RX_VK_NETWORK_KEEP",
    "RX_VK_NO_CBUF_LOAD_RULE",
    "RX_VK_NO_DRAW_PARAMS",
    "RX_VK_NO_EXTREGS",
    "RX_VK_NO_F16",
    "RX_VK_NO_FOLLOW",
    "RX_VK_NO_INVARIANT",
    "RX_VK_PTR_SPLIT_FALLBACK",
    "RX_VK_SHARED_48K",
    "RX_VK_SHARED_NO_LDS_BARRIER",
    "RX_VK_TASK_CAP",
};
template<class Get,class Add> void program_stamp_options(Get get,Add add) {
 for(const char* key:program_stamp_environment) if(const char* value=get(key)) {
  add(key,std::strlen(key));add("=",1);add(value,std::strlen(value));
 }
}
}
