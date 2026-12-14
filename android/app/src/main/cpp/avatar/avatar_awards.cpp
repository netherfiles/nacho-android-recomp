// Nacho Android: os itens de prêmio da title update (AvatarAwards) NÃO foram
// portados — o jogo base não os usa e o professor não tem a TU instalada.
// FindAsset devolve vazio e o chamador (xam_avatar_assets.cpp) já trata
// "asset do título não instalado" com log, sem quebrar o avatar do pack.
// Se um dia a TU entrar, portar avatar_awards.cpp do Nacho-recomp (GPLv3).
#include "avatar_awards.h"

namespace dcc::avatar_awards {

std::optional<std::span<const uint8_t>> FindAsset(const uint8_t* /*id*/) {
  return std::nullopt;
}

}  // namespace dcc::avatar_awards
