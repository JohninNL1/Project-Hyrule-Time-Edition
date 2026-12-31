// (Longshot #1603, 09a20cd6) CPU upload of complete 64-byte by 8-row Switch 2 GOBs.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>

namespace mkwvk::texture_tiles {
inline bool unswizzle(std::span<uint8_t> dest, std::span<const uint8_t> src,
                      uint64_t pitch, uint32_t height, uint32_t tile_height) {
    if (!pitch || pitch % 64 || !height || height % 8 || tile_height > 5 || pitch > dest.size() / height)
        return false;
    const std::size_t columns = std::size_t(pitch / 64);
    const std::size_t rows = height / 8;
    const std::size_t rows_per_block = std::size_t{1} << tile_height;
    const std::size_t padded_rows = (rows + rows_per_block - 1) / rows_per_block * rows_per_block;
    if (columns > src.size() / padded_rows / 512) return false;

    // The destination is written in rising order, row after row (after Longshot Oberon's TILE_SEQ_WC): it is write-combined staging
    // memory, and a step of a pitch for every 64 bytes flushed the few buffers the processor combines such writes in.
    for (std::size_t y = 0; y < rows; ++y) {
        const std::size_t top = y & ~(rows_per_block - 1);
        const uint8_t* in = src.data() + (top * columns + (y - top)) * 512;
        for (std::size_t line = 0; line < 8; ++line) {
            const uint8_t* in_line = in + (line & 3) * 16 + (line >> 2) * 128;
            uint8_t* out = dest.data() + (y * 8 + line) * pitch;
            for (std::size_t x = 0; x < columns; ++x) {
                const uint8_t* row = in_line + x * rows_per_block * 512;
                uint8_t* d = out + x * 64;
                std::memcpy(d, row, 16);
                std::memcpy(d + 16, row + 64, 16);
                std::memcpy(d + 32, row + 256, 16);
                std::memcpy(d + 48, row + 320, 16);
            }
        }
    }
    return true;
}

/// A level of block-compressed blocks as its storage has it, and one strip of it as shaders/block_linear_unswizzle_bc.comp takes it (its
/// push constants)
struct BcLevel {
    uint32_t width, rows, layers;   // (blocks, rows of blocks)
    uint32_t block_bytes, layer_stride, tile_height;
};
struct BcStrip {
    uint32_t width, rows, first_row, first_layer, layers, block_bytes_log2, layer_stride, block_size, x_shift, tile_height;
};
/// The strips a level is unswizzled in, each at most room bytes of rows: whole layers together while they fit, else a layer's rows in parts.
/// false: not a single row fits, or it is not a block size this is for (nothing was asked of one then)
template <class F>
bool bc_strips(const BcLevel& l, uint64_t room, F&& one) {
    const uint64_t row = uint64_t(l.width) * l.block_bytes, layer = row * l.rows;
    if (!layer || !l.layers || row > room || (l.block_bytes != 8 && l.block_bytes != 16)) return false;
    BcStrip s{};
    s.width = l.width, s.block_bytes_log2 = l.block_bytes == 8 ? 3 : 4, s.layer_stride = l.layer_stride;
    s.x_shift = 9 + l.tile_height, s.tile_height = l.tile_height;
    s.block_size = uint32_t((row + 63) / 64) << s.x_shift;
    if (layer <= room) {
        const uint32_t most = uint32_t(room / layer < l.layers ? room / layer : l.layers);
        s.rows = l.rows;
        for (; s.first_layer < l.layers; s.first_layer += s.layers) {
            s.layers = l.layers - s.first_layer < most ? l.layers - s.first_layer : most;
            one(s);
        }
        return true;
    }
    const uint32_t most = uint32_t(room / row);
    s.layers = 1;
    for (; s.first_layer < l.layers; s.first_layer++)
        for (s.first_row = 0; s.first_row < l.rows; s.first_row += s.rows) {
            s.rows = l.rows - s.first_row < most ? l.rows - s.first_row : most;
            one(s);
        }
    return true;
}
} // namespace mkwvk::texture_tiles
