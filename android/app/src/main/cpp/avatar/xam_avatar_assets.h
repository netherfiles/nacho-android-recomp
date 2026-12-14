/**
 ******************************************************************************
 * Xenia : Xbox 360 Emulator Research Project                                 *
 ******************************************************************************
 * Copyright 2025 Ben Vanik. All rights reserved.                             *
 * Released under the BSD license - see LICENSE in the root for more details. *
 ******************************************************************************
 */

#ifndef XENIA_KERNEL_XAM_XAM_AVATAR_ASSETS_H_
#define XENIA_KERNEL_XAM_XAM_AVATAR_ASSETS_H_

#include <array>
#include <cstdint>
#include <filesystem>
#include <map>
#include <span>
#include <string>
#include <vector>

#include "xe_compat.h"

namespace xe {
namespace kernel {
namespace xam {
namespace avatar {

constexpr uint32_t kManifestSize = 0x3E8;

// What the title passed to XamAvatarInitialize that changes how assets are
// built: the skinning version it expects and its coordinate system.
void SetInitializeParameters(uint32_t version, uint32_t coordinate_mode);

// The body type of a manifest: 1 for the stock male body, 2 for the stock
// female one, 0 for anything else.
uint32_t ManifestBodyType(const uint8_t* manifest);

// A part of the AvatarAssetPack the running title ships.
struct CatalogEntry {
  uint16_t index;      // Position in AvatarAssetPack.toc, the stock ID's index.
  uint32_t mask;       // Components it covers (or face texture/shape slot).
  // Byte 4 of the entry, as stock ids carry it: the bodies the part fits,
  // 1 male, 2 female, 3 both.
  uint8_t body_type;
  // Byte 5: whom the part is styled for, the same bits; 0 for extras made
  // for anyone (every face feature and hair fits both bodies, but most are
  // meant for one).
  uint8_t style;
  // Byte 6 of the entry: bit 0 lists it in the avatar editor, bit 1 hides
  // it (the filter EnumerateAssets applies).
  uint8_t listing;
  // The id at +0x9C of the entry: for eyes, the eye shadow made for them.
  std::array<uint8_t, 16> link_id;
  std::string name;
};
// The parts with data, named in the language (an XC_LANGUAGE value, English
// when out of range). Empty when the title has no AvatarAssetPack.
std::vector<CatalogEntry> AssetCatalog(uint32_t language);

// The color trios the stock part at |index| offers for its three tints
// (from its asset, in the AvatarAssetPack), ARGB; empty when it has none.
std::vector<std::array<uint32_t, 3>> PartColorChoices(uint16_t index);
// The same for any part by its ID: a stock part, or an item a title awarded.
std::vector<std::array<uint32_t, 3>> PartColorChoicesOf(const uint8_t* id);

// The 16-byte ID of a stock part: {mask, index, body type} and the stock GUID.
void MakeStockId(uint8_t* id, uint32_t mask, uint16_t index,
                 uint16_t body_type);

// XamAvatarBeginEnumAssets, EnumAssets and EndEnumAssets, which walk the
// AvatarAssetPack through the TOC reader (0x8197C398, 0x8197CE48,
// 0x8197C420). The filter keeps the parts whose mask and body type share a
// bit with the given ones (flags 4 and 8: equal them), listed in the editor
// unless flag 2 asks for the hidden ones too; flag 1 fills the name in the
// language and flag 0x10 matches the second body byte of the entry. Each
// item is 0x2C4 bytes (0x8197E300): the stock ID, the entry, the name
// (UTF-16BE, up to 63 characters) and the pack's bit.
constexpr uint32_t kAssetItemSize = 0x2C4;
void BeginAssetEnumeration(uint32_t mask, uint8_t body_type, uint32_t flags,
                           uint32_t language);
// Writes up to count items to out and returns how many; 0 once the pack is
// walked, without an enumeration, or for a title initialized with a version
// below 4, as xam answers (0x8196B6C0).
uint32_t EnumerateAssets(uint8_t* out, uint32_t count);
void EndAssetEnumeration();

// Fills count manifests with random avatars of the allowed body types (1
// male, 2 female, 3 either), as xam's generator does. False without an
// AvatarAssetPack.
bool RandomManifests(uint8_t* out, uint32_t count, uint32_t body_types);

// WearNow's handler (xam 17559 0x81982890) once it has the manifest: puts the
// asset |id| on it. 0 and |*changed| false when the asset isn't made for the
// manifest's body (nothing is done); 0x80070057 for a mask outside 0x1FFC
// (textures and shapes aren't worn); else 0x8196D1B0's result, and the manifest
// is changed only when that is 0.
X_HRESULT WearPart(uint8_t* manifest, const uint8_t* id, bool* changed);

// XamAvatarGetAssetBinary: the STRB of an installed avatar item (see
// util/avatar_asset_binary.h) into the title's buffer. |capacity_address| is
// the guest word that holds the buffer's size going in and the asset's coming
// out. An HRESULT: 0, or what the xam gives (0x8007000E when the buffer is too
// small, 0x80004005 when the asset is not there or is not installed).
X_HRESULT GetAssetBinary(const uint8_t* id, uint32_t flags,
                         uint32_t capacity_address, uint32_t buffer_address);

// Appends a part record for the asset |id| to a manifest, so GetAssets looks
// the asset up: the record is the id, the component mask (the low 16 bits of
// the id's first word) and no colors. False when the manifest has no room.
// Only for the avatar_debug_wear_item developer option.
bool AddPartToManifest(uint8_t* manifest, const uint8_t* id);

// Sizes of the two buffers XamAvatarGetAssets fills for a component mask.
void GetAssetsResultSize(uint16_t component_mask, uint32_t* result_size,
                         uint32_t* gpu_resource_size);

// Adds a title supplied asset to the manifest in guest memory, as xam's
// avatar app does.
X_HRESULT SetCustomAsset(uint32_t buffer_size, uint32_t asset_data_ptr,
                         uint32_t custom_color_count,
                         uint32_t custom_colors_ptr, uint32_t slot_enabled,
                         uint32_t manifest_ptr);

// Reads an animation into the title's animation (0x5990 bytes, its data
// where +0x598C points, with room for +0x5988 bytes), as xam does.
X_HRESULT LoadAnimation(const uint8_t* id, uint32_t output_ptr);

// Builds the components of the manifest into the title's buffers.
X_HRESULT GetAssets(const uint8_t* manifest, uint16_t component_mask,
                    uint32_t flags, uint32_t result_buffer_ptr,
                    uint32_t gpu_resource_buffer_ptr);

// The avatar of a manifest built on the host, for the emulator's own UI: the
// same components XamAvatarGetAssets gives a title, read back out of the
// buffers into plain arrays.
struct HostAvatarMesh {
  uint32_t component = 0;  // index into HostAvatar::components
  uint32_t vertex_type = 0;
  // Per vertex: position, unit normal and the texture coordinate sets
  // (vertex_type of them, up to 7).
  std::vector<std::array<float, 3>> positions;
  std::vector<std::array<float, 3>> normals;
  std::vector<std::array<float, 14>> uvs;
  // The raw packed fields at +0x10, +0x14 and +0x18 of each vertex.
  std::vector<std::array<uint32_t, 3>> packed;
  std::vector<uint16_t> indices;
  struct Subset {
    uint32_t type = 0;
    uint32_t id = 0;
    uint16_t a = 0, b = 0;
    uint32_t c = 0;
    std::array<float, 4> color = {};
  };
  std::vector<Subset> subsets;
};
struct HostAvatarTexture {
  uint32_t format = 0;
  uint32_t width = 0, height = 0;
  uint32_t slices = 0, slice_size = 0;
  // The texture as the GPU buffer holds it (DXT blocks, maybe tiled).
  std::vector<uint8_t> data;
  // The first slice decoded, width * height RGBA bytes; empty when the
  // format isn't one the pack uses.
  std::vector<uint8_t> rgba;
};
struct HostAvatarComponent {
  uint16_t mask = 0;
  std::array<uint8_t, 16> id = {};
  std::vector<HostAvatarTexture> textures;
};
// A bone of the stock skeleton in model space (the coordinates the meshes
// are in): |rest| as the meshes are modelled, |posed| with the manifest's
// height and weight applied, which is what moves the meshes.
struct HostAvatarBone {
  uint32_t parent = 0xFF;
  std::array<float, 3> rest_position = {};
  std::array<float, 4> rest_rotation = {0, 0, 0, 1};
  std::array<float, 3> position = {};
  std::array<float, 4> rotation = {0, 0, 0, 1};
  std::array<float, 3> scale = {1, 1, 1};
};
// A key of an item's animation (block 1) for one bone: local to its
// parent, on top of the rest pose (the position added to the rest offset,
// the rotation after the rest rotation).
struct HostAnimationKey {
  std::array<float, 3> position = {};
  std::array<float, 4> rotation = {0, 0, 0, 1};
  std::array<float, 3> scale = {1, 1, 1};
};
// The animation an animated prop carries: the whole avatar (the stock
// skeleton's bones) and the prop's own skeleton, a key per bone and frame.
struct HostAvatarAnimation {
  float fps = 30.0f;
  uint32_t frames = 0;
  uint32_t body_bones = 0, prop_bones = 0;
  std::vector<HostAnimationKey> body;  // frames * body_bones
  std::vector<HostAnimationKey> prop;  // frames * prop_bones
};
struct HostAvatar {
  std::vector<HostAvatarComponent> components;
  std::vector<HostAvatarMesh> meshes;
  std::vector<HostAvatarBone> bones;
  // A prop with a skeleton of its own (component 0x1000): its bones, the
  // meshes of that component skinned to them, and its animation.
  std::vector<HostAvatarBone> prop_bones;
  HostAvatarAnimation animation;
};

// Decodes the animation block (STRB block 1) of an item; |block| is the
// block's body.
bool DecodeHostAnimation(std::span<const uint8_t> block,
                         HostAvatarAnimation* out);

// STRBs of avatar items by asset id, for assets that aren't installed (the
// awards a game ships, before they are earned).
using HostAssetMap = std::map<std::array<uint8_t, 16>, std::vector<uint8_t>>;

// Builds every component of |manifest| into |out| through guest memory the
// way GetAssets fills a title's buffers, from the AvatarAssetPack at
// dcc::AvatarPackPath() (|fallback_package| is ignored). Assets in
// |extra_assets| are taken from there before the installed items. Safe to
// call from any host thread: the title's GetAssets waits for it.
bool BuildHostAvatar(const uint8_t* manifest, HostAvatar* out,
                     const std::filesystem::path& fallback_package = {},
                     const HostAssetMap* extra_assets = nullptr);

}  // namespace avatar
}  // namespace xam
}  // namespace kernel
}  // namespace xe

#endif  // XENIA_KERNEL_XAM_XAM_AVATAR_ASSETS_H_
