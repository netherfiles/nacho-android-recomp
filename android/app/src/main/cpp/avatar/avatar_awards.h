// nacho-recomp: the avatar items the game awards.
//
// The title update awards two avatar items: a helicopter and a Union Jack hat. Their packages
// come inside update/AvatarAwards (a PIRS package of two avatar item packages, content type
// 0x9000), each holding the item's STRB file and an icon. The game awards them through
// XUserAwardAvatarAssets, by award number; the console then keeps the item for the profile and
// lists it in its avatar editor. Here the packages are read when the title starts, the awards are
// kept per profile (avatar_awards.txt in the profile's folder), the avatar builder finds the items
// by their asset IDs, and the editor lists those the profile was awarded.

#pragma once

#include <array>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <optional>
#include <span>
#include <string>
#include <vector>

namespace dcc::avatar_awards {

struct Award {
  // The asset ID, which a manifest names the item by: the component mask, the award number, the
  // source (1: a title's item) and the bodies it fits in the low bits of byte 7, and the title ID
  // in the last four bytes.
  std::array<uint8_t, 16> id = {};
  uint32_t mask = 0;
  uint16_t award = 0;
  std::string name;
  std::vector<uint8_t> asset;  // The STRB file.
  std::vector<uint8_t> icon;   // icon.png, when the package has one.
};

// Reads the award packages of the title from |package|. Nothing when it is missing.
void Load(const std::filesystem::path& package, uint32_t title_id);

// The award whose asset ID is |id|, or null.
const Award* Find(const uint8_t* id);

// The STRB file of an awarded item, by its asset ID.
std::optional<std::span<const uint8_t>> FindAsset(const uint8_t* id);

// Every award the title has, in the order they were read.
std::vector<const Award*> All();

// The awards the active profile was given, in the order they came.
std::vector<const Award*> Owned();

// Whether the active profile has the award numbered |award|.
bool IsOwned(uint32_t award);

// Gives the award numbered |award| (XUserAwardAvatarAssets' number) to the active profile.
void Grant(uint32_t award);

// Calls |listener| when an award is given to the profile for the first time,
// on the thread that gave it (the guide shows a pop-up).
void OnGranted(std::function<void(const Award&)> listener);

}  // namespace dcc::avatar_awards
