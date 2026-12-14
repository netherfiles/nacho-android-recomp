// Camada de compatibilidade: o código de avatar vem do Kixenia (fork do Xenia,
// licença BSD, ver LICENSE.kixenia). Aqui ficam as poucas peças do Xenia que
// ele usa, implementadas em cima do runtime do ReXGlue.
//
// Com DCC_AVATAR_STANDALONE (o launcher), sem o ReXGlue: a "memória do
// guest" é um punhado de blocos do host (avatar_standalone.h) e os logs vão
// para um callback.
#pragma once

#include <algorithm>
#include <bit>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <type_traits>

#ifdef DCC_AVATAR_STANDALONE
#include "avatar_standalone.h"
#else
// Nacho Android: o SDK pinado (0.10.0) não tem guest_memory.h/heap.h/
// title_runtime.h; os equivalentes são rex/system/xmemory.h +
// kernel_state.h (REX_KERNEL_MEMORY) e rex/logging.h.
#include <rex/logging.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>
#include <rex/thread/mutex.h>
#endif

// --- asserts ----------------------------------------------------------------
#ifndef assert_true
#define assert_true(x) assert(x)
#define assert_false(x) assert(!(x))
#define assert_zero(x) assert((x) == 0)
#define assert_not_zero(x) assert((x) != 0)
#define assert_not_null(x) assert((x) != nullptr)
#define assert_always(...) assert(false)
#define assert_unhandled_case(x) assert(false)
#endif

// --- logging ----------------------------------------------------------------
#ifndef DCC_AVATAR_STANDALONE
#define XELOGE(...) REXLOG_ERROR(__VA_ARGS__)
#define XELOGW(...) REXLOG_WARN(__VA_ARGS__)
#define XELOGI(...) REXLOG_INFO(__VA_ARGS__)
#define XELOGD(...) REXLOG_DEBUG(__VA_ARGS__)
#endif

// --- tipos e códigos do Xbox ------------------------------------------------
using X_HRESULT = uint32_t;
using X_STATUS = uint32_t;
using X_RESULT = uint32_t;
#ifndef X_E_SUCCESS
constexpr X_HRESULT X_E_SUCCESS = 0;
constexpr X_HRESULT X_E_FAIL = 0x80004005;
constexpr X_HRESULT X_E_INVALIDARG = 0x80070057;
constexpr X_HRESULT X_E_OUTOFMEMORY = 0x8007000E;
constexpr X_STATUS X_STATUS_SUCCESS = 0;
#endif  // X_E_SUCCESS
#ifndef XSUCCEEDED
#define XSUCCEEDED(hr) ((int32_t)(hr) >= 0)
#define XFAILED(hr) ((int32_t)(hr) < 0)
#endif

namespace xe {

// --- byte order -------------------------------------------------------------
template <typename T>
inline T byte_swap(T value) {
  if constexpr (sizeof(T) == 1) {
    return value;
  } else if constexpr (std::is_integral_v<T> || std::is_enum_v<T>) {
    using U = std::make_unsigned_t<std::conditional_t<std::is_enum_v<T>, int, T>>;
    if constexpr (std::is_enum_v<T>) {
      return static_cast<T>(std::byteswap(static_cast<std::underlying_type_t<T>>(value)));
    } else {
      return static_cast<T>(std::byteswap(static_cast<U>(value)));
    }
  } else if constexpr (std::is_same_v<T, float>) {
    return std::bit_cast<float>(std::byteswap(std::bit_cast<uint32_t>(value)));
  } else if constexpr (std::is_same_v<T, double>) {
    return std::bit_cast<double>(std::byteswap(std::bit_cast<uint64_t>(value)));
  } else {
    static_assert(sizeof(T) == 0, "byte_swap: tipo não suportado");
  }
}

template <typename T>
inline T load(const void* p) {
  T v;
  std::memcpy(&v, p, sizeof(T));
  return v;
}
template <typename T>
inline T load_and_swap(const void* p) {
  return byte_swap(load<T>(p));
}
template <typename T>
inline void store(void* p, T v) {
  std::memcpy(p, &v, sizeof(T));
}
template <typename T>
inline void store_and_swap(void* p, T v) {
  store<T>(p, byte_swap(v));
}

// --- math -------------------------------------------------------------------
template <typename T, size_t N>
constexpr size_t countof(T (&)[N]) {
  return N;
}
template <typename T, typename V>
constexpr T align(T value, V alignment) {
  return (value + T(alignment) - 1) & ~(T(alignment) - 1);
}
template <typename T>
constexpr T round_up(T value, T multiple) {
  return value ? ((value + multiple - 1) / multiple) * multiple : multiple;
}
template <typename T>
constexpr bool is_pow2(T value) {
  return value && !(value & (value - 1));
}
inline bool bit_scan_forward(uint32_t v, uint32_t* out) {
  if (!v) return false;
  *out = static_cast<uint32_t>(std::countr_zero(v));
  return true;
}
inline bool bit_scan_forward(uint64_t v, uint32_t* out) {
  if (!v) return false;
  *out = static_cast<uint32_t>(std::countr_zero(v));
  return true;
}

#ifndef DCC_AVATAR_STANDALONE
// --- memória do guest (ReXGlue 0.10.0, adaptado no Nacho Android) ----------
// No SDK novo isto era GuestAddressSpace via REX_RUNTIME()->GetGuestHeap();
// aqui é rex::memory::Memory via REX_KERNEL_MEMORY(), com a mesma API.
inline rex::memory::Memory& guest_address_space() {
  return *REX_KERNEL_MEMORY();
}

inline uint8_t* GuestPointer(uint32_t address) {
  return guest_address_space().TranslateVirtual<uint8_t*>(address);
}
inline uint32_t GuestAlloc(uint32_t size, uint32_t alignment) {
  return guest_address_space().SystemHeapAlloc(size, alignment);
}
inline void GuestFree(uint32_t address) { guest_address_space().SystemHeapFree(address); }

// Depois de escrever na memória do guest pelo host: dispara os callbacks da
// memória física no trecho, para a GPU largar o que guardou dele.
inline void GuestWritten(uint32_t address, uint32_t length) {
  if (!address || !length) {
    return;
  }
  auto* heap = guest_address_space().LookupHeap(address);
  if (heap && heap->heap_type() == rex::memory::HeapType::kGuestPhysical) {
    static_cast<rex::memory::PhysicalHeap*>(heap)->TriggerCallbacks(
        rex::thread::global_critical_region::AcquireDirect(), address, length, true, true,
        true);
  }
}

// Se [address, address + size) é memória do guest alocada e legível: um
// endereço guardado num manifest pode apontar para o que já se foi.
inline bool GuestReadable(uint32_t address, uint32_t size) {
  if (!size || uint64_t(address) + size > 0x100000000ull) {
    return false;
  }
  auto& space = guest_address_space();
  auto* heap = space.LookupHeap(address);
  if (!heap) {
    return false;
  }
  const uint32_t page = heap->page_size();
  const uint32_t last = address + size - 1;
  for (uint64_t at = address & ~uint64_t(page - 1); at <= last; at += page) {
    if (space.LookupHeap(uint32_t(at)) != heap) {
      return false;
    }
    uint32_t protect = 0;
    if (!heap->QueryProtect(uint32_t(at), &protect) ||
        !(protect & rex::memory::kMemoryProtectRead)) {
      return false;
    }
  }
  return true;
}
#endif

}  // namespace xe
