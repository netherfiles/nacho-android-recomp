// Decodificador LZX quadro a quadro. Adaptado do Kixenia/Xenia (BSD).
#pragma once

#include <cstddef>
#include <cstdint>

struct lzxd_stream;
struct mspack_memory_file_t;
struct mspack_system;

// Decodifica um stream LZX um quadro por chamada, como as exports LDI* do
// kernel recebem. Os bits comprimidos de cada quadro começam sozinhos.
class LzxFrameDecoder {
 public:
  explicit LzxFrameDecoder(uint32_t window_size);
  ~LzxFrameDecoder();
  LzxFrameDecoder(const LzxFrameDecoder&) = delete;
  LzxFrameDecoder& operator=(const LzxFrameDecoder&) = delete;

  // Começa um stream novo. False se a janela não puder ser alocada.
  bool Reset();
  // Decodifica o próximo quadro, que infla para dest_size bytes (até 32 KB).
  bool Decompress(const void* source, size_t source_size, void* dest,
                  size_t dest_size);

 private:
  uint32_t window_bits_ = 0;
  mspack_system* system_;
  mspack_memory_file_t* input_;
  mspack_memory_file_t* output_;
  lzxd_stream* stream_ = nullptr;
};
