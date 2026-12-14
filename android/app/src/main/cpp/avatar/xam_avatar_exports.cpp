// Doritos Crash Course recompilado — suporte a avatares.
//
// Substitui os stubs do runtime do ReXGlue para as exports de avatar do XAM e
// para a descompressão LZX do kernel (LDI*), que a lib estática XAVATAR do jogo
// usa. A montagem dos assets vem do Kixenia (fork do Xenia, BSD; ver
// LICENSE.kixenia), adaptada em xam_avatar_assets.cpp.
//
// Arquivos necessários (pasta do jogo no aparelho, ex.: /sdcard/Doritos, ou
// a subpasta avatar/ dela; DCC_AVATAR_DIR tem prioridade se definido):
//   AvatarAssetPack.toc  — de $SystemUpdate/FFFE07DF00000002 (atualização 17559)
//   manifest.bin         — opcional; sem ele o avatar é aleatório/padrão
// Adaptado do Nacho-recomp (GPLv3) para o SDK ReXGlue 0.10.0 do port Android:
// sem editor de avatar, sem profile_store e sem notificação de troca — só
// os exports que o jogo chama. prepare_avatar.py do projeto original gera
// o .toc a partir do FFFE07DF00000002.

#include <array>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>

#include <rex/hook.h>
#include <rex/logging.h>
#include <rex/system/kernel_state.h>
#include <rex/types.h>

#include "avatar_profile.h"
#include "lzx_frame.h"
#include "xam_avatar_assets.h"
#include "xe_compat.h"

namespace avatar = xe::kernel::xam::avatar;

// ---------------------------------------------------------------------------
// Onde ficam os arquivos do avatar
// ---------------------------------------------------------------------------
namespace dcc {

namespace {
std::mutex game_dir_mutex;
std::filesystem::path game_dir;
}  // namespace

void SetAvatarGameDir(const std::filesystem::path& dir) {
  std::lock_guard lock(game_dir_mutex);
  game_dir = dir;
}

static std::filesystem::path FindAvatarFile(const char* name) {
  std::vector<std::filesystem::path> dirs;
  if (const char* env = std::getenv("DCC_AVATAR_DIR")) {
    dirs.emplace_back(env);
  }
  {
    std::lock_guard lock(game_dir_mutex);
    if (!game_dir.empty()) {
      dirs.push_back(game_dir);
      dirs.push_back(game_dir / "avatar");
    }
  }
  // Fallback fixo do port: a pasta do jogo no aparelho.
  dirs.emplace_back("/sdcard/Doritos");
  dirs.emplace_back("/sdcard/Doritos/avatar");
  dirs.emplace_back(std::filesystem::current_path() / "avatar");
  for (const auto& dir : dirs) {
    std::error_code ec;
    if (std::filesystem::exists(dir / name, ec)) {
      return dir / name;
    }
  }
  return dirs.front() / name;
}

std::filesystem::path AvatarPackPath() {
  return FindAvatarFile("AvatarAssetPack.toc");
}

std::filesystem::path AvatarDir() {
  return FindAvatarFile("manifest.bin").parent_path();
}

static std::filesystem::path ActiveManifestPath() {
  return FindAvatarFile("manifest.bin");
}

}  // namespace dcc

namespace {

uint8_t* Guest(uint32_t address) {
  return address ? xe::guest_address_space().TranslateVirtual<uint8_t*>(address) : nullptr;
}

// Completa um XOVERLAPPED do jogo, como o XAM faz depois de uma operação.
// SDK 0.10.0: KernelState::CompleteOverlappedImmediateEx (sem
// IOverlappedDispatcher). result segue a convenção do projeto original:
// X_ERROR_SUCCESS (0) ou X_ERROR_FUNCTION_FAILED (0x65B), extended = HRESULT.
uint32_t CompleteOverlapped(uint32_t overlapped, X_HRESULT hr) {
  REX_KERNEL_STATE()->CompleteOverlappedImmediateEx(
      overlapped, XSUCCEEDED(hr) ? 0u : 0x65Bu, hr, 0u);
  return 0x3E5u;  // X_ERROR_IO_PENDING
}

uint32_t Finish(uint32_t overlapped, X_HRESULT hr) {
  return overlapped ? CompleteOverlapped(overlapped, hr) : hr;
}

// Manifests por usuário: o 0 vem do perfil (manifest.bin); os outros jogadores
// (tela dividida) ganham um avatar aleatório, mantido durante a sessão.
std::mutex manifest_mutex;
std::map<uint32_t, std::array<uint8_t, avatar::kManifestSize>> manifests;

bool LoadManifest(uint32_t user_index, uint8_t* out) {
  std::lock_guard lock(manifest_mutex);
  auto found = manifests.find(user_index);
  if (found == manifests.end()) {
    std::array<uint8_t, avatar::kManifestSize> manifest{};
    bool ok = false;
    if (user_index == 0) {
      const auto path = dcc::ActiveManifestPath();
      std::ifstream in(path, std::ios::binary);
      if (in.read(reinterpret_cast<char*>(manifest.data()), manifest.size())) {
        REXLOG_INFO("Avatar: manifest do usuário 0 lido de '{}'", path.string());
        ok = true;
      } else {
        REXLOG_WARN("Avatar: '{}' não encontrado, usando um avatar aleatório", path.string());
      }
    }
    if (!ok && !avatar::RandomManifests(manifest.data(), 1, 3)) {
      return false;
    }
    found = manifests.emplace(user_index, manifest).first;
  }
  std::memcpy(out, found->second.data(), avatar::kManifestSize);
  return true;
}

}  // namespace

namespace {

// ---------------------------------------------------------------------------
// XamAvatar*
// ---------------------------------------------------------------------------

u32 XamAvatarInitialize(u32 version, u32 coordinate_mode, u32 /*processor*/,
                        u32 /*function_ptrs*/, u32 /*unk5*/, u32 /*unk6*/) {
  REXLOG_INFO("Avatar: XamAvatarInitialize(versão {}, coordenadas {})", version,
              coordinate_mode);
  avatar::SetInitializeParameters(version, coordinate_mode);
  return 0;
}

void XamAvatarShutdown() {}

u32 XamAvatarGetManifestLocalUser(u32 user_index, u32 manifest_ptr, u32 overlapped) {
  X_HRESULT hr = X_E_SUCCESS;
  if (user_index >= 4 || !manifest_ptr) {
    hr = X_E_INVALIDARG;
  } else if (!LoadManifest(user_index, Guest(manifest_ptr))) {
    hr = X_E_FAIL;
  }
  REXLOG_INFO("Avatar: GetManifestLocalUser(usuário {}) = {:08X}", user_index, hr);
  return Finish(overlapped, hr);
}

u32 XamAvatarGetAssetsResultSize(u32 component_mask, u32 result_size_ptr, u32 gpu_size_ptr) {
  uint32_t result_size = 0, gpu_size = 0;
  avatar::GetAssetsResultSize(static_cast<uint16_t>(component_mask), &result_size, &gpu_size);
  if (auto* p = Guest(result_size_ptr)) xe::store_and_swap<uint32_t>(p, result_size);
  if (auto* p = Guest(gpu_size_ptr)) xe::store_and_swap<uint32_t>(p, gpu_size);
  return 0;
}

u32 XamAvatarGetAssets(u32 manifest_ptr, u32 component_mask, u32 flags, u32 result_buffer,
                       u32 gpu_buffer, u32 overlapped) {
  std::array<uint8_t, avatar::kManifestSize> manifest{};
  X_HRESULT hr = X_E_INVALIDARG;
  if (auto* src = Guest(manifest_ptr)) {
    std::memcpy(manifest.data(), src, manifest.size());  // o XAM trabalha numa cópia
    hr = avatar::GetAssets(manifest.data(), static_cast<uint16_t>(component_mask), flags,
                           result_buffer, gpu_buffer);
  }
  REXLOG_INFO("Avatar: GetAssets(máscara {:04X}, flags {:X}) = {:08X}", component_mask, flags, hr);
  return Finish(overlapped, hr);
}

u32 XamAvatarLoadAnimation(u32 asset_id_ptr, u32 /*flags*/, u32 output, u32 overlapped) {
  X_HRESULT hr = X_E_INVALIDARG;
  if (auto* id = Guest(asset_id_ptr); id && output) {
    hr = avatar::LoadAnimation(id, output);
    REXLOG_DEBUG("Avatar: LoadAnimation({:016X}) = {:08X}", xe::load_and_swap<uint64_t>(id), hr);
  }
  return Finish(overlapped, hr);
}

u32 XamAvatarGetMetadataRandom(u32 body_type, u32 count, u32 out_ptr, u32 overlapped) {
  X_HRESULT hr = X_E_INVALIDARG;
  if (!(body_type & ~3u) && count && count <= 100 && out_ptr) {
    hr = avatar::RandomManifests(Guest(out_ptr), count, body_type) ? X_E_SUCCESS : X_E_FAIL;
  }
  return Finish(overlapped, hr);
}

u32 XamAvatarGetMetadataSignedOutProfileCount(u32 count_ptr, u32 overlapped) {
  // Nenhum perfil deslogado com avatar.
  if (auto* p = Guest(count_ptr)) xe::store_and_swap<uint32_t>(p, 0);
  return Finish(overlapped, X_E_SUCCESS);
}

u32 XamAvatarGetMetadataSignedOutProfile(u32 /*index*/, u32 /*out_ptr*/, u32 overlapped) {
  constexpr X_HRESULT kNoMoreFiles = 0x80070012;
  return Finish(overlapped, kNoMoreFiles);
}

// ---------------------------------------------------------------------------
// LDI* — descompressão LZX do kernel (contextos guardados no host)
// ---------------------------------------------------------------------------
constexpr uint32_t kLdiErrorNone = 0;
constexpr uint32_t kLdiErrorNotEnoughMemory = 1;
constexpr uint32_t kLdiErrorBadParameters = 2;
constexpr uint32_t kLdiErrorBufferOverflow = 3;
constexpr uint32_t kLdiErrorFailed = 4;
constexpr uint32_t kLdiErrorConfiguration = 5;
constexpr uint32_t kLdiFrameSize = 0x8000;
constexpr uint32_t kLdiSourceBufferMin = kLdiFrameSize + 0x1800;

std::mutex ldi_mutex;
std::map<uint32_t, std::unique_ptr<LzxFrameDecoder>> ldi_contexts;
uint32_t ldi_next_handle = 0x4C440001;  // 'LD' + contador

LzxFrameDecoder* LookupLdi(uint32_t handle) {
  auto it = ldi_contexts.find(handle);
  return it == ldi_contexts.end() ? nullptr : it->second.get();
}

u32 LDICreateDecompression(u32 /*data_block_max*/, u32 configuration_ptr, u32 /*alloc*/,
                           u32 /*free*/, u32 /*unknown*/, u32 source_buffer_min_ptr,
                           u32 handle_ptr) {
  auto* configuration = Guest(configuration_ptr);
  auto* handle_out = Guest(handle_ptr);
  if (!configuration || !handle_out) {
    return kLdiErrorBadParameters;
  }
  const uint32_t window_size = xe::load_and_swap<uint32_t>(configuration);
  if (!xe::is_pow2(window_size) || window_size < 0x8000 || window_size > 0x200000) {
    return kLdiErrorConfiguration;
  }
  auto decoder = std::make_unique<LzxFrameDecoder>(window_size);
  if (!decoder->Reset()) {
    return kLdiErrorNotEnoughMemory;
  }
  std::lock_guard lock(ldi_mutex);
  const uint32_t handle = ldi_next_handle++;
  ldi_contexts.emplace(handle, std::move(decoder));
  xe::store_and_swap<uint32_t>(handle_out, handle);
  if (auto* p = Guest(source_buffer_min_ptr)) {
    xe::store_and_swap<uint32_t>(p, kLdiSourceBufferMin);
  }
  return kLdiErrorNone;
}

u32 LDIDecompress(u32 handle, u32 source, u32 source_size, u32 dest, u32 dest_size_ptr) {
  auto* dest_size_p = Guest(dest_size_ptr);
  if (!source || !dest || !dest_size_p) {
    return kLdiErrorBadParameters;
  }
  std::lock_guard lock(ldi_mutex);
  auto* decoder = LookupLdi(handle);
  if (!decoder) {
    return kLdiErrorBadParameters;
  }
  const uint32_t frame_size = xe::load_and_swap<uint32_t>(dest_size_p);
  if (frame_size > kLdiFrameSize) {
    return kLdiErrorBufferOverflow;
  }
  if (source_size > kLdiSourceBufferMin) {
    return kLdiErrorBadParameters;
  }
  if (frame_size && !decoder->Decompress(Guest(source), source_size, Guest(dest), frame_size)) {
    REXLOG_ERROR("LDIDecompress: quadro de {:X} bytes em {:08X} não inflou para {:X}",
                 source_size, source, frame_size);
    xe::store_and_swap<uint32_t>(dest_size_p, 0);
    return kLdiErrorFailed;
  }
  xe::store_and_swap<uint32_t>(dest_size_p, frame_size);
  return kLdiErrorNone;
}

u32 LDIResetDecompression(u32 handle) {
  std::lock_guard lock(ldi_mutex);
  auto* decoder = LookupLdi(handle);
  if (!decoder) {
    return kLdiErrorBadParameters;
  }
  return decoder->Reset() ? kLdiErrorNone : kLdiErrorNotEnoughMemory;
}

u32 LDIDestroyDecompression(u32 handle) {
  std::lock_guard lock(ldi_mutex);
  return ldi_contexts.erase(handle) ? kLdiErrorNone : kLdiErrorBadParameters;
}

}  // namespace

REX_EXPORT(__imp__XamAvatarInitialize, XamAvatarInitialize)
REX_EXPORT(__imp__XamAvatarShutdown, XamAvatarShutdown)
REX_EXPORT(__imp__XamAvatarGetManifestLocalUser, XamAvatarGetManifestLocalUser)
REX_EXPORT(__imp__XamAvatarGetAssetsResultSize, XamAvatarGetAssetsResultSize)
REX_EXPORT(__imp__XamAvatarGetAssets, XamAvatarGetAssets)
REX_EXPORT(__imp__XamAvatarLoadAnimation, XamAvatarLoadAnimation)
REX_EXPORT(__imp__XamAvatarGetMetadataRandom, XamAvatarGetMetadataRandom)
REX_EXPORT(__imp__XamAvatarGetMetadataSignedOutProfileCount,
           XamAvatarGetMetadataSignedOutProfileCount)
REX_EXPORT(__imp__XamAvatarGetMetadataSignedOutProfile, XamAvatarGetMetadataSignedOutProfile)
REX_EXPORT(__imp__LDICreateDecompression, LDICreateDecompression)
REX_EXPORT(__imp__LDIDecompress, LDIDecompress)
REX_EXPORT(__imp__LDIResetDecompression, LDIResetDecompression)
REX_EXPORT(__imp__LDIDestroyDecompression, LDIDestroyDecompression)
