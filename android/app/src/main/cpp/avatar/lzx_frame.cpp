// Decodificador LZX quadro a quadro (como as exports LDI* do kernel usam).
// Adaptado do Kixenia/Xenia (BSD, ver LICENSE.kixenia); usa o libmspack (LGPL).
#include "lzx_frame.h"

#include <algorithm>
#include <climits>
#include <cstdlib>
#include <cstring>

#include "xe_compat.h"

extern "C" {
#include <lzx.h>
#include <mspack.h>
}


typedef struct mspack_memory_file_t {
  mspack_system sys;
  void* buffer;
  off_t buffer_size;
  off_t offset;
} mspack_memory_file;

static mspack_memory_file* mspack_memory_open(mspack_system* sys, void* buffer,
                                       const size_t buffer_size) {
  assert_true(buffer_size < INT_MAX);
  if (buffer_size >= INT_MAX) {
    return NULL;
  }
  auto memfile =
      (mspack_memory_file*)std::calloc(1, sizeof(mspack_memory_file));
  if (!memfile) {
    return NULL;
  }
  memfile->buffer = buffer;
  memfile->buffer_size = (off_t)buffer_size;
  memfile->offset = 0;
  return memfile;
}

static void mspack_memory_close(mspack_memory_file* file) {
  auto memfile = (mspack_memory_file*)file;
  std::free(memfile);
}

static int mspack_memory_read(mspack_file* file, void* buffer, int chars) {
  auto memfile = (mspack_memory_file*)file;
  const off_t remaining = memfile->buffer_size - memfile->offset;
  const off_t total = std::min(static_cast<off_t>(chars), remaining);
  std::memcpy(buffer, (uint8_t*)memfile->buffer + memfile->offset, total);
  memfile->offset += total;
  return (int)total;
}

static int mspack_memory_write(mspack_file* file, void* buffer, int chars) {
  auto memfile = (mspack_memory_file*)file;
  const off_t remaining = memfile->buffer_size - memfile->offset;
  const off_t total = std::min(static_cast<off_t>(chars), remaining);
  std::memcpy((uint8_t*)memfile->buffer + memfile->offset, buffer, total);
  memfile->offset += total;
  return (int)total;
}

static void* mspack_memory_alloc(mspack_system* sys, size_t chars) {
  return std::calloc(chars, 1);
}

static void mspack_memory_free(void* ptr) { std::free(ptr); }

static void mspack_memory_copy(void* src, void* dest, size_t chars) {
  std::memcpy(dest, src, chars);
}

static mspack_system* mspack_memory_sys_create() {
  auto sys = (mspack_system*)std::calloc(1, sizeof(mspack_system));
  if (!sys) {
    return NULL;
  }
  sys->read = mspack_memory_read;
  sys->write = mspack_memory_write;
  sys->alloc = mspack_memory_alloc;
  sys->free = mspack_memory_free;
  sys->copy = mspack_memory_copy;
  return sys;
}

static void mspack_memory_sys_destroy(struct mspack_system* sys) { free(sys); }

LzxFrameDecoder::LzxFrameDecoder(uint32_t window_size)
    : system_(mspack_memory_sys_create()),
      input_(mspack_memory_open(system_, NULL, 0)),
      output_(mspack_memory_open(system_, NULL, 0)) {
  xe::bit_scan_forward(window_size, &window_bits_);
}

LzxFrameDecoder::~LzxFrameDecoder() {
  lzxd_free(stream_);
  mspack_memory_close(output_);
  mspack_memory_close(input_);
  mspack_memory_sys_destroy(system_);
}

bool LzxFrameDecoder::Reset() {
  lzxd_free(stream_);
  stream_ = NULL;
  if (input_ && output_) {
    stream_ = lzxd_init(system_, (mspack_file*)input_, (mspack_file*)output_,
                        window_bits_, 0, 0x8000, 0, 0);
  }
  return stream_ != NULL;
}

bool LzxFrameDecoder::Decompress(const void* source, size_t source_size,
                                 void* dest, size_t dest_size) {
  if (!stream_ || !dest_size || dest_size > LZX_FRAME_SIZE) {
    return false;
  }
  input_->buffer = (void*)source;
  input_->buffer_size = (off_t)source_size;
  input_->offset = 0;
  output_->buffer = dest;
  output_->buffer_size = (off_t)dest_size;
  output_->offset = 0;

  // Drop what lzxd buffered past the end of the previous frame, including the
  // padding it reads at the end of input.
  stream_->i_ptr = stream_->i_end = stream_->inbuf;
  stream_->bit_buffer = 0;
  stream_->bits_left = 0;
  stream_->input_end = 0;

  // lzxd only ends a frame short at the length of the stream. Output that ends
  // on a frame boundary makes it count an extra empty frame, which fails a
  // later short frame, so the last byte is asked for on its own.
  lzxd_set_output_length(stream_, stream_->offset + (off_t)dest_size);
  return lzxd_decompress(stream_, (off_t)dest_size - 1) == MSPACK_ERR_OK &&
         lzxd_decompress(stream_, 1) == MSPACK_ERR_OK;
}
