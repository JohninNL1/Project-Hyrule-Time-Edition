// Portable format 2 program metadata. Never stores C++ pointers, padding or container layouts.
#pragma once
#include <bitset>
#include <cstdint>
#include <cstring>
#include <limits>
#include <map>
#include <type_traits>
#include <vector>
#include "shader_recompiler/shader_info.h"
namespace mkwvk::info_wire {
inline constexpr uint32_t version = 2;
template<class T, class F> requires std::is_same_v<std::remove_const_t<T>, Shader::ConstantBufferDescriptor>
void fields(T& x, F f) { f(x.index, x.count); }
template<class T, class F> requires std::is_same_v<std::remove_const_t<T>, Shader::StorageBufferDescriptor>
void fields(T& x, F f) { f(x.cbuf_index, x.cbuf_offset, x.count, x.is_written); }
template<class T, class F> requires std::is_same_v<std::remove_const_t<T>, Shader::TextureBufferDescriptor>
void fields(T& x, F f) { f(x.has_secondary, x.shift_single_word, x.cbuf_index, x.cbuf_offset, x.shift_left, x.secondary_cbuf_index, x.secondary_cbuf_offset, x.secondary_shift_left, x.count, x.size_shift, x.handle_program); }
template<class T, class F> requires std::is_same_v<std::remove_const_t<T>, Shader::ImageBufferDescriptor>
void fields(T& x, F f) { f(x.format, x.is_written, x.is_read, x.is_integer, x.cbuf_index, x.cbuf_offset, x.count, x.size_shift, x.handle_program); }
template<class T, class F> requires std::is_same_v<std::remove_const_t<T>, Shader::TextureDescriptor>
void fields(T& x, F f) { f(x.type, x.is_depth, x.is_multisample, x.is_integer, x.has_secondary, x.shift_single_word, x.cbuf_index, x.cbuf_offset, x.shift_left, x.secondary_cbuf_index, x.secondary_cbuf_offset, x.secondary_shift_left, x.count, x.size_shift, x.handle_program, x.type_fixed, x.handle_is_pointer_word); }
template<class T, class F> requires std::is_same_v<std::remove_const_t<T>, Shader::ImageDescriptor>
void fields(T& x, F f) { f(x.type, x.format, x.is_written, x.is_read, x.is_integer, x.cbuf_index, x.cbuf_offset, x.count, x.size_shift, x.handle_program); }
template<class T, class F> requires std::is_same_v<std::remove_const_t<T>, Shader::Info>
void fields(T& x, F f) { f(x.is_task, x.is_mesh, x.uses_workgroup_id, x.uses_local_invocation_id, x.uses_invocation_id, x.uses_invocation_info, x.uses_sample_id, x.uses_is_helper_invocation, x.uses_subgroup_invocation_id, x.uses_subgroup_shuffles, x.uses_quad_shuffles, x.uses_patches, x.interpolation, x.loads, x.stores, x.passthrough, x.legacy_stores_mapping, x.loads_indexed_attributes, x.stores_frag_color, x.frag_color_components, x.stores_sample_mask, x.stores_frag_depth, x.stores_tess_level_outer, x.stores_tess_level_inner, x.stores_indexed_attributes, x.stores_global_memory, x.native_global_bounds, x.uses_local_memory, x.uses_fp16, x.uses_cooperative_matrix, x.uses_fp64, x.uses_fp16_denorms_flush, x.uses_fp16_denorms_preserve, x.uses_fp32_denorms_flush, x.uses_fp32_denorms_preserve, x.uses_int8, x.uses_int16, x.uses_int64, x.uses_image_1d, x.uses_sampled_1d, x.uses_sparse_residency, x.uses_demote_to_helper_invocation, x.uses_subgroup_vote, x.uses_subgroup_mask, x.uses_fswzadd, x.uses_derivatives, x.uses_typeless_image_reads, x.uses_typeless_image_writes, x.uses_image_buffers, x.uses_shared_increment, x.uses_shared_decrement, x.uses_global_increment, x.uses_global_decrement, x.uses_atomic_f32_add, x.uses_atomic_f16x2_add, x.uses_atomic_f16x2_min, x.uses_atomic_f16x2_max, x.uses_atomic_f32x2_add, x.uses_atomic_f32x2_min, x.uses_atomic_f32x2_max, x.uses_atomic_s32_min, x.uses_atomic_s32_max, x.uses_int64_bit_atomics, x.uses_global_memory, x.uses_atomic_image_u32, x.uses_shadow_lod, x.uses_rescaling_uniform, x.uses_cbuf_indirect, x.uses_render_area, x.used_constant_buffer_types, x.used_storage_buffer_types, x.used_indirect_cbuf_types, x.constant_buffer_mask, x.constant_buffer_used_sizes, x.nvn_buffer_base, x.global_tables, x.num_global_tables, x.nvn_buffer_used, x.requires_layer_emulation, x.emulated_layer, x.used_clip_distances, x.constant_buffer_descriptors, x.storage_buffers_descriptors, x.texture_buffer_descriptors, x.image_buffer_descriptors, x.texture_descriptors, x.handle_programs, x.image_descriptors); }

template<class T> struct is_array : std::false_type {};
template<class T,size_t N> struct is_array<std::array<T,N>> : std::true_type {};
template<class T> struct is_bits : std::false_type {};
template<size_t N> struct is_bits<std::bitset<N>> : std::true_type {};
template<class T> struct is_map : std::false_type {};
template<class K,class V,class C,class A> struct is_map<std::map<K,V,C,A>> : std::true_type {};
struct Output {
 std::vector<uint8_t>& out;
 template<class T> void value(const T& x) {
  if constexpr(std::is_same_v<T,bool>) out.push_back(x?1:0);
  else if constexpr(std::is_enum_v<T>) value(static_cast<std::underlying_type_t<T>>(x));
  else if constexpr(std::is_integral_v<T>) {
   using U=std::make_unsigned_t<T>; U u=static_cast<U>(x);
   for(size_t n=0;n<sizeof(T);++n) out.push_back(static_cast<uint8_t>(u>>(8*n)));
  } else if constexpr(is_bits<T>::value) {
   for(size_t n=0;n<x.size();n+=8) { uint8_t b=0; for(size_t k=0;k<8 && n+k<x.size();++k) b|=x[n+k]<<k; value(b); }
  } else if constexpr(is_array<T>::value) { for(const auto& item:x) value(item); }
  else if constexpr(requires { x.first; x.second; }) { value(x.first); value(x.second); }
  else if constexpr(std::is_same_v<T,Shader::VaryingState>) value(x.mask);
  else if constexpr(requires { x.size(); x.begin(); }) { value(uint64_t(x.size())); for(const auto& item:x) value(item); }
  else fields(x,[this](const auto&... m){ (value(m),...); });
 }
};
struct Input {
 const uint8_t* p; const uint8_t* end; bool bad=false;
 template<class T> void value(T& x) {
  if(bad) return;
  if constexpr(std::is_same_v<T,bool>) { uint8_t b=0; value(b); if(b>1) bad=true; else x=b!=0; }
  else if constexpr(std::is_enum_v<T>) { std::underlying_type_t<T> n{}; value(n); x=static_cast<T>(n); }
  else if constexpr(std::is_integral_v<T>) {
   if(size_t(end-p)<sizeof(T)) { bad=true; return; }
   using U=std::make_unsigned_t<T>; U n=0; for(size_t k=0;k<sizeof(T);++k) n|=U(*p++)<<(8*k); x=static_cast<T>(n);
  } else if constexpr(is_bits<T>::value) {
   x.reset(); for(size_t n=0;n<x.size() && !bad;n+=8) { uint8_t b=0; value(b); for(size_t k=0;k<8 && n+k<x.size();++k) x[n+k]=(b>>k)&1; }
  } else if constexpr(is_array<T>::value) { for(auto& item:x) value(item); }
  else if constexpr(requires { x.first; x.second; }) { value(x.first); value(x.second); }
  else if constexpr(std::is_same_v<T,Shader::VaryingState>) value(x.mask);
  else if constexpr(is_map<T>::value) {
   uint64_t count=0; value(count); x.clear(); if(count>65536 || count>uint64_t(end-p)) { bad=true; return; }
   for(uint64_t n=0;n<count && !bad;++n) { typename T::key_type k{}; typename T::mapped_type v{}; value(k); value(v); if(!bad && !x.emplace(k,v).second) bad=true; }
  } else if constexpr(requires { x.size(); x.begin(); x.resize(0); }) {
   uint64_t count=0; value(count); if(count>65536 || count>uint64_t(end-p)) { bad=true; return; }
   x.clear(); x.resize(size_t(count)); for(auto& item:x) value(item);
  } else fields(x,[this](auto&... m){ (value(m),...); });
 }
};
inline void write(std::vector<uint8_t>& out,const Shader::Info& info) { Output{out}.value(info); }
inline bool read(const uint8_t* data,size_t size,Shader::Info& info) {
 Input input{data,data+size}; input.value(info); return !input.bad && input.p==input.end;
}
} // namespace mkwvk::info_wire
