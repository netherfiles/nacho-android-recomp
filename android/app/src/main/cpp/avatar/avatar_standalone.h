// nacho-recomp: the avatar code without the ReXGlue runtime, for the launcher
// (built with DCC_AVATAR_STANDALONE; see xe_compat.h).
//
// The avatar builder (xam_avatar_assets.cpp) writes what it builds into
// guest memory, the way the xam hands it to a title, and reads it back from
// there. Here that memory is a few blocks of host memory with addresses of
// their own; and its log lines go to a function the launcher sets.

#pragma once

#include <cstdint>
#include <format>
#include <functional>
#include <string>
#include <utility>

namespace xe {

// Guest memory, made of host blocks: GuestAlloc gives each a range of
// addresses that GuestPointer turns back into the host's.
uint32_t GuestAlloc(uint32_t size, uint32_t alignment);
void GuestFree(uint32_t address);
uint8_t* GuestPointer(uint32_t address);
bool GuestReadable(uint32_t address, uint32_t size);
inline void GuestWritten(uint32_t, uint32_t) {}  // no GPU to tell

// Where the avatar code's log lines go: 'E', 'W', 'I' or 'D', and the line.
// Nowhere until set.
void SetAvatarLog(std::function<void(char level, const std::string& line)> log);
void AvatarLog(char level, const std::string& line);

}  // namespace xe

#define DCC_AVATAR_LOG_(level, ...) ::xe::AvatarLog(level, std::format(__VA_ARGS__))
#define XELOGE(...) DCC_AVATAR_LOG_('E', __VA_ARGS__)
#define XELOGW(...) DCC_AVATAR_LOG_('W', __VA_ARGS__)
#define XELOGI(...) DCC_AVATAR_LOG_('I', __VA_ARGS__)
#define XELOGD(...) DCC_AVATAR_LOG_('D', __VA_ARGS__)
