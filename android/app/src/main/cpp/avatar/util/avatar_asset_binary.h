/**
 ******************************************************************************
 * Xenia : Xbox 360 Emulator Research Project                                 *
 ******************************************************************************
 * Copyright 2026 Ben Vanik. All rights reserved.                             *
 * Released under the BSD license - see LICENSE in the root for more details. *
 ******************************************************************************
 */

#ifndef XENIA_KERNEL_UTIL_AVATAR_ASSET_BINARY_H_
#define XENIA_KERNEL_UTIL_AVATAR_ASSET_BINARY_H_

#include <cstddef>
#include <cstdint>

namespace xe {
namespace kernel {
namespace util {

// XamAvatarGetAssetBinary, as read in xam 17559 (thunk 0x81674B70, handler
// 0x8196AB10; the source is chosen at 0x8196A3F0).
//
// Where an asset comes from is the low nibble of id[6]: 0 is the stock pack,
// 1 and 2 are an installed item (a package of content type 0x9000: the whole
// file in it, the STRB, is the output), and 0xF (the title's own) and 3 to 0xE
// are errors. The flags skip a source: 0x200000 the installed one.
enum class AssetBinarySource {
  // An installed item: the STRB is copied as it is.
  kInstalled,
  // The stock pack's: the xam builds a new STRB out of one or two entries, block
  // by block, which is not the table's bytes and is not done here.
  kStockNotBuilt,
  kNotFound,
};

constexpr uint32_t kAssetBinarySkipInstalled = 0x200000;

inline AssetBinarySource ClassifyAssetBinarySource(const uint8_t* id,
                                                   uint32_t flags) {
  switch (id[6] & 0xF) {
    case 0:
      return AssetBinarySource::kStockNotBuilt;
    case 1:
    case 2:
      return (flags & kAssetBinarySkipInstalled)
                 ? AssetBinarySource::kNotFound
                 : AssetBinarySource::kInstalled;
    default:
      return AssetBinarySource::kNotFound;
  }
}

constexpr uint32_t kAvatarEFail = 0x80004005;
constexpr uint32_t kAvatarEInvalidArg = 0x80070057;
// What the xam's allocator gives when the file doesn't fit the title's buffer
// (0x81967BA8): the size needed is not given back.
constexpr uint32_t kAvatarEOutOfMemory = 0x8007000E;

struct AssetBinaryCopy {
  uint32_t result;  // The HRESULT.
  bool copy;        // Copy the asset to the buffer and write its size to *pcb.
};

// |capacity| is what the title's *pcb held going in.
inline AssetBinaryCopy PlanAssetBinaryCopy(size_t size, uint32_t capacity) {
  if (size > capacity) {
    return {kAvatarEOutOfMemory, false};
  }
  return {0, true};
}

}  // namespace util
}  // namespace kernel
}  // namespace xe

#endif  // XENIA_KERNEL_UTIL_AVATAR_ASSET_BINARY_H_
