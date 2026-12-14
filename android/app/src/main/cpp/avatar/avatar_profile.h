// nacho-recomp: the avatar of each local player, as the XamAvatar* exports
// hand it to the game and the avatar editor changes it.
//
// Player 1's avatar is the manifest.bin of the profile picked at start
// (profiles/<gamertag>/), or avatar/manifest.bin when no profile is in use;
// the other players get a random one for the session. The asset pack is
// avatar/AvatarAssetPack.toc (tools/prepare_avatar.py), found in
// DCC_AVATAR_DIR, ./avatar or next to the game's folder.

#pragma once

#include <cstdint>
#include <filesystem>
#include <string>

namespace dcc {

// Nacho Android: pasta do jogo no aparelho (ex.: /sdcard/Doritos), informada
// pelo main.cpp. AvatarAssetPack.toc e manifest.bin são procurados nela e
// na subpasta avatar/ dela.
void SetAvatarGameDir(const std::filesystem::path& dir);

// The AvatarAssetPack.toc the avatars are built from.
std::filesystem::path AvatarPackPath();

// The folder the avatar files are read from and saved to.
std::filesystem::path AvatarDir();

// (Nacho Android: sem editor de avatar — GetUserManifest/SaveUserManifest/
// UserManifestRevision do projeto original não foram portados.)

}  // namespace dcc
