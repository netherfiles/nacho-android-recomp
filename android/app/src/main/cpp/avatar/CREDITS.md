# Avatar — créditos e licenças

Código adaptado do **Nacho-recomp** (Otakinho-Radiscal), porte de PC do
Doritos Crash Course com ReXGlue: https://github.com/Otakinho-Radiscal/Nacho-recomp
Licença do projeto: **GPLv3**. Arquivos trazidos de `src/avatar/`:
`xam_avatar_exports.cpp`, `xam_avatar_assets.cpp/.h`, `lzx_frame.cpp/.h`,
`avatar_profile.h`, `avatar_standalone.h`, `texture_address.h`,
`xe_compat.h`, `avatar_awards.h`, `util/avatar_asset_binary.h`,
`util/avatar_manifest.h`, `util/avatar_editing.h`.

A montagem de assets vem do **Kixenia** (fork do Xenia), licença BSD —
ver `LICENSE.kixenia` nesta pasta. O decodificador LZX usa o libmspack
(LGPL), já presente no SDK ReXGlue.

Adaptações do Nacho Android (SDK ReXGlue 0.10.0): cola de guest memory,
overlapped e paths reescrita em `xe_compat.h`/`xam_avatar_exports.cpp`;
editor de avatar, profile_store e AvatarAwards não portados
(`avatar_awards.cpp` documenta o porquê).

Nenhum asset da Microsoft é distribuído aqui: `AvatarAssetPack.toc` é
extraído pelo próprio usuário da atualização de sistema 17559 do Xbox 360
(`$SystemUpdate/FFFE07DF00000002`) e colocado na pasta do jogo no aparelho.
