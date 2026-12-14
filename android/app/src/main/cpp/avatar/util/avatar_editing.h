/**
 ******************************************************************************
 * Xenia : Xbox 360 Emulator Research Project                                 *
 ******************************************************************************
 * Copyright 2026 Ben Vanik. All rights reserved.                             *
 * Released under the BSD license - see LICENSE in the root for more details. *
 ******************************************************************************
 */

#ifndef XENIA_KERNEL_UTIL_AVATAR_EDITING_H_
#define XENIA_KERNEL_UTIL_AVATAR_EDITING_H_

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <optional>

#include "avatar_manifest.h"

namespace xe {
namespace kernel {
namespace util {

// The changes the emulator's avatar editor makes to a 1000-byte avatar
// manifest, on a host copy, following what the console's avatar editor
// (AvatarEditor.xex, system update 17559) does to it:
// - a face shape (chin, nose, ears) is one of three ids at +0xC;
// - a face texture (mouth, eyes, eyebrows, facial hair, eye shadow, facial
//   marks) is one of six 0x20-byte records at +0x3C: the id, then zeros;
// - anything worn (hair, clothes, accessories, props) is a part record, put
//   on by the rule xam uses (avatar_manifest::ApplyPartRecord);
// - the weight and the height are floats at +4 and +8, -1 to 1 (the height
//   scales the whole figure, the weight its girth), and nine colours are
//   opaque ARGB words from +0xFC.
// The editor changes these only on an avatar of the stock male or female
// body (+0x120).
namespace avatar_editing {

constexpr uint32_t kManifestSize = 0x3E8;
constexpr uint32_t kWeight = 0x4;
constexpr uint32_t kHeight = 0x8;
constexpr uint32_t kShapes = 0xC;
constexpr uint32_t kFaceTextures = 0x3C;
constexpr uint32_t kFaceTextureRecordSize = 0x20;
constexpr uint32_t kColors = 0xFC;
constexpr uint32_t kColorCount = 9;
constexpr uint32_t kBody = 0x120;
constexpr uint32_t kHead = 0x140;

// The components a worn part can cover (the low half of its mask), and the
// bit an outfit made of several pieces carries.
constexpr uint32_t kWearableMask = 0x1FFC;
constexpr uint32_t kOutfitBit = 0x800000;

// The colour indices at +0xFC that can be chosen. Index 8 goes with the
// facial marks too but isn't offered.
enum Color : uint32_t {
  kSkinColor = 0,
  kHairColor = 1,
  kLipColor = 2,
  kEyeColor = 3,
  kEyebrowColor = 4,
  kEyeShadowColor = 5,
  kFacialHairColor = 6,
  kFacialMarkColor = 7,
};

// What a part is, by the components its mask covers.
enum class Kind {
  kNone,  // not something the editor offers (animations, empty entries)
  kHead,
  kBody,
  // Face shapes, in their slot order at +0xC.
  kChin,
  kNose,
  kEars,
  // Face textures, in their slot order at +0x3C.
  kMouth,
  kEyes,
  kEyebrows,
  kFacialHair,
  kEyeShadow,
  kFacialMarks,
  // Worn parts.
  kHair,
  kTop,
  kBottom,
  kShoes,
  kHeadwear,
  kGloves,
  kGlasses,
  kWristwear,
  kEarrings,
  kRing,
  kProp,
  kCostume,  // several pieces of clothing at once
};

constexpr uint32_t kFirstShape = uint32_t(Kind::kChin);
constexpr uint32_t kFirstFaceTexture = uint32_t(Kind::kMouth);
constexpr uint32_t kFirstWearable = uint32_t(Kind::kHair);

// Each kind's own component, and the other components a part of that kind
// may cover along with it (a hat may come with its own hair, or glasses; a
// long sleeve covers the wrist; a glove the wrist and the ring).
struct KindRule {
  Kind kind;
  uint32_t own;
  uint32_t may_add;
};
constexpr KindRule kKindRules[] = {
    {Kind::kHead, 0x1, 0},
    {Kind::kBody, 0x2, 0},
    {Kind::kChin, 0x100000, 0},
    {Kind::kNose, 0x80000, 0},
    {Kind::kEars, 0x200000, 0},
    {Kind::kMouth, 0x8000, 0},
    {Kind::kEyes, 0x2000, 0},
    {Kind::kEyebrows, 0x4000, 0},
    {Kind::kFacialHair, 0x10000, 0},
    {Kind::kEyeShadow, 0x40000, 0},
    {Kind::kFacialMarks, 0x20000, 0},
    {Kind::kHair, 0x4, 0},
    {Kind::kTop, 0x8, 0x200},
    {Kind::kBottom, 0x10, 0},
    {Kind::kShoes, 0x20, 0},
    {Kind::kHeadwear, 0x40, 0x4 | 0x100 | 0x400 | kOutfitBit},
    {Kind::kGloves, 0x80, 0x200 | 0x800},
    {Kind::kGlasses, 0x100, 0},
    {Kind::kWristwear, 0x200, 0},
    {Kind::kEarrings, 0x400, 0},
    {Kind::kRing, 0x800, 0},
    {Kind::kProp, 0x1000, 0},
};

inline Kind KindOf(uint32_t mask) {
  for (const KindRule& rule : kKindRules) {
    if ((mask & rule.own) == rule.own &&
        !(mask & ~(rule.own | rule.may_add))) {
      return rule.kind;
    }
  }
  // Anything else made only of clothing is an outfit of several pieces.
  if (mask && !(mask & ~(0xFFCu | kOutfitBit))) {
    return Kind::kCostume;
  }
  return Kind::kNone;
}

inline bool IsShape(Kind kind) {
  return uint32_t(kind) >= kFirstShape && uint32_t(kind) < kFirstFaceTexture;
}
inline bool IsFaceTexture(Kind kind) {
  return uint32_t(kind) >= kFirstFaceTexture &&
         uint32_t(kind) < kFirstWearable;
}
inline bool IsWearable(Kind kind) {
  return uint32_t(kind) >= kFirstWearable;
}
inline uint32_t ShapeSlot(Kind kind) {
  return uint32_t(kind) - kFirstShape;
}
inline uint32_t FaceTextureSlot(Kind kind) {
  return uint32_t(kind) - kFirstFaceTexture;
}
// The component that stands for a worn kind (a costume: the top).
inline uint32_t OwnComponent(Kind kind) {
  for (const KindRule& rule : kKindRules) {
    if (rule.kind == kind) {
      return rule.own;
    }
  }
  return kind == Kind::kCostume ? 0x8 : 0;
}

constexpr uint32_t kEyeShadowSlot = 4;
constexpr uint32_t kEyesSlot = 1;

inline uint32_t LoadBe32(const uint8_t* p) {
  return (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) |
         (uint32_t(p[2]) << 8) | p[3];
}
inline void StoreBe32(uint8_t* p, uint32_t v) {
  p[0] = uint8_t(v >> 24);
  p[1] = uint8_t(v >> 16);
  p[2] = uint8_t(v >> 8);
  p[3] = uint8_t(v);
}

// The id of a part names its kind in its first word, as the full mask.
inline Kind KindOfId(const uint8_t* id) { return KindOf(LoadBe32(id)); }

// The editor's choices for height and weight: five even steps.
constexpr float kBodySteps[5] = {-1.0f, -0.5f, 0.0f, 0.5f, 1.0f};

// Height (+8) or weight (+4), -1 to 1; out of range or not a number reads
// as the average.
inline float BodyScale(const uint8_t* manifest, uint32_t offset) {
  const uint32_t bits = LoadBe32(manifest + offset);
  float value;
  std::memcpy(&value, &bits, 4);
  if (!(value >= -1.0f && value <= 1.0f)) {
    return 0.0f;
  }
  return value;
}
inline void SetBodyScale(uint8_t* manifest, uint32_t offset, float value) {
  if (!(value >= -1.0f)) {
    value = value > 0.0f ? 1.0f : -1.0f;
  }
  value = std::clamp(value, -1.0f, 1.0f);
  uint32_t bits;
  std::memcpy(&bits, &value, 4);
  StoreBe32(manifest + offset, bits);
}
// The step nearest the value.
inline int BodyStep(float value) {
  int best = 2;
  for (int i = 0; i < 5; ++i) {
    if (std::abs(kBodySteps[i] - value) < std::abs(kBodySteps[best] - value)) {
      best = i;
    }
  }
  return best;
}

inline uint32_t GetColor(const uint8_t* manifest, uint32_t index) {
  return LoadBe32(manifest + kColors + index * 4);
}
inline void SetColor(uint8_t* manifest, uint32_t index, uint32_t rgb) {
  StoreBe32(manifest + kColors + index * 4, 0xFF000000u | (rgb & 0xFFFFFF));
}

// The hair itself isn't tinted with the manifest's hair color (that one goes
// to the eyebrows and the facial hair, 0x8197ECE8): a hair part is built with
// its record's three colors at +0x14 (0x81968920), and its mask texture is all
// red, so the first of them is the hair's color. The editor's hair color
// goes there too, on the hair worn and on the default it comes back to. A
// part that covers more than the hair (a hat with hair) keeps its colors.
inline void SetHairPartColor(uint8_t* manifest, uint32_t rgb) {
  constexpr uint32_t kEnd =
      avatar_manifest::kDefaultParts + 4 * avatar_manifest::kPartRecordSize;
  for (uint32_t o = avatar_manifest::kParts; o < kEnd;
       o += avatar_manifest::kPartRecordSize) {
    uint8_t* record = manifest + o;
    if (!avatar_manifest::IsNullId(record) &&
        avatar_manifest::Mask(record) == 0x4) {
      StoreBe32(record + 0x14, 0xFF000000u | (rgb & 0xFFFFFF));
    }
  }
}

inline bool SameId(const uint8_t* a, const uint8_t* b) {
  return !std::memcmp(a, b, 16);
}

inline const uint8_t* FaceTextureId(const uint8_t* manifest, uint32_t slot) {
  return manifest + kFaceTextures + slot * kFaceTextureRecordSize;
}
inline const uint8_t* ShapeId(const uint8_t* manifest, uint32_t slot) {
  return manifest + kShapes + slot * 16;
}

// Puts a face texture in its slot: the id and zeros after it; a null |id|
// empties the slot.
inline void SetFaceTexture(uint8_t* manifest, uint32_t slot,
                           const uint8_t* id) {
  uint8_t* record = manifest + kFaceTextures + slot * kFaceTextureRecordSize;
  std::memset(record, 0, kFaceTextureRecordSize);
  if (id) {
    std::memcpy(record, id, 16);
  }
}
inline void SetShape(uint8_t* manifest, uint32_t slot, const uint8_t* id) {
  uint8_t* out = manifest + kShapes + slot * 16;
  if (id) {
    std::memcpy(out, id, 16);
  } else {
    std::memset(out, 0, 16);
  }
}

// Eye shadow goes with the eyes: each eyes asset names the shadow made for
// it. Puts that shadow on (or takes it off with a null |id|), keeping the
// rest of its record.
inline void SetEyeShadow(uint8_t* manifest, const uint8_t* id) {
  uint8_t* record =
      manifest + kFaceTextures + kEyeShadowSlot * kFaceTextureRecordSize;
  if (id) {
    std::memcpy(record, id, 16);
  } else {
    std::memset(record, 0, kFaceTextureRecordSize);
  }
}
inline bool HasEyeShadow(const uint8_t* manifest) {
  return !avatar_manifest::IsNullId(FaceTextureId(manifest, kEyeShadowSlot));
}

inline const uint8_t* PartRecord(const uint8_t* manifest, int index) {
  return manifest + avatar_manifest::kParts +
         uint32_t(index) * avatar_manifest::kPartRecordSize;
}
inline uint8_t* PartRecord(uint8_t* manifest, int index) {
  return manifest + avatar_manifest::kParts +
         uint32_t(index) * avatar_manifest::kPartRecordSize;
}

// The worn part of |kind|, as an index into the part records; -1 when there
// is none.
inline int WornPart(const uint8_t* manifest, Kind kind) {
  const uint32_t count = avatar_manifest::CountParts(manifest);
  for (uint32_t i = 0; i < count; ++i) {
    if (KindOfId(PartRecord(manifest, int(i))) == kind) {
      return int(i);
    }
  }
  return -1;
}
// The worn part covering any component of |mask|; -1 when there is none.
inline int PartCovering(const uint8_t* manifest, uint32_t mask) {
  const uint32_t count = avatar_manifest::CountParts(manifest);
  for (uint32_t i = 0; i < count; ++i) {
    if (avatar_manifest::Mask(PartRecord(manifest, int(i))) & mask) {
      return int(i);
    }
  }
  return -1;
}

// Hair, top, bottom and shoes are always worn: such a kind is swapped,
// never just taken off.
inline bool IsRequired(Kind kind) {
  return kind == Kind::kHair || kind == Kind::kTop || kind == Kind::kBottom ||
         kind == Kind::kShoes || kind == Kind::kCostume;
}

// Each required category nothing worn covers gets its default part back
// (+0x300). False when there was no room.
inline bool RestoreRequired(uint8_t* manifest) {
  uint16_t covered = 0;
  const uint32_t count = avatar_manifest::CountParts(manifest);
  for (uint32_t i = 0; i < count; ++i) {
    covered |= avatar_manifest::Mask(PartRecord(manifest, int(i)));
  }
  for (uint32_t k = 0; k < 4; ++k) {
    const uint8_t* fallback = manifest + avatar_manifest::kDefaultParts +
                              k * avatar_manifest::kPartRecordSize;
    if (!(covered & avatar_manifest::kRequiredCategories[k]) &&
        !avatar_manifest::IsNullId(fallback)) {
      if (avatar_manifest::AddPart(manifest, fallback)) {
        return false;
      }
    }
  }
  return true;
}

// Wears the part |id| covering |mask| (the low 16 bits are kept in the
// record) in |colors|: the parts it overlaps come off, and a required
// category left bare gets its default back. False, with the manifest
// unchanged, when there's no room for it.
inline bool Wear(uint8_t* manifest, const uint8_t* id, uint32_t mask,
                 const std::array<uint32_t, 3>& colors) {
  uint8_t record[avatar_manifest::kPartRecordSize] = {};
  std::memcpy(record, id, 16);
  record[0x10] = uint8_t(mask >> 8);
  record[0x11] = uint8_t(mask);
  for (uint32_t c = 0; c < 3; ++c) {
    StoreBe32(record + 0x14 + c * 4, colors[c]);
  }
  std::array<uint8_t, kManifestSize> work;
  std::memcpy(work.data(), manifest, kManifestSize);
  if (avatar_manifest::ApplyPartRecord(work.data(), record)) {
    return false;
  }
  std::memcpy(manifest, work.data(), kManifestSize);
  return true;
}

// Takes off whatever covers any component of |mask|, then puts back the
// defaults of the required categories left bare (as the console's editor
// does for "remove"). False when nothing was taken off, or there was no room
// for the defaults (then the manifest is unchanged).
inline bool TakeOffCovering(uint8_t* manifest, uint32_t mask) {
  std::array<uint8_t, kManifestSize> work;
  std::memcpy(work.data(), manifest, kManifestSize);
  bool removed = false;
  int index;
  while ((index = PartCovering(work.data(), mask)) >= 0) {
    const uint32_t count = avatar_manifest::CountParts(work.data());
    uint8_t* record = PartRecord(work.data(), index);
    std::memmove(record, record + avatar_manifest::kPartRecordSize,
                 (count - 1 - uint32_t(index)) *
                     avatar_manifest::kPartRecordSize);
    std::memset(PartRecord(work.data(), int(count) - 1), 0,
                avatar_manifest::kPartRecordSize);
    removed = true;
  }
  if (!removed || !RestoreRequired(work.data())) {
    return false;
  }
  std::memcpy(manifest, work.data(), kManifestSize);
  return true;
}

// Takes off an optional |kind|: anything covering its component (an outfit
// that comes with a hat goes with "no headwear").
inline bool TakeOff(uint8_t* manifest, Kind kind) {
  if (IsRequired(kind) || !IsWearable(kind)) {
    return false;
  }
  return TakeOffCovering(manifest, OwnComponent(kind));
}

inline std::array<uint32_t, 3> PartColors(const uint8_t* manifest, int index) {
  const uint8_t* record = PartRecord(manifest, index);
  return {LoadBe32(record + 0x14), LoadBe32(record + 0x18),
          LoadBe32(record + 0x1C)};
}
inline void SetPartColors(uint8_t* manifest, int index,
                          const std::array<uint32_t, 3>& colors) {
  uint8_t* record = PartRecord(manifest, index);
  for (uint32_t c = 0; c < 3; ++c) {
    StoreBe32(record + 0x14 + c * 4, colors[c]);
  }
}

// The components of accessories and props: hats, gloves, glasses,
// wristwear, earrings, rings, props.
constexpr uint32_t kAccessoryComponents = 0x1FC0;

// Takes every accessory and prop off, and whatever covers them (a long
// sleeve over the wrist), as the new avatars offered to start from come.
inline void TakeOffAccessories(uint8_t* manifest) {
  TakeOffCovering(manifest, kAccessoryComponents);
}

// Fills the default part of each required category (+0x300) that has none
// with the worn part of exactly that category, so taking something off can
// bring it back; random avatars come without them. A category with nothing
// of its own worn is left for the caller.
inline void SeedDefaults(uint8_t* manifest) {
  const uint32_t count = avatar_manifest::CountParts(manifest);
  for (uint32_t k = 0; k < 4; ++k) {
    uint8_t* fallback = manifest + avatar_manifest::kDefaultParts +
                        k * avatar_manifest::kPartRecordSize;
    if (!avatar_manifest::IsNullId(fallback)) {
      continue;
    }
    for (uint32_t i = 0; i < count; ++i) {
      const uint8_t* record = PartRecord(manifest, int(i));
      if (avatar_manifest::Mask(record) ==
          avatar_manifest::kRequiredCategories[k]) {
        std::memcpy(fallback, record, avatar_manifest::kPartRecordSize);
        break;
      }
    }
  }
}
// Whether the default part of the required category with |component| is
// missing.
inline bool LacksDefault(const uint8_t* manifest, uint32_t component) {
  for (uint32_t k = 0; k < 4; ++k) {
    if (avatar_manifest::kRequiredCategories[k] == component) {
      return avatar_manifest::IsNullId(manifest +
                                       avatar_manifest::kDefaultParts +
                                       k * avatar_manifest::kPartRecordSize);
    }
  }
  return false;
}
// Sets that default part.
inline void SetDefault(uint8_t* manifest, const uint8_t* id,
                       uint32_t component,
                       const std::array<uint32_t, 3>& colors) {
  for (uint32_t k = 0; k < 4; ++k) {
    if (avatar_manifest::kRequiredCategories[k] == component) {
      uint8_t* record = manifest + avatar_manifest::kDefaultParts +
                        k * avatar_manifest::kPartRecordSize;
      std::memset(record, 0, avatar_manifest::kPartRecordSize);
      std::memcpy(record, id, 16);
      record[0x10] = uint8_t(component >> 8);
      record[0x11] = uint8_t(component);
      for (uint32_t c = 0; c < 3; ++c) {
        StoreBe32(record + 0x14 + c * 4, colors[c]);
      }
    }
  }
}

// An installed item (an avatar award) put on as the console's "wear now"
// does: its id names what it covers (the first word) and the bodies it is
// made for (the low nibble of byte 7); it comes in its own colours.
enum class WearItemResult { kWorn, kOtherBody, kInvalid, kNoRoom };
// Whether an item's id names something to wear: clothing components, and
// the bit of an outfit made of several pieces, nothing else.
inline bool IsWearableItemId(const uint8_t* id) {
  const uint32_t first_word = LoadBe32(id);
  return (first_word & kWearableMask) &&
         !(first_word & ~(kWearableMask | kOutfitBit));
}
inline WearItemResult WearItem(uint8_t* manifest, const uint8_t* id,
                               uint32_t body) {
  if (!(body & id[7] & 0xF)) {
    return WearItemResult::kOtherBody;
  }
  if (!IsWearableItemId(id)) {
    return WearItemResult::kInvalid;
  }
  const uint32_t first_word = LoadBe32(id);
  return Wear(manifest, id, first_word & 0xFFFF, {0, 0, 0})
             ? WearItemResult::kWorn
             : WearItemResult::kNoRoom;
}

// Whether a part with |id| is worn.
inline bool IsWearing(const uint8_t* manifest, const uint8_t* id) {
  const uint32_t count = avatar_manifest::CountParts(manifest);
  for (uint32_t i = 0; i < count; ++i) {
    if (SameId(PartRecord(manifest, int(i)), id)) {
      return true;
    }
  }
  return false;
}

// Takes off every worn part whose id |drop| picks (|drop| sees the 16 byte
// id), drops it from the defaults too (a top worn became the top to come
// back), then puts back the defaults left of the required categories left
// bare. A category whose default was dropped stays bare until the caller
// sets another (SetDefault, then RestoreRequired). True when anything came
// off.
template <typename Drop>
inline bool TakeOffParts(uint8_t* manifest, Drop&& drop) {
  bool removed = false;
  for (uint32_t k = 0; k < 4; ++k) {
    uint8_t* fallback = manifest + avatar_manifest::kDefaultParts +
                        k * avatar_manifest::kPartRecordSize;
    if (!avatar_manifest::IsNullId(fallback) &&
        drop(static_cast<const uint8_t*>(fallback))) {
      std::memset(fallback, 0, avatar_manifest::kPartRecordSize);
      removed = true;
    }
  }
  uint32_t count = avatar_manifest::CountParts(manifest);
  for (uint32_t i = 0; i < count;) {
    uint8_t* record = PartRecord(manifest, int(i));
    if (!drop(static_cast<const uint8_t*>(record))) {
      ++i;
      continue;
    }
    std::memmove(record, record + avatar_manifest::kPartRecordSize,
                 (count - 1 - i) * avatar_manifest::kPartRecordSize);
    std::memset(PartRecord(manifest, int(count) - 1), 0,
                avatar_manifest::kPartRecordSize);
    --count;
    removed = true;
  }
  if (removed) {
    RestoreRequired(manifest);
  }
  return removed;
}

}  // namespace avatar_editing
}  // namespace util
}  // namespace kernel
}  // namespace xe

#endif  // XENIA_KERNEL_UTIL_AVATAR_EDITING_H_
