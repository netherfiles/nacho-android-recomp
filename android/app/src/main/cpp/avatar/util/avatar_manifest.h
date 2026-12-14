/**
 ******************************************************************************
 * Xenia : Xbox 360 Emulator Research Project                                 *
 ******************************************************************************
 * Copyright 2026 Ben Vanik. All rights reserved.                             *
 * Released under the BSD license - see LICENSE in the root for more details. *
 ******************************************************************************
 */

#ifndef XENIA_KERNEL_UTIL_AVATAR_MANIFEST_H_
#define XENIA_KERNEL_UTIL_AVATAR_MANIFEST_H_

#include <cstdint>
#include <cstring>

namespace xe {
namespace kernel {
namespace util {

// Putting an asset on an avatar, as xam 17559 does it in 0x8196D1B0 (read for
// WearNow, whose handler is 0x81982890, and the same thing SetCustomAsset does
// for a title's asset). The manifest is 0x3E8 bytes; a part record is 0x20: the
// asset id (16 bytes), the mask of the components it covers (u16, big endian, at
// +0x10) and three colors at +0x14.
namespace avatar_manifest {

constexpr uint32_t kParts = 0x160;
constexpr uint32_t kPartsEnd = 0x300;
// The default part of each of the required categories (0x20, 0x10, 0x8, 0x4),
// kept after the parts and brought back when nothing worn covers the category.
constexpr uint32_t kDefaultParts = 0x300;
constexpr uint32_t kPartRecordSize = 0x20;
constexpr uint32_t kMaxParts = 13;
constexpr uint16_t kRequiredCategories[4] = {0x20, 0x10, 0x8, 0x4};

constexpr uint32_t kEFail = 0x80004005;

inline uint16_t Mask(const uint8_t* record) {
  return uint16_t((record[0x10] << 8) | record[0x11]);
}

inline bool IsNullId(const uint8_t* id) {
  for (int i = 0; i < 16; ++i) {
    if (id[i]) return false;
  }
  return true;
}

// The parts there are: the count stops at the first null id.
inline uint32_t CountParts(const uint8_t* manifest) {
  uint32_t count = 0;
  for (uint32_t o = kParts; o < kPartsEnd; o += kPartRecordSize) {
    if (IsNullId(manifest + o)) break;
    ++count;
  }
  return count;
}

// 0x8196CC40: appends a part, 0x80004005 when there are already 13.
inline uint32_t AddPart(uint8_t* manifest, const uint8_t* record) {
  const uint32_t n = CountParts(manifest);
  if (n >= kMaxParts) {
    return kEFail;
  }
  std::memcpy(manifest + kParts + n * kPartRecordSize, record, kPartRecordSize);
  return 0;
}

// 0x8196D1B0. In the order the xam does it:
// 1. a record whose mask is exactly a required category's becomes that
//    category's default;
// 2. the parts that share a component with it are removed, last to first;
// 3. it is added (0x80004005 when full: the removed parts stay removed, and the
//    caller doesn't write the manifest back);
// 4. each required category that nothing covers gets its default.
inline uint32_t ApplyPartRecord(uint8_t* manifest, const uint8_t* record) {
  const uint16_t mask = Mask(record);
  for (uint32_t k = 0; k < 4; ++k) {
    if (kRequiredCategories[k] == mask) {
      std::memcpy(manifest + kDefaultParts + k * kPartRecordSize, record,
                  kPartRecordSize);
    }
  }
  uint32_t count = CountParts(manifest);
  for (int32_t i = int32_t(count) - 1; i >= 0; --i) {
    uint8_t* part = manifest + kParts + i * kPartRecordSize;
    if (Mask(part) & mask) {
      std::memmove(part, part + kPartRecordSize,
                   (count - 1 - i) * kPartRecordSize);
      std::memset(manifest + kParts + (count - 1) * kPartRecordSize, 0,
                  kPartRecordSize);
      --count;
    }
  }
  uint32_t result = AddPart(manifest, record);
  if (result) {
    return result;
  }
  uint16_t covered = 0;
  count = CountParts(manifest);
  for (uint32_t i = 0; i < count; ++i) {
    covered |= Mask(manifest + kParts + i * kPartRecordSize);
  }
  for (uint32_t k = 0; k < 4; ++k) {
    if (!(covered & kRequiredCategories[k])) {
      result = AddPart(manifest, manifest + kDefaultParts + k * kPartRecordSize);
      if (result) {
        return result;
      }
    }
  }
  return 0;
}

}  // namespace avatar_manifest
}  // namespace util
}  // namespace kernel
}  // namespace xe

#endif  // XENIA_KERNEL_UTIL_AVATAR_MANIFEST_H_
