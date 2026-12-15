#!/usr/bin/env python3
"""Apply Nacho bring-up patches to the pinned ReXGlue SDK checkout.

The Android workflow downloads a pristine SDK and then runs this script.
Every replacement is anchored and idempotent: if upstream moves, the build
fails loudly instead of silently producing an APK without the diagnostics.
"""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import sys

# Pinned SDK identity (must match .github/workflows/android.yml env).
SDK_COMMIT = "0c7b01a0ac0479801757507d80533f662fa0815d"
SDK_REPO = "https://github.com/rexglue/rexglue-sdk.git"
ANDROID_PATCH_URL = (
    "https://raw.githubusercontent.com/EvilNathan/cod3-android/"
    "f9b9dc4563756b01ffeb821d2db4aa56853943b8/android/patches/"
    "rexglue-android.patch"
)


def _sdk_tree_is_pinned(sdk: pathlib.Path) -> tuple[bool, str]:
    """Detect a mixed/foreign SDK tree restored from the CI cache.

    The workflow caches the whole rexglue-sdk directory under a fixed
    key and actions/cache does not re-save on an exact hit, so a tree
    saved by an older/different run can be restored forever. Runs #47
    and #48 compiled against a tree that is NOT the pinned 0.10.0:
    #47 saw include/rex/arch/fpscr.h (pinned layout is rex/platform/)
    and guest_memory_ references the pinned runtime header does not
    declare; #48 then failed inside libc++ __iterator headers, the
    classic symptom of a header tree mixed across versions.
    """
    if not (sdk / "include/rex/platform/fpscr.h").is_file():
        return False, "include/rex/platform/fpscr.h missing"
    if (sdk / "include/rex/arch/fpscr.h").is_file():
        return False, "include/rex/arch/fpscr.h present (newer SDK layout)"
    for root in (sdk / "src", sdk / "include/rex"):
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.suffix not in (".cpp", ".h", ".hpp", ".cc"):
                continue
            if path.is_symlink() or not path.is_file():
                continue
            if "guest_memory_" in path.read_text(errors="ignore"):
                return False, f"guest_memory_ reference in {path}"
    return True, "pinned layout"


def ensure_pinned_sdk(sdk: pathlib.Path) -> None:
    """Self-heal a poisoned CI cache without touching the workflow.

    If the restored SDK tree is not the pinned one, re-fetch the
    pinned commit + Android patch exactly like the workflow's own
    download step, then let the normal patches apply. This runs in
    the workflow step that already has network access. Set
    NACHO_SDK_SELFHEAL=0 to disable (local experiments). On any fetch
    failure we keep the existing tree and let the compat rewrites
    below do their best, rather than failing harder.
    """
    ok, why = _sdk_tree_is_pinned(sdk)
    if ok:
        print(f"SDK tree OK: {why}")
        return
    print(f"warning: SDK tree is not the pinned 0.10.0 ({why})")
    if os.environ.get("NACHO_SDK_SELFHEAL") == "0":
        print("warning: self-heal disabled via NACHO_SDK_SELFHEAL=0")
        return
    fresh = sdk.with_name(sdk.name + ".nacho-fresh")
    try:
        if fresh.exists():
            shutil.rmtree(fresh)
        fresh.mkdir(parents=True)
        def run(*args: str, cwd: pathlib.Path | None = None) -> None:
            subprocess.run(args, cwd=cwd, check=True)
        run("git", "init", "-q", str(fresh))
        run("git", "remote", "add", "origin", SDK_REPO, cwd=fresh)
        run("git", "fetch", "-q", "--depth", "1", "origin", SDK_COMMIT,
            cwd=fresh)
        run("git", "checkout", "-q", "FETCH_HEAD", cwd=fresh)
        run("git", "submodule", "update", "--init", "--recursive",
            "--depth", "1", "--quiet", cwd=fresh)
        patch_file = fresh / "rexglue-android.patch"
        run("curl", "-fsSL", "-o", str(patch_file), ANDROID_PATCH_URL)
        with patch_file.open("rb") as fh:
            subprocess.run(
                ["patch", "-p1", "--forward", "--fuzz=0"],
                cwd=fresh, stdin=fh, check=True)
        patch_file.unlink()
        (fresh / ".nacho-ready").touch()
        ok, why = _sdk_tree_is_pinned(fresh)
        if not ok:
            raise RuntimeError(f"fresh tree still not pinned: {why}")
        shutil.rmtree(sdk)
        fresh.rename(sdk)
        print(f"SDK tree self-healed to pinned commit {SDK_COMMIT}")
    except Exception as exc:  # keep building with what we have
        print(f"warning: SDK self-heal failed ({exc}); "
              "continuing with existing tree")
        if fresh.exists():
            shutil.rmtree(fresh, ignore_errors=True)


def replace_once(path: pathlib.Path, old: str, new: str, marker: str) -> None:
    text = path.read_text()
    if marker in text:
        print(f"already patched: {path}")
        return
    if old not in text:
        raise SystemExit(f"patch anchor not found in {path}: {old[:120]!r}")
    path.write_text(text.replace(old, new, 1))
    print(f"patched: {path}")


def patch_function_dispatcher(sdk: pathlib.Path) -> None:
    path = sdk / "src/system/function_dispatcher.cpp"
    text = path.read_text()
    if "lr=0x{:08X}" in text:
        print(f"already patched: {path}")
        return

    if "#include <mutex>" not in text:
        if "#include <atomic>\n" in text:
            text = text.replace(
                "#include <atomic>\n",
                "#include <atomic>\n#include <mutex>\n#include <unordered_set>\n",
                1,
            )
        elif "#include <rex/assert.h>\n" in text:
            text = text.replace(
                "#include <rex/assert.h>\n",
                "#include <atomic>\n#include <mutex>\n#include <unordered_set>\n\n"
                "#include <rex/assert.h>\n",
                1,
            )
        else:
            raise SystemExit(f"patch anchor not found in {path}: includes")

    old_pristine = """static void InvalidFunctionTrap(PPCContext& ctx, uint8_t* /*base*/) {
  REX_FATAL("Call to invalid or unregistered function at guest address 0x{:08X}",
            ctx.last_indirect_target);
}
"""
    # The workflow used to apply this smaller trap inline, and the SDK is
    # cached between runs, so upgrade that version in place too.
    old_inline = """static void InvalidFunctionTrap(PPCContext& ctx, uint8_t* /*base*/) {
  // NACHO_UNREGISTERED: registra o alvo e segue, para colher varios
  // enderecos em um build so. Depois de 64 alvos ainda aborta.
  static std::atomic<uint32_t> hits{0};
  const uint32_t hit = hits.fetch_add(1) + 1;
  const uint32_t address = ctx.last_indirect_target;
  if (hit <= 64) {
    REXCPU_ERROR("[NACHO_UNREGISTERED] 0x{:08X}", address);
    ctx.r3.u64 = 0;
    return;
  }
  REX_FATAL("Call to invalid or unregistered function at guest address 0x{:08X}",
            address);
}
"""
    new = """static void InvalidFunctionTrap(PPCContext& ctx, uint8_t* /*base*/) {
  // NACHO_UNREGISTERED: log each skipped target once, with the guest caller
  // and argument registers, then return zero so one build can harvest many
  // missing functions. The old 64-hit cap could abort a productive run; the
  // much larger cap below only stops a genuine indirect-call spin.
  static std::atomic<uint32_t> hits{0};
  static std::mutex seen_mutex;
  static std::unordered_set<uint32_t> seen;
  const uint32_t hit = hits.fetch_add(1) + 1;
  const uint32_t address = ctx.last_indirect_target;
  bool first_for_target = false;
  {
    std::lock_guard lock(seen_mutex);
    first_for_target = seen.insert(address).second;
  }
  if (first_for_target) {
    REXCPU_ERROR(
        "[NACHO_UNREGISTERED] target=0x{:08X} lr=0x{:08X} "
        "r3=0x{:08X} r4=0x{:08X} r5=0x{:08X} r6=0x{:08X} "
        "r7=0x{:08X} r8=0x{:08X} r9=0x{:08X} r10=0x{:08X}",
        address, static_cast<uint32_t>(ctx.lr), static_cast<uint32_t>(ctx.r3.u64),
        static_cast<uint32_t>(ctx.r4.u64), static_cast<uint32_t>(ctx.r5.u64),
        static_cast<uint32_t>(ctx.r6.u64), static_cast<uint32_t>(ctx.r7.u64),
        static_cast<uint32_t>(ctx.r8.u64), static_cast<uint32_t>(ctx.r9.u64),
        static_cast<uint32_t>(ctx.r10.u64));
  }
  if (hit <= 4096) {
    ctx.r3.u64 = 0;
    return;
  }
  REX_FATAL("Call to invalid or unregistered function at guest address 0x{:08X}",
            address);
}
"""
    if old_pristine in text:
        text = text.replace(old_pristine, new, 1)
    elif old_inline in text:
        text = text.replace(old_inline, new, 1)
    else:
        raise SystemExit(f"patch anchor not found in {path}: InvalidFunctionTrap")
    path.write_text(text)
    print(f"patched: {path}")


MMIO_HELPERS = r'''
// NACHO_FAULT_RECOVERY
//
// An unhandled guest fault used to return from the POSIX signal handler
// without advancing the host PC, so the same ARM64 load retried forever and
// flooded/rotated the log. For bring-up we recover the specific, common
// null-object case (guest address below 64 KiB) by completing the load with
// zero / skipping the store, and we fail fast on any other fault that
// repeats identically instead of freezing on a black frame.
#if REX_ARCH_ARM64
struct NachoNullFault {
  bool is_load = false;
  bool is_vector = false;
  bool is_pair = false;
  uint8_t rt = 31;
  uint8_t rt2 = 31;
  uint8_t rn = 31;
  bool writeback = false;
  int32_t writeback_offset = 0;
};

bool NachoDecodeNullFault(uint32_t instruction, NachoNullFault& out) {
  out.rt = static_cast<uint8_t>(instruction & 31);
  out.rn = static_cast<uint8_t>((instruction >> 5) & 31);

  // Load/store pair: bits 29..27 = 101, bit 25 = 0.
  if ((instruction & UINT32_C(0x3A000000)) == UINT32_C(0x28000000)) {
    out.is_pair = true;
    out.is_load = (instruction & (UINT32_C(1) << 22)) != 0;
    out.is_vector = (instruction & (UINT32_C(1) << 26)) != 0;
    out.rt2 = static_cast<uint8_t>((instruction >> 10) & 31);
    const uint32_t mode = (instruction >> 23) & 3;
    out.writeback = mode == 1 || mode == 3;  // post-index / pre-index
    const int32_t imm7 = static_cast<int32_t>(instruction << 10) >> 25;
    const uint32_t opc = instruction >> 30;
    uint32_t scale = 2;
    if (out.is_vector) {
      scale = opc == 0 ? 2 : (opc == 1 ? 3 : 4);
    } else {
      scale = opc == 2 ? 3 : 2;
    }
    out.writeback_offset = imm7 << scale;
    return true;
  }

  // Single-register load/store: bits 29..27 = 111, bit 25 = 0.
  if ((instruction & UINT32_C(0x3A000000)) != UINT32_C(0x38000000)) {
    return false;
  }
  switch (Arm64LoadStoreOp(instruction & kArm64LoadStoreMask)) {
    case Arm64LoadStoreOp::kSTRB_w:
    case Arm64LoadStoreOp::kSTRH_w:
    case Arm64LoadStoreOp::kSTR_w:
    case Arm64LoadStoreOp::kSTR_x:
      out.is_load = false;
      out.is_vector = false;
      break;
    case Arm64LoadStoreOp::kLDRB_w:
    case Arm64LoadStoreOp::kLDRH_w:
    case Arm64LoadStoreOp::kLDR_w:
    case Arm64LoadStoreOp::kLDR_x:
    case Arm64LoadStoreOp::kLDRSB_x:
    case Arm64LoadStoreOp::kLDRSH_x:
    case Arm64LoadStoreOp::kLDRSW_x:
    case Arm64LoadStoreOp::kLDRSB_w:
    case Arm64LoadStoreOp::kLDRSH_w:
      out.is_load = true;
      out.is_vector = false;
      break;
    case Arm64LoadStoreOp::kSTR_b:
    case Arm64LoadStoreOp::kSTR_h:
    case Arm64LoadStoreOp::kSTR_s:
    case Arm64LoadStoreOp::kSTR_d:
    case Arm64LoadStoreOp::kSTR_q:
      out.is_load = false;
      out.is_vector = true;
      break;
    case Arm64LoadStoreOp::kLDR_b:
    case Arm64LoadStoreOp::kLDR_h:
    case Arm64LoadStoreOp::kLDR_s:
    case Arm64LoadStoreOp::kLDR_d:
    case Arm64LoadStoreOp::kLDR_q:
      out.is_load = true;
      out.is_vector = true;
      break;
    case Arm64LoadStoreOp::kPRFM:
      out.is_load = true;
      out.is_vector = false;
      out.rt = 31;  // prefetch: no destination register
      break;
    default:
      return false;
  }

  const uint32_t offset_kind = instruction & kArm64LoadStoreOffsetFMask;
  if (offset_kind == static_cast<uint32_t>(Arm64LoadStoreOffsetFixed::kPostIndex) ||
      offset_kind == static_cast<uint32_t>(Arm64LoadStoreOffsetFixed::kPreIndex)) {
    out.writeback = true;
    out.writeback_offset = static_cast<int32_t>(instruction << 11) >> 23;
  }
  return true;
}

bool NachoRecoverNullFault(arch::Exception* ex, uint32_t guest_address, bool is_write) {
  const uint64_t pc = ex->pc();
  const uint32_t instruction = *reinterpret_cast<const uint32_t*>(pc);
  NachoNullFault decoded;
  if (!NachoDecodeNullFault(instruction, decoded) || decoded.is_load == is_write) {
    return false;
  }

  static std::atomic<uint32_t> recoveries{0};
  const uint32_t count = recoveries.fetch_add(1) + 1;
  arch::HostThreadContext& thread_context = *ex->thread_context();
  if (count <= 32 || count % 10000 == 0) {
    REXLOG_ERROR(
        "[NACHO_NULL_FAULT] count={} {} guest=0x{:08X} host_pc=0x{:016X} "
        "host_lr=0x{:016X} insn=0x{:08X} rt={} rt2={} rn={} pair={} vector={}",
        count, is_write ? "write" : "read", guest_address, pc, thread_context.x[30],
        instruction, decoded.rt, decoded.rt2, decoded.rn, decoded.is_pair, decoded.is_vector);
  }

  uintptr_t writeback_address = 0;
  if (decoded.writeback) {
    const uintptr_t base = decoded.rn == 31 ? static_cast<uintptr_t>(thread_context.sp)
                                            : static_cast<uintptr_t>(thread_context.x[decoded.rn]);
    writeback_address = base + decoded.writeback_offset;
  }

  if (decoded.is_load) {
    const uint8_t targets[2] = {decoded.rt, decoded.rt2};
    const size_t target_count = decoded.is_pair ? 2 : 1;
    for (size_t i = 0; i < target_count; ++i) {
      if (decoded.is_vector) {
        ex->ModifyVRegister(targets[i]) = vec128_t{};
      } else if (targets[i] < 31) {
        ex->ModifyXRegister(targets[i]) = 0;
      }
    }
  }

  if (decoded.writeback) {
    if (decoded.rn == 31) {
      thread_context.sp = writeback_address;
    } else {
      ex->ModifyXRegister(decoded.rn) = writeback_address;
    }
  }
  ex->set_resume_pc(pc + sizeof(uint32_t));
  return true;
}
#endif  // REX_ARCH_ARM64

bool NachoTrackUnhandledFault(arch::Exception* ex, uint32_t guest_address, bool is_write) {
  static std::atomic<uint64_t> last_key{0};
  static std::atomic<uint32_t> repeats{0};
  const uint64_t pc = ex->pc();
  const uint64_t key = pc ^ (static_cast<uint64_t>(guest_address) << 1) ^ (is_write ? 1 : 0);
  uint32_t count = 1;
  if (last_key.exchange(key) == key) {
    count = repeats.fetch_add(1) + 1;
  } else {
    repeats.store(1);
  }

  uint64_t host_lr = 0;
#if REX_ARCH_ARM64
  host_lr = ex->thread_context()->x[30];
#endif
  if (count == 1 || count % 1000 == 0) {
    REXLOG_ERROR(
        "[NACHO_UNHANDLED_FAULT] count={} {} guest=0x{:08X} host_pc=0x{:016X} host_lr=0x{:016X}",
        count, is_write ? "write" : "read", guest_address, pc, host_lr);
  }
  if (count >= 100) {
    REXLOG_ERROR("[NACHO_FATAL_FAULT] same unhandled fault repeated {} times; aborting", count);
    std::abort();
  }
  return false;
}

'''


def patch_mmio_handler(sdk: pathlib.Path) -> None:
    path = sdk / "src/system/mmio_handler.cpp"
    replace_once(
        path,
        "#include <algorithm>\n#include <cstring>\n#include <utility>\n",
        "#include <algorithm>\n#include <atomic>\n#include <cstdint>\n#include <cstdlib>\n"
        "#include <cstring>\n#include <utility>\n",
        "NACHO_FAULT_RECOVERY",
    )
    replace_once(
        path,
        "namespace rex::runtime {\n",
        "namespace rex::runtime {\n" + MMIO_HELPERS,
        "NACHO_FAULT_RECOVERY",
    )
    old = """    if (access_violation_callback_) {
      return access_violation_callback_(std::move(lock), access_violation_callback_context_,
                                        fault_host_address, is_write);
    }
    return false;
"""
    new = """    if (access_violation_callback_ &&
        access_violation_callback_(std::move(lock), access_violation_callback_context_,
                                   fault_host_address, is_write)) {
      return true;
    }
#if REX_ARCH_ARM64
    if (ex->fault_address() < uint64_t(physical_membase_) &&
        fault_guest_virtual_address < 0x10000 &&
        NachoRecoverNullFault(ex, fault_guest_virtual_address, is_write)) {
      return true;
    }
#endif
    return NachoTrackUnhandledFault(ex, fault_guest_virtual_address, is_write);
"""
    replace_once(path, old, new, "NachoTrackUnhandledFault(ex")


def patch_xmemory(sdk: pathlib.Path) -> None:
    path = sdk / "src/system/xmemory.cpp"
    replace_once(
        path,
        "#include <algorithm>\n#include <cstring>\n#include <utility>\n",
        "#include <algorithm>\n#include <atomic>\n#include <cstring>\n#include <utility>\n",
        "NACHO_FAULT_LOG_LIMIT",
    )
    old = """  BaseHeap* heap = LookupHeap(virtual_address);
  if (!heap || heap->heap_type() != memory::HeapType::kGuestPhysical) {
    REXSYS_ERROR(
        "Unhandled guest access violation: {} of guest 0x{:08X} (host 0x{:016X}) on thread 0x{:X}",
        is_write ? "write" : "read", virtual_address, reinterpret_cast<uintptr_t>(host_address),
        rex::thread::current_thread_id());
    return false;
  }
"""
    new = """  BaseHeap* heap = LookupHeap(virtual_address);
  if (!heap || heap->heap_type() != memory::HeapType::kGuestPhysical) {
    // NACHO_FAULT_LOG_LIMIT: MMIOHandler logs/recovers low-address faults
    // with host PC/LR. Logging every retry here previously produced tens of
    // thousands of identical lines and rotated away the start of the log.
    if (virtual_address >= 0x10000) {
      static std::atomic<uint32_t> unhandled_logs{0};
      const uint32_t count = unhandled_logs.fetch_add(1) + 1;
      if (count <= 20 || count % 10000 == 0) {
        REXSYS_ERROR(
            "Unhandled guest access violation: {} of guest 0x{:08X} (host 0x{:016X}) "
            "on thread 0x{:X} (count={})",
            is_write ? "write" : "read", virtual_address,
            reinterpret_cast<uintptr_t>(host_address), rex::thread::current_thread_id(), count);
      }
    }
    return false;
  }
"""
    replace_once(path, old, new, "NACHO_FAULT_LOG_LIMIT")


def patch_xma(sdk: pathlib.Path) -> None:
    path = sdk / "src/audio/xma_decoder.cpp"
    replace_once(
        path,
        "#include <rex/audio/xma/context.h>\n",
        "#include <atomic>\n#include <cstdint>\n\n#include <rex/audio/xma/context.h>\n",
        "NACHO_XMA_LOG_LIMIT",
    )
    old = """      default: {
        const auto register_info = register_file_.GetRegisterInfo(r);
        if (register_info) {
          REXAPU_DEBUG("XMA: Write to unhandled register ({:04X}, {}): {:08X}", r,
                       register_info->name, value);
        } else {
          REXAPU_DEBUG("XMA: Write to unknown register ({:04X}): {:08X}", r, value);
        }
        break;
      }
"""
    new = """      default: {
        // NACHO_XMA_LOG_LIMIT: register 0601 is written around every audio
        // lock operation; log it once in a while, not thousands of times.
        static std::atomic<uint32_t> last_register{UINT32_MAX};
        static std::atomic<uint32_t> repeats{0};
        uint32_t count = 1;
        if (last_register.exchange(r) == r) {
          count = repeats.fetch_add(1) + 1;
        } else {
          repeats.store(1);
        }
        if (count == 1 || count % 10000 == 0) {
          const auto register_info = register_file_.GetRegisterInfo(r);
          if (register_info) {
            REXAPU_DEBUG("XMA: Write to unhandled register ({:04X}, {}): {:08X} (count={})", r,
                         register_info->name, value, count);
          } else {
            REXAPU_DEBUG("XMA: Write to unknown register ({:04X}): {:08X} (count={})", r, value,
                         count);
          }
        }
        break;
      }
"""
    replace_once(path, old, new, "NACHO_XMA_LOG_LIMIT")


def fix_generated_gotos(root: pathlib.Path) -> None:
    """Turn cross-function gotos in generated code into real tail calls.

    Registering every pointer-called address splits some original
    functions at loop heads. The codegen then emits `goto loc_<addr>`
    in the parent even though that label now lives in the split-off
    function, which does not compile. The target is a registered
    function, so a tail call preserves the semantics -- but only a
    *guaranteed* one: plain `sub_X(ctx, base); return;` is an ordinary
    C++ call, and when the split point is a loop head every iteration
    pushes another host frame until the guest thread's host stack
    overflows (runs #36/#37 died silently ~2.2 s in, no crash file:
    the fault handler itself had no stack left). [[clang::musttail]]
    makes the compiler guarantee the sibling call or refuse to build.
    All generated functions share the exact signature
    void(PPCContext&, uint8_t*), which musttail requires.

    The previous version of this fix also had a semantic bug: a
    conditional goto became `if (cond) sub_X(ctx, base); return;`,
    which returns unconditionally and truncates the function when the
    branch is not taken. Conditional sites are braced now.

    Unresolved jump/branch sites get the same treatment via
    REX_TAIL_CALL_INDIRECT_FUNC (injected into dcc_pch.h below).
    Unresolved *call* sites are different: the guest expects to come
    back through LR, so those become a plain indirect call with no
    return, letting execution continue after the call site.
    """
    import re

    gen = root / "generated/default"
    if not gen.is_dir():
        print(f"no generated code at {gen}, skipping goto fix")
        return

    # Inject the tail-call indirect dispatch macro into the PCH.
    pch = gen / "dcc_pch.h"
    if pch.is_file():
        pch_text = pch.read_text()
        if "REX_TAIL_CALL_INDIRECT_FUNC" not in pch_text:
            pch_text += """
// NACHO_TAIL_CALL: like REX_CALL_INDIRECT_FUNC, but as a guaranteed
// tail call for branch/jump sites whose target was split into its own
// registered function. Plain call+return would grow the host stack on
// every loop iteration through such a site.
#define REX_TAIL_CALL_INDIRECT_FUNC(x)                                     \
  do {                                                                     \
    uint32_t rex_tail_target_ = (uint32_t)(x);                             \
    PPCFunc* rex_tail_func_ = nullptr;                                     \
    if ((uint32_t)(rex_tail_target_ - REX_CODE_BASE) <                     \
        REX_CODE_SIZE + REX_THUNK_RESERVE_SIZE) [[likely]] {               \
      rex_tail_func_ = REX_LOOKUP_FUNC(base, rex_tail_target_);            \
    }                                                                      \
    if (!rex_tail_func_) [[unlikely]] {                                    \
      ctx.last_indirect_target = rex_tail_target_;                         \
      rex_tail_func_ =                                                     \
          rex::runtime::ResolveIndirectFunction(rex_tail_target_);         \
    }                                                                      \
    [[clang::musttail]] return rex_tail_func_(ctx, base);                  \
  } while (0)
"""
            pch.write_text(pch_text)
            print("injected REX_TAIL_CALL_INDIRECT_FUNC into dcc_pch.h")

    # Sorted guest function starts, for fallthrough repair below.
    import bisect
    import json

    func_starts = []
    partition = gen / "codegen.partition.json"
    if partition.is_file():
        try:
            assignments = json.loads(partition.read_text())["assignments"]
            func_starts = sorted(int(k, 16) for k in assignments)
        except Exception as exc:  # noqa: BLE001 - diagnostic only
            print(f"could not parse {partition}: {exc}")

    fixed = 0
    for path in sorted(gen.glob("dcc_recomp.*.cpp")):
        text = path.read_text()
        starts = [m.start() for m in re.finditer(r"DEFINE_REX_FUNC\(\w+\) \{", text)]
        if not starts:
            continue
        starts.append(len(text))
        out = [text[: starts[0]]]
        changed = False
        decls = []
        for i in range(len(starts) - 1):
            body = text[starts[i] : starts[i + 1]]
            labels = set(re.findall(r"^\s*(loc_[0-9A-Fa-f]+):", body, re.M))

            def repl(m: "re.Match[str]") -> str:
                nonlocal changed, fixed
                label = m.group(1)
                if label in labels:
                    return m.group(0)
                changed = True
                fixed += 1
                decls.append(f"DECLARE_REX_FUNC(sub_{label[4:]});")
                return f"[[clang::musttail]] return sub_{label[4:]}(ctx, base);"

            body = re.sub(r"goto (loc_[0-9A-Fa-f]+);", repl, body)

            # Unresolved jump/branch sites: tail dispatch. Unresolved
            # call sites: plain dispatch, execution continues after.
            def jump_repl(m: "re.Match[str]") -> str:
                nonlocal changed, fixed
                changed = True
                fixed += 1
                return f"REX_TAIL_CALL_INDIRECT_FUNC({m.group(1)});"

            def call_repl(m: "re.Match[str]") -> str:
                nonlocal changed, fixed
                changed = True
                fixed += 1
                return f"REX_CALL_INDIRECT_FUNC({m.group(1)});"

            body = re.sub(
                r'REX_FATAL\("Jump target (0x[0-9A-F]+) unresolved at bctr 0x[0-9A-F]+"\)\s*;',
                jump_repl, body)
            body = re.sub(
                r'REX_FATAL\("Unresolved branch from 0x[0-9A-F]+ to (0x[0-9A-F]+)"\)\s*;',
                jump_repl, body)
            body = re.sub(
                r'REX_FATAL\("Unresolved call from 0x[0-9A-F]+ to (0x[0-9A-F]+)"\)\s*;',
                call_repl, body)

            # Upgrade sites written by the previous version of this fix
            # (already-patched generated trees): plain call+return and
            # the unbraced conditional form.
            def upgrade_sub(m: "re.Match[str]") -> str:
                nonlocal changed, fixed
                changed = True
                fixed += 1
                return f"[[clang::musttail]] return {m.group(1)}(ctx, base);"

            body = re.sub(r"(?<!musttail\]\] return )(sub_[0-9A-Fa-f]+)\(ctx, base\); return;",
                          upgrade_sub, body)
            # Every generated tail branch is `callee(ctx, base); return;`
            # (usually split across lines): switch cases, shared
            # epilogues (__restgprlr_*), retry loops. As plain calls
            # they nest host frames; a retry loop through such sites
            # (sub_826E1184 -> sub_826E11B0 -> switch -> sub_826E1184)
            # grows the host stack without bound. musttail makes each
            # one a sibling call. Semantics are unchanged: the guest
            # branch does not return to this site either.
            body = re.sub(
                r"(?<!musttail\]\] return )(\w+)\(ctx, base\);\n(\t*)return;",
                lambda m: (upgrade_sub(m) if not m.group(1).startswith("REX_")
                           else m.group(0)),
                body)
            def upgrade_indirect(m: "re.Match[str]") -> str:
                nonlocal changed, fixed
                changed = True
                fixed += 1
                return f"REX_TAIL_CALL_INDIRECT_FUNC({m.group(1)});"

            body = re.sub(
                r"REX_CALL_INDIRECT_FUNC\((0x[0-9A-F]+)\); return;",
                upgrade_indirect, body)

            # Switch defaults: codegen emits __builtin_trap() for jump
            # table entries it did not turn into cases (e.g. targets
            # that are separate registered functions). On arm64 that
            # trap is a brk -> SIGTRAP, which nobody handles: the
            # process dies instantly with no crash dump (runs #36/#37,
            # ~2.2 s in, right after CompareBackEnds; reproduced
            # locally under gdb at sub_826E11B0, switch value 11-13
            # whose table targets are sub_826E1184/sub_826E11A4). The
            # guest instruction is bctr and ctx.ctr already holds the
            # exact table target, so dispatch it as a tail call.
            def switch_trap_repl(m: "re.Match[str]") -> str:
                nonlocal changed, fixed
                changed = True
                fixed += 1
                return "REX_TAIL_CALL_INDIRECT_FUNC(ctx.ctr.u32);"

            body = re.sub(
                r"__builtin_trap\(\); // Switch case out of range",
                switch_trap_repl, body)

            # Fallthrough into a shared epilogue: sub_826E1184 ends
            # with two stores and falls through into sub_826E11A4
            # (li r3,-1; addi r1,r1,160; b __restgprlr_27) in the
            # guest. Codegen split them and dropped the fallthrough,
            # so returning from sub_826E1184 left r1 and r27-r31
            # unrestored and corrupted the caller (locally: heap free
            # of a code pointer, write fault at guest 0x825EDA35,
            # right after the switch-default fix let execution reach
            # it). Restore the fallthrough as a tail call.
            if body.startswith("DEFINE_REX_FUNC(sub_826E1184) {") and \
                    "NACHO_FALLTHROUGH_826E11A4" not in body:
                anchor = "\tctx.r11.s64 = 1;\n"
                tail = ("\t// NACHO_FALLTHROUGH_826E11A4: guest falls "
                        "through into the shared epilogue.\n"
                        "\t[[clang::musttail]] return "
                        "sub_826E11A4(ctx, base);\n")
                # Insert before the closing brace of the function,
                # after the two stores that follow the anchor.
                idx = body.rfind("\n}\n")
                if anchor in body and idx > 0:
                    body = body[:idx] + "\n" + tail + body[idx:]
                    decls.append("DECLARE_REX_FUNC(sub_826E11A4);")
                    changed = True
                    fixed += 1

            # Generic fallthrough repair: ~1.5k generated functions
            # simply fall off the end because codegen split the
            # original function at the next registered address and
            # dropped the guest fallthrough (shared epilogues are the
            # common case: sub_8266DE90 ends with mr r3,r29 and the
            # epilogue addi r1,r1,656 / b __restgprlr_14 lives in the
            # next split piece; returning instead leaked 656 bytes of
            # guest stack per call and the caller then destructed a
            # stack object 960 bytes below the real one). If the body
            # does not end in a return/tail call, execution reaching
            # the end must continue at the next guest function start,
            # exactly as the guest would fall through.
            name_m = re.match(r"DEFINE_REX_FUNC\(sub_([0-9A-Fa-f]+)\) \{", body)
            if name_m and func_starts and "NACHO_FALLTHROUGH" not in body:
                addr = int(name_m.group(1), 16)
                nxt = bisect.bisect_right(func_starts, addr)
                close = body.find("\n}\n")
                if nxt < len(func_starts) and close > 0:
                    inner = body[:close].rstrip()
                    last = inner.splitlines()[-1].strip() if inner else ""
                    if not (last.startswith("return")
                            or "musttail" in last
                            or last.startswith("REX_TAIL_CALL_INDIRECT_FUNC")):
                        tail = ("\t// NACHO_FALLTHROUGH: guest falls "
                                "through to the next split piece.\n"
                                f"\tREX_TAIL_CALL_INDIRECT_FUNC("
                                f"0x{func_starts[nxt]:08X});\n")
                        body = body[:close] + "\n" + tail + body[close:]
                        changed = True
                        fixed += 1

            # Conditional forms need braces so the return/tail call is
            # part of the branch, not an unconditional exit.
            body = re.sub(
                r"(if \([^)]*\) )\[\[clang::musttail\]\] return (sub_[0-9A-Fa-f]+\(ctx, base\);)",
                r"\1{ [[clang::musttail]] return \2 }", body)
            body = re.sub(
                r"(if \([^)]*\) )REX_TAIL_CALL_INDIRECT_FUNC\((0x[0-9A-F]+)\);",
                r"\1{ REX_TAIL_CALL_INDIRECT_FUNC(\2); }", body)
            body = re.sub(
                r"(if \([^)]*\) \{ )REX_TAIL_CALL_INDIRECT_FUNC\((0x[0-9A-F]+)\); return; \}",
                r"\1REX_TAIL_CALL_INDIRECT_FUNC(\2); }", body)
            out.append(body)
        if changed:
            header = "\n".join(sorted(set(decls))) + "\n"
            path.write_text(out[0] + header + "".join(out[1:]))
            print(f"fixed cross-function gotos in {path.name}")
    print(f"cross-function goto fix: {fixed} replaced")


def patch_host_stack(sdk: pathlib.Path) -> None:
    """Bigger host stack for guest threads + sigaltstack per thread.

    The recompiled guest mirrors its call depth on the host stack, and
    split loop heads turn iterations into nested host calls wherever a
    tail call is not guaranteed. 16 MiB proved too small (silent death
    ~2.2 s into loading, runs #36/#37); 64 MiB of virtual stack per
    guest thread is cheap. The sigaltstack ensures the fault handler
    can still run (and write the crash dump) if a stack ever does run
    out, instead of faulting inside the handler and dying silently.
    """
    xthread = sdk / "src/system/xthread.cpp"
    text = xthread.read_text()
    if "NACHO_HOST_STACK" not in text:
        if text.count("params.stack_size = 16_MiB;") != 2:
            raise SystemExit(f"patch anchor not found in {xthread}: stack_size")
        text = text.replace(
            "params.stack_size = 16_MiB;",
            "params.stack_size = 64_MiB;  // NACHO_HOST_STACK (was 16_MiB)")
        xthread.write_text(text)
        print(f"patched: {xthread}")

    threading = sdk / "src/core/threading_posix.cpp"
    text = threading.read_text()
    if "NACHO_SIGALTSTACK" not in text:
        anchor = "void* PosixCondition<Thread>::ThreadStartRoutine(void* parameter) {\n"
        if anchor not in text:
            raise SystemExit(f"patch anchor not found in {threading}: ThreadStartRoutine")
        if "#include <cstdlib>" not in text:
            text = text.replace("#include <signal.h>\n",
                                "#include <signal.h>\n#include <cstdlib>\n", 1)
        text = text.replace(anchor, anchor + """  // NACHO_SIGALTSTACK: give the fault handler its own stack so a
  // host stack overflow still produces a crash dump instead of a
  // silent double fault. Intentionally leaked per thread.
  {
    stack_t alt{};
    alt.ss_size = 64 * 1024;
    alt.ss_sp = std::malloc(alt.ss_size);
    if (alt.ss_sp) {
      sigaltstack(&alt, nullptr);
    }
  }
""", 1)
        threading.write_text(text)
        print(f"patched: {threading}")

    handler = sdk / "src/core/exception_handler_posix.cpp"
    text = handler.read_text()
    if "SA_ONSTACK" not in text:
        old = "signal_handler.sa_flags = SA_SIGINFO;"
        if old not in text:
            raise SystemExit(f"patch anchor not found in {handler}: sa_flags")
        text = text.replace(old, "signal_handler.sa_flags = SA_SIGINFO | SA_ONSTACK;  // NACHO_SIGALTSTACK", 1)
        handler.write_text(text)
        print(f"patched: {handler}")


def patch_exception_handler(sdk: pathlib.Path) -> None:
    path = sdk / "src/core/exception_handler_posix.cpp"
    text = path.read_text()
    if "NACHO_CRASH_DUMP" in text:
        print(f"already patched: {path}")
        return
    anchor = "#include <signal.h>\n"
    if anchor not in text:
        raise SystemExit(f"patch anchor not found in {path}: includes")
    text = text.replace(anchor, anchor + "#include <fcntl.h>\n#include <unistd.h>\n#include <cstdio>\n#include <cstdlib>\n#include <unwind.h>\n", 1)
    old = """      return;
    }
  }
}

void ExceptionHandler::Install"""
    new = """      return;
    }
  }
  // NACHO_CRASH_DUMP: no handler claimed this fault. Record it where a
  // phone-only test can read it, then abort instead of re-executing the
  // faulting instruction forever.
  {
    int fd = ::open("/sdcard/Doritos/nacho-crash.txt",
                    O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd >= 0) {
      char buf[256];
      int n = std::snprintf(
          buf, sizeof(buf),
          "\\n=== unhandled fault signal %d addr %p pc 0x%llx ===\\n",
          signal_number, signal_info ? signal_info->si_addr : nullptr,
          (unsigned long long)ex.pc());
      if (n > 0) {
        ssize_t unused = ::write(fd, buf, (size_t)n);
        (void)unused;
      }
      struct NachoTrace { int fd; int depth; };
      NachoTrace trace{fd, 0};
      _Unwind_Backtrace(
          [](_Unwind_Context* ctx, void* arg) -> _Unwind_Reason_Code {
            auto* t = static_cast<NachoTrace*>(arg);
            char line[64];
            int m = std::snprintf(line, sizeof(line), "  #%02d 0x%llx\\n",
                                  t->depth++,
                                  (unsigned long long)_Unwind_GetIP(ctx));
            if (m > 0) {
              ssize_t unused = ::write(t->fd, line, (size_t)m);
              (void)unused;
            }
            return t->depth > 40 ? _URC_END_OF_STACK : _URC_NO_REASON;
          },
          &trace);
      ::fsync(fd);
      ::close(fd);
    }
  }
  std::abort();
}

void ExceptionHandler::Install"""
    if old not in text:
        raise SystemExit(f"patch anchor not found in {path}: unhandled path")
    text = text.replace(old, new, 1)
    path.write_text(text)
    print(f"patched: {path}")


def patch_present_pacing(sdk: pathlib.Path) -> None:
    """Frame pacing (FPS cap), present counter and frame generation.

    Run #42 diagnosis: with MAILBOX and no cap the menu presented at
    145-270 fps, cooking the phone before gameplay even started, and
    gameplay then throttled to 12-25 fps. This patch adds, in
    Presenter::PaintAndPresent (the single funnel for guest presents):

      - `nacho_fps_cap` (atomic int, default 60, 0 = unlimited): the
        present thread sleeps until the next frame deadline before
        presenting, back-pressuring the guest instead of spinning.
        main.cpp sets it from nacho-options.txt via dlsym.
      - `nacho_present_count`: every presented frame (overlay + log).
      - `nacho_frame_gen` (1 = off, 2 = 2x): after a real frame, one
        duplicate present of the same guest output is inserted half an
        interval later (duplication pacing). This is NOT interpolation:
        there are no motion vectors and no previous-frame blend in this
        present path, so the generated frame is identical to the real
        one. It only evens out present cadence on high-refresh panels;
        `nacho_generated_count` keeps the log honest about real fps.
      - NACHO_FRAME_STATS: real-frame interval histogram
        (`nacho_frame_hist`, buckets <=17/20/25/33/50/100/>100 ms),
        sum and max, so the 10 s perf summary can report p50/p95/p99
        and hitch counts instead of only an average that hides drops
        (run #45: near 60 fps with falls to 40/35/30).
      - Hybrid pacing: sleep_until alone overshoots on Android, so the
        last ~1 ms is a yield-spin to the absolute deadline.

    Optional performance feature, so a moved anchor only warns instead
    of failing the build (the game then runs uncapped, as before).
    """
    presenter = sdk / "src/ui/presenter.cpp"
    if not presenter.is_file():
        print(f"warning: {presenter} not found, present pacing skipped")
        return
    text = presenter.read_text()
    if "NACHO_PACING" in text:
        print(f"already patched: {presenter}")
        return
    anchor = "  PaintResult result = PaintAndPresentImpl(execute_ui_drawers);\n"
    if anchor not in text or "#include <atomic>" not in text:
        print(f"warning: present anchor moved in {presenter}, pacing skipped")
        return

    globals_cpp = r"""
// NACHO_PACING: FPS cap + frame generation + present counters, set by
// main.cpp from nacho-options.txt via dlsym. See tools/patch_rexglue.py.
extern "C" std::atomic<unsigned long long> nacho_present_count{0};
extern "C" std::atomic<unsigned long long> nacho_generated_count{0};
extern "C" std::atomic<int> nacho_fps_cap{60};
extern "C" std::atomic<int> nacho_frame_gen{1};
// NACHO_FRAME_STATS: real-frame interval distribution for the perf log.
extern "C" std::atomic<unsigned long long> nacho_frame_hist[7]{};
extern "C" std::atomic<unsigned long long> nacho_frame_sum_ns{0};
extern "C" std::atomic<unsigned long long> nacho_frame_max_ns{0};
namespace {
std::mutex nacho_pacing_mutex;
std::chrono::steady_clock::time_point nacho_next_deadline{};
// Sleep until the next guest-frame deadline for the configured cap.
// Returns the frame interval (zero when uncapped). Deadlines that fall
// far behind (loading hitch, pause) reset instead of bursting to catch
// up, which would just re-cook the phone. Hybrid wait: sleep_until
// overshoots by ~1 ms or more on Android, which turns a 60 fps cap
// into an uneven 60/50/40 cadence, so only sleep to 1 ms before the
// absolute deadline and yield-spin the rest (bounded, ~1 ms).
std::chrono::steady_clock::duration NachoPaceGuestFrame() {
  const int cap = nacho_fps_cap.load(std::memory_order_relaxed);
  if (cap <= 0) {
    return std::chrono::steady_clock::duration::zero();
  }
  const auto interval =
      std::chrono::duration_cast<std::chrono::steady_clock::duration>(
          std::chrono::duration<double>(1.0 / cap));
  std::lock_guard<std::mutex> lock(nacho_pacing_mutex);
  const auto now = std::chrono::steady_clock::now();
  if (nacho_next_deadline < now - interval) {
    nacho_next_deadline = now;
  }
  if (nacho_next_deadline > now) {
    const auto spin_from =
        nacho_next_deadline - std::chrono::milliseconds(1);
    if (spin_from > now) {
      std::this_thread::sleep_until(spin_from);
    }
    while (std::chrono::steady_clock::now() < nacho_next_deadline) {
      std::this_thread::yield();
    }
  }
  nacho_next_deadline += interval;
  return interval;
}
// Record one real (non-generated) frame interval. Intervals over 2 s
// are pauses/loading screens, not hitches, and are skipped.
void NachoRecordFrame() {
  static std::atomic<long long> last_ns{0};
  const long long now_ns =
      std::chrono::duration_cast<std::chrono::nanoseconds>(
          std::chrono::steady_clock::now().time_since_epoch())
          .count();
  const long long prev_ns = last_ns.exchange(now_ns);
  if (prev_ns <= 0) {
    return;
  }
  const unsigned long long delta_ns =
      static_cast<unsigned long long>(now_ns - prev_ns);
  if (delta_ns > 2000000000ULL) {
    return;
  }
  const unsigned long long delta_ms = delta_ns / 1000000ULL;
  const int bucket = delta_ms <= 17 ? 0
                     : delta_ms <= 20 ? 1
                     : delta_ms <= 25 ? 2
                     : delta_ms <= 33 ? 3
                     : delta_ms <= 50 ? 4
                     : delta_ms <= 100 ? 5
                                       : 6;
  nacho_frame_hist[bucket].fetch_add(1, std::memory_order_relaxed);
  nacho_frame_sum_ns.fetch_add(delta_ns, std::memory_order_relaxed);
  unsigned long long max_ns =
      nacho_frame_max_ns.load(std::memory_order_relaxed);
  while (delta_ns > max_ns &&
         !nacho_frame_max_ns.compare_exchange_weak(
             max_ns, delta_ns, std::memory_order_relaxed)) {
  }
}
}  // namespace
"""
    if "nacho_present_count" in text:
        # Upgrade the run #40 counter-only patch in place.
        old_decl = ("// NACHO_FPS: frames presented, read by the Android FPS overlay.\n"
                    'extern "C" std::atomic<unsigned long long> nacho_present_count{0};\n')
        if old_decl not in text:
            print(f"warning: old counter decl moved in {presenter}, pacing skipped")
            return
        text = text.replace(old_decl, globals_cpp.lstrip("\n"), 1)
        old_count = (anchor
                     + "  if (result == PaintResult::kPresented ||\n"
                     + "      result == PaintResult::kPresentedSuboptimal) {\n"
                     + "    nacho_present_count.fetch_add(1, std::memory_order_relaxed);\n"
                     + "  }\n")
        if old_count not in text:
            print(f"warning: old counter block moved in {presenter}, pacing skipped")
            return
        text = text.replace(old_count, anchor, 1)
    else:
        text = text.replace("#include <atomic>\n",
                            "#include <atomic>\n" + globals_cpp, 1)
    for include in ("<chrono>", "<mutex>", "<thread>"):
        if f"#include {include}" not in text:
            text = text.replace("#include <atomic>\n",
                                f"#include <atomic>\n#include {include}\n", 1)

    paced = (
        "  const auto nacho_interval = NachoPaceGuestFrame();  // NACHO_PACING\n"
        + anchor
        + "  if (result == PaintResult::kPresented ||\n"
        + "      result == PaintResult::kPresentedSuboptimal) {\n"
        + "    nacho_present_count.fetch_add(1, std::memory_order_relaxed);\n"
        + "    NachoRecordFrame();  // NACHO_FRAME_STATS\n"
        + "    // NACHO_PACING frame generation 2x: duplicate present of the\n"
        + "    // same guest output half an interval later. Duplication\n"
        + "    // pacing only - no motion vectors, no blend (see patch).\n"
        + "    static std::atomic<long long> nacho_last_present_ns{0};\n"
        + "    const long long nacho_now_ns =\n"
        + "        std::chrono::duration_cast<std::chrono::nanoseconds>(\n"
        + "            std::chrono::steady_clock::now().time_since_epoch())\n"
        + "            .count();\n"
        + "    const long long nacho_since_last_ns = nacho_now_ns -\n"
        + "        nacho_last_present_ns.exchange(nacho_now_ns);\n"
        + "    if (nacho_frame_gen.load(std::memory_order_relaxed) >= 2 && nacho_since_last_ns > 0 &&\n"
        + "        nacho_since_last_ns < std::chrono::duration_cast<\n"
        + "            std::chrono::nanoseconds>(nacho_interval * 3 / 2)\n"
        + "                .count() &&\n"
        + "        nacho_interval.count() > 0) {\n"
        + "      std::this_thread::sleep_for(nacho_interval / 2);\n"
        + "      const PaintResult nacho_dup =\n"
        + "          PaintAndPresentImpl(execute_ui_drawers);\n"
        + "      if (nacho_dup == PaintResult::kPresented ||\n"
        + "          nacho_dup == PaintResult::kPresentedSuboptimal) {\n"
        + "        nacho_present_count.fetch_add(1, std::memory_order_relaxed);\n"
        + "        nacho_generated_count.fetch_add(1, std::memory_order_relaxed);\n"
        + "      }\n"
        + "    }\n"
        + "  }\n")
    text = text.replace(anchor, paced, 1)
    presenter.write_text(text)
    print(f"patched: {presenter}")


def patch_avatar_exports(sdk: pathlib.Path) -> None:
    """Remove os stubs de avatar/LDI do SDK: as implementações de verdade
    vivem no app (android/.../cpp/avatar/, adaptadas do Nacho-recomp).
    Sem isto, o link teria símbolos __imp__ duplicados."""
    marker = "NACHO_AVATAR"
    # xam_avatar.cpp: Initialize/Shutdown + 7 stubs implementados no app.
    path = sdk / "src/kernel/xam/xam_avatar.cpp"
    text = path.read_text()
    if marker not in text:
        start = text.index("u32 XamAvatarInitialize_entry(")
        end = text.index("REX_EXPORT_STUB(__imp__XamAvatarBeginEnumAssets);")
        text = (
            text[:start]
            + "}  // namespace xam\n}  // namespace kernel\n}  // namespace rex\n\n"
            + "// NACHO_AVATAR: XamAvatarInitialize/Shutdown e os exports abaixo\n"
            + "// (GetManifestLocalUser, GetAssetsResultSize, GetAssets,\n"
            + "// LoadAnimation, GetMetadataRandom,\n"
            + "// GetMetadataSignedOutProfile[Count]) são implementados no app,\n"
            + "// em android/app/src/main/cpp/avatar/xam_avatar_exports.cpp.\n"
            + "// Os stubs restantes ficam: o jogo base não os chama, e se\n"
            + "// chamar, o log mostra qual falta.\n\n"
            + text[end:]
        )
        for stub in (
            "REX_EXPORT_STUB(__imp__XamAvatarGetAssets);\n",
            "REX_EXPORT_STUB(__imp__XamAvatarGetAssetsResultSize);\n",
            "REX_EXPORT_STUB(__imp__XamAvatarGetManifestLocalUser);\n",
            "REX_EXPORT_STUB(__imp__XamAvatarGetMetadataRandom);\n",
            "REX_EXPORT_STUB(__imp__XamAvatarGetMetadataSignedOutProfile);\n",
            "REX_EXPORT_STUB(__imp__XamAvatarGetMetadataSignedOutProfileCount);\n",
            "REX_EXPORT_STUB(__imp__XamAvatarLoadAnimation);\n",
        ):
            if stub not in text:
                raise SystemExit(f"patch anchor not found in {path}: {stub.strip()}")
            text = text.replace(stub, "", 1)
        path.write_text(text)
        print(f"patched: {path}")
    else:
        print(f"already patched: {path}")

    # xboxkrnl_modules.cpp: os 4 stubs LDI* (descompressão LZX do XAVATAR).
    path = sdk / "src/kernel/xboxkrnl/xboxkrnl_modules.cpp"
    text = path.read_text()
    if marker not in text:
        anchor = "REX_EXPORT_STUB(__imp__LDICreateDecompression);\n"
        if anchor not in text:
            raise SystemExit(f"patch anchor not found in {path}: LDI stubs")
        text = text.replace(
            anchor,
            "// NACHO_AVATAR: LDI* implementados no app (avatar/xam_avatar_exports.cpp).\n",
            1,
        )
        for stub in (
            "REX_EXPORT_STUB(__imp__LDIDecompress);\n",
            "REX_EXPORT_STUB(__imp__LDIDestroyDecompression);\n",
            "REX_EXPORT_STUB(__imp__LDIResetDecompression);\n",
        ):
            if stub not in text:
                raise SystemExit(f"patch anchor not found in {path}: {stub.strip()}")
            text = text.replace(stub, "", 1)
        path.write_text(text)
        print(f"patched: {path}")
    else:
        print(f"already patched: {path}")

def patch_vulkan_pipeline_cache(sdk: pathlib.Path) -> None:
    """Persist the Vulkan driver pipeline cache across launches.

    The SDK stores shader/pipeline *descriptions* (store_shaders) and
    re-creates every pipeline at startup, but passes VK_NULL_HANDLE as
    the VkPipelineCache, so the driver recompiles each pipeline from
    SPIR-V on every launch (the slow-motion intro / first-appearance
    stutter). This patch:
      - loads the four vk*PipelineCache entry points (core Vulkan 1.0,
        missing from the SDK function table);
      - gives each pipeline-creation thread its own VkPipelineCache
        seeded from <cache_root>/vk_pipeline_cache.bin (a single shared
        cache would need external synchronization around
        vkCreateGraphicsPipelines, serializing the async creation
        threads);
      - merges and saves the blob back in ShutdownShaderStorage, which
        runs both on shutdown and before a storage switch;
      - ALSO dumps each creation thread's own cache periodically
        (every 20 creations or 30 s) to vk_pipeline_cache.bin.thread<N>:
        the professor kills the app from recents, so the shutdown save
        often never runs and every launch recompiled from scratch
        (seed 0 bytes in the run #44 log). A thread dumping only its
        own cache needs no extra synchronization (it is the only user
        of that cache); at startup the per-thread blobs are merged
        into each new thread cache. This kills first-appearance
        pipeline hitches from the second launch on.
    A stale blob (driver update) falls back to an empty cache.
    """
    marker = "NACHO_VK_PIPELINE_CACHE"

    inc = sdk / "include/rex/ui/vulkan/functions/device_1_0.inc"
    text = inc.read_text()
    if "vkCreatePipelineCache" not in text:
        anchor = "XE_UI_VULKAN_FUNCTION(vkCreatePipelineLayout)\n"
        if anchor not in text:
            raise SystemExit(f"patch anchor not found in {inc}: vkCreatePipelineLayout")
        text = text.replace(
            anchor,
            anchor
            + "XE_UI_VULKAN_FUNCTION(vkCreatePipelineCache)  // NACHO_VK_PIPELINE_CACHE\n"
            + "XE_UI_VULKAN_FUNCTION(vkDestroyPipelineCache)\n"
            + "XE_UI_VULKAN_FUNCTION(vkGetPipelineCacheData)\n"
            + "XE_UI_VULKAN_FUNCTION(vkMergePipelineCaches)\n",
            1,
        )
        inc.write_text(text)
        print(f"patched: {inc}")
    else:
        print(f"already patched: {inc}")

    header = sdk / "include/rex/graphics/vulkan/pipeline_cache.h"
    text = header.read_text()
    if marker not in text:
        anchor = "  std::filesystem::path shader_storage_cache_root_;\n"
        if anchor not in text:
            raise SystemExit(f"patch anchor not found in {header}: shader_storage_cache_root_")
        text = text.replace(
            anchor,
            anchor
            + "\n"
            + "  // NACHO_VK_PIPELINE_CACHE: persistent driver pipeline cache,\n"
            + "  // one VkPipelineCache per creation thread (see patch script).\n"
            + "  VkPipelineCache NachoThreadPipelineCache(\n"
            + "      const ui::vulkan::VulkanDevice* vulkan_device);\n"
            + "  void NachoMaybeSaveThreadCache(\n"
            + "      const ui::vulkan::VulkanDevice* vulkan_device,\n"
            + "      VkPipelineCache cache);\n"
            + "  void NachoSaveAndDestroyPipelineCaches();\n"
            + "  std::mutex nacho_vk_cache_lock_;\n"
            + "  std::vector<VkPipelineCache> nacho_vk_caches_;\n"
            + "  std::vector<uint8_t> nacho_vk_cache_seed_;\n"
            + "  std::vector<std::vector<uint8_t>> nacho_vk_cache_extra_seeds_;\n"
            + "  std::filesystem::path nacho_vk_cache_path_;\n"
            + "  std::atomic<uint32_t> nacho_vk_cache_generation_{0};\n",
            1,
        )
        header.write_text(text)
        print(f"patched: {header}")
    else:
        print(f"already patched: {header}")

    cpp = sdk / "src/graphics/vulkan/pipeline_cache.cpp"
    text = cpp.read_text()
    if marker in text:
        print(f"already patched: {cpp}")
        return

    helpers = r'''
// NACHO_VK_PIPELINE_CACHE: see tools/patch_rexglue.py. One driver
// pipeline cache per creation thread, seeded from the blob saved by the
// previous launch, merged and written back on storage shutdown.
VkPipelineCache VulkanPipelineCache::NachoThreadPipelineCache(
    const ui::vulkan::VulkanDevice* vulkan_device) {
  thread_local VkPipelineCache cache = VK_NULL_HANDLE;
  thread_local const VulkanPipelineCache* owner = nullptr;
  thread_local uint32_t generation = 0;
  const uint32_t current_generation =
      nacho_vk_cache_generation_.load(std::memory_order_acquire);
  if (cache != VK_NULL_HANDLE && owner == this &&
      generation == current_generation) {
    return cache;
  }
  cache = VK_NULL_HANDLE;
  owner = this;
  generation = current_generation;
  if (!vulkan_device) {
    return VK_NULL_HANDLE;
  }
  const ui::vulkan::VulkanDevice::Functions& dfn = vulkan_device->functions();
  std::vector<uint8_t> seed;
  std::vector<std::vector<uint8_t>> extra_seeds;
  {
    std::lock_guard<std::mutex> lock(nacho_vk_cache_lock_);
    seed = nacho_vk_cache_seed_;
    extra_seeds = nacho_vk_cache_extra_seeds_;
  }
  VkPipelineCacheCreateInfo create_info{};
  create_info.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO;
  create_info.initialDataSize = seed.size();
  create_info.pInitialData = seed.empty() ? nullptr : seed.data();
  if (dfn.vkCreatePipelineCache(vulkan_device->device(), &create_info,
                                nullptr, &cache) != VK_SUCCESS) {
    // Stale or incompatible blob (e.g. driver update): start empty.
    create_info.initialDataSize = 0;
    create_info.pInitialData = nullptr;
    cache = VK_NULL_HANDLE;
    if (dfn.vkCreatePipelineCache(vulkan_device->device(), &create_info,
                                  nullptr, &cache) != VK_SUCCESS) {
      return VK_NULL_HANDLE;
    }
  }
  // Merge the per-thread blobs dumped periodically by the previous
  // launch (the shutdown save often never runs: recents kill).
  for (const std::vector<uint8_t>& extra : extra_seeds) {
    if (extra.empty()) {
      continue;
    }
    VkPipelineCacheCreateInfo extra_info{};
    extra_info.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO;
    extra_info.initialDataSize = extra.size();
    extra_info.pInitialData = extra.data();
    VkPipelineCache extra_cache = VK_NULL_HANDLE;
    if (dfn.vkCreatePipelineCache(vulkan_device->device(), &extra_info,
                                  nullptr, &extra_cache) == VK_SUCCESS &&
        extra_cache != VK_NULL_HANDLE) {
      dfn.vkMergePipelineCaches(vulkan_device->device(), cache, 1,
                                &extra_cache);
      dfn.vkDestroyPipelineCache(vulkan_device->device(), extra_cache,
                                 nullptr);
    }
  }
  {
    std::lock_guard<std::mutex> lock(nacho_vk_cache_lock_);
    nacho_vk_caches_.push_back(cache);
  }
  return cache;
}

// Periodic per-thread dump, called by the creation thread right after
// it creates a pipeline with its own cache (the only user of that
// cache, so vkGetPipelineCacheData needs no extra synchronization).
// Every 20 creations or 30 s, whichever first, so a recents kill loses
// at most a few seconds of compiled pipelines.
void VulkanPipelineCache::NachoMaybeSaveThreadCache(
    const ui::vulkan::VulkanDevice* vulkan_device, VkPipelineCache cache) {
  if (!vulkan_device || cache == VK_NULL_HANDLE) {
    return;
  }
  thread_local int creations_since_save = 0;
  thread_local std::chrono::steady_clock::time_point last_save{};
  ++creations_since_save;
  const auto now = std::chrono::steady_clock::now();
  if (creations_since_save < 20 &&
      now - last_save < std::chrono::seconds(30)) {
    return;
  }
  creations_since_save = 0;
  last_save = now;
  std::filesystem::path path;
  {
    std::lock_guard<std::mutex> lock(nacho_vk_cache_lock_);
    path = nacho_vk_cache_path_;
  }
  if (path.empty()) {
    return;
  }
  path += ".thread";
  path += std::to_string(
      std::hash<std::thread::id>{}(std::this_thread::get_id()) % 64);
  const ui::vulkan::VulkanDevice::Functions& dfn = vulkan_device->functions();
  const VkDevice device = vulkan_device->device();
  size_t data_size = 0;
  if (dfn.vkGetPipelineCacheData(device, cache, &data_size, nullptr) !=
          VK_SUCCESS ||
      data_size == 0 || data_size > 64 * 1024 * 1024) {
    return;
  }
  std::vector<uint8_t> data(data_size);
  if (dfn.vkGetPipelineCacheData(device, cache, &data_size, data.data()) !=
      VK_SUCCESS) {
    return;
  }
  data.resize(data_size);
  std::filesystem::path tmp_path = path;
  tmp_path += ".tmp";
  if (FILE* file = std::fopen(rex::path_to_utf8(tmp_path).c_str(), "wb")) {
    const bool written =
        std::fwrite(data.data(), 1, data.size(), file) == data.size();
    std::fclose(file);
    if (written) {
      std::error_code ec;
      std::filesystem::rename(tmp_path, path, ec);
    }
  }
}

void VulkanPipelineCache::NachoSaveAndDestroyPipelineCaches() {
  std::vector<VkPipelineCache> caches;
  std::filesystem::path path;
  {
    std::lock_guard<std::mutex> lock(nacho_vk_cache_lock_);
    caches.swap(nacho_vk_caches_);
    path = nacho_vk_cache_path_;
  }
  // Invalidate the thread_local handles before destroying them.
  nacho_vk_cache_generation_.fetch_add(1, std::memory_order_acq_rel);
  if (caches.empty()) {
    return;
  }
  const ui::vulkan::VulkanDevice* vulkan_device =
      command_processor_.GetVulkanDevice();
  if (!vulkan_device) {
    return;
  }
  const ui::vulkan::VulkanDevice::Functions& dfn = vulkan_device->functions();
  const VkDevice device = vulkan_device->device();
  if (caches.size() > 1) {
    dfn.vkMergePipelineCaches(device, caches[0],
                              uint32_t(caches.size() - 1), caches.data() + 1);
  }
  if (!path.empty()) {
    size_t data_size = 0;
    if (dfn.vkGetPipelineCacheData(device, caches[0], &data_size, nullptr) ==
            VK_SUCCESS &&
        data_size > 0) {
      std::vector<uint8_t> data(data_size);
      if (dfn.vkGetPipelineCacheData(device, caches[0], &data_size,
                                     data.data()) == VK_SUCCESS) {
        data.resize(data_size);
        std::filesystem::path tmp_path = path;
        tmp_path += ".tmp";
        if (FILE* file =
                std::fopen(rex::path_to_utf8(tmp_path).c_str(), "wb")) {
          const bool written =
              std::fwrite(data.data(), 1, data.size(), file) == data.size();
          std::fclose(file);
          if (written) {
            {
              std::lock_guard<std::mutex> lock(nacho_vk_cache_lock_);
              nacho_vk_cache_seed_ = data;
            }
            std::error_code ec;
            std::filesystem::rename(tmp_path, path, ec);
            if (!ec) {
              REXGPU_INFO(
                  "NACHO_VK_PIPELINE_CACHE: saved {} bytes to {}",
                  data.size(), rex::path_to_utf8(path));
            }
          }
        }
      }
    }
  }
  for (const VkPipelineCache cache : caches) {
    dfn.vkDestroyPipelineCache(device, cache, nullptr);
  }
}

'''
    anchor = "void VulkanPipelineCache::InitializeShaderStorage("
    if anchor not in text:
        raise SystemExit(f"patch anchor not found in {cpp}: InitializeShaderStorage")
    text = text.replace(anchor, helpers + anchor, 1)
    for include in ("<chrono>", "<thread>", "<functional>"):
        if f"#include {include}" not in text:
            text = text.replace("#include <atomic>\n",
                                f"#include <atomic>\n#include {include}\n", 1)

    anchor = '  auto shader_storage_root = cache_root / "shaders";\n'
    if anchor not in text:
        raise SystemExit(f"patch anchor not found in {cpp}: shader_storage_root")
    load_seed = r'''  {
    // NACHO_VK_PIPELINE_CACHE: load the driver blob from the last launch.
    const std::filesystem::path nacho_cache_path =
        cache_root / "vk_pipeline_cache.bin";
    std::vector<uint8_t> nacho_seed;
    if (FILE* nacho_file =
            std::fopen(rex::path_to_utf8(nacho_cache_path).c_str(), "rb")) {
      if (std::fseek(nacho_file, 0, SEEK_END) == 0) {
        const long nacho_size = std::ftell(nacho_file);
        if (nacho_size > 0 && nacho_size <= 64 * 1024 * 1024 &&
            std::fseek(nacho_file, 0, SEEK_SET) == 0) {
          nacho_seed.resize(size_t(nacho_size));
          if (std::fread(nacho_seed.data(), 1, nacho_seed.size(),
                         nacho_file) != nacho_seed.size()) {
            nacho_seed.clear();
          }
        }
      }
      std::fclose(nacho_file);
    }
    // Per-thread blobs dumped periodically by the previous launch
    // (vk_pipeline_cache.bin.thread<N>): merged into each new thread
    // cache, so a recents kill no longer loses the whole cache.
    std::vector<std::vector<uint8_t>> nacho_extra_seeds;
    size_t nacho_extra_bytes = 0;
    {
      std::error_code nacho_ec;
      for (const auto& nacho_entry :
           std::filesystem::directory_iterator(cache_root, nacho_ec)) {
        const std::string nacho_name =
            nacho_entry.path().filename().string();
        if (nacho_name.rfind("vk_pipeline_cache.bin.thread", 0) != 0 ||
            nacho_name.size() > 4 &&
                nacho_name.compare(nacho_name.size() - 4, 4, ".tmp") == 0) {
          continue;
        }
        if (FILE* nacho_file = std::fopen(
                rex::path_to_utf8(nacho_entry.path()).c_str(), "rb")) {
          if (std::fseek(nacho_file, 0, SEEK_END) == 0) {
            const long nacho_size = std::ftell(nacho_file);
            if (nacho_size > 0 && nacho_size <= 64 * 1024 * 1024 &&
                std::fseek(nacho_file, 0, SEEK_SET) == 0) {
              std::vector<uint8_t> nacho_blob(static_cast<size_t>(nacho_size));
              if (std::fread(nacho_blob.data(), 1, nacho_blob.size(),
                             nacho_file) == nacho_blob.size()) {
                nacho_extra_bytes += nacho_blob.size();
                nacho_extra_seeds.push_back(std::move(nacho_blob));
              }
            }
          }
          std::fclose(nacho_file);
        }
      }
    }
    {
      std::lock_guard<std::mutex> nacho_lock(nacho_vk_cache_lock_);
      nacho_vk_cache_path_ = nacho_cache_path;
      nacho_vk_cache_seed_ = std::move(nacho_seed);
      nacho_vk_cache_extra_seeds_ = std::move(nacho_extra_seeds);
    }
    // Always log: run #42 had no line at all, which was indistinguishable
    // from the patch not running (it was a first launch with no blob yet,
    // and the log was captured mid-session, before the shutdown save).
    REXGPU_INFO(
        "NACHO_VK_PIPELINE_CACHE: seed {} bytes + {} thread blobs "
        "({} bytes) from {}",
        nacho_vk_cache_seed_.size(), nacho_vk_cache_extra_seeds_.size(),
        nacho_extra_bytes, rex::path_to_utf8(nacho_cache_path));
  }
'''
    text = text.replace(anchor, anchor + load_seed, 1)

    anchor = "  shader_storage_cache_root_.clear();\n  shader_storage_title_id_ = 0;\n}\n"
    if anchor not in text:
        raise SystemExit(f"patch anchor not found in {cpp}: ShutdownShaderStorage tail")
    text = text.replace(
        anchor,
        "  NachoSaveAndDestroyPipelineCaches();  // NACHO_VK_PIPELINE_CACHE\n"
        + anchor,
        1,
    )

    anchor = (
        "  VkResult create_result = dfn.vkCreateGraphicsPipelines(device, VK_NULL_HANDLE, 1,\n"
        "                                                         &pipeline_create_info, nullptr, &pipeline);\n"
    )
    if anchor not in text:
        raise SystemExit(f"patch anchor not found in {cpp}: vkCreateGraphicsPipelines")
    text = text.replace(
        anchor,
        "  const VkPipelineCache nacho_thread_cache =\n"
        "      NachoThreadPipelineCache(vulkan_device);  // NACHO_VK_PIPELINE_CACHE\n"
        "  VkResult create_result = dfn.vkCreateGraphicsPipelines(\n"
        "      device, nacho_thread_cache, 1,\n"
        "      &pipeline_create_info, nullptr, &pipeline);\n"
        "  if (create_result == VK_SUCCESS) {\n"
        "    NachoMaybeSaveThreadCache(vulkan_device, nacho_thread_cache);\n"
        "  }\n",
        1,
    )

    # Precompile progress: stored pipelines are already created up front
    # in InitializeShaderStorage (blocking, on creation threads); log
    # progress so a slow first launch is visibly "preparing shaders"
    # in the log instead of a silent hang, and so we can measure how
    # long precompilation takes with/without the driver blob.
    anchor = (
        "        if (EnsurePipelineCreated(pipeline_creations[creation_index])) {\n"
        "          created_pipeline_count.fetch_add(1);\n"
        "        }\n"
    )
    if anchor not in text:
        raise SystemExit(f"patch anchor not found in {cpp}: creation_worker")
    text = text.replace(
        anchor,
        "        if (EnsurePipelineCreated(pipeline_creations[creation_index])) {\n"
        "          const size_t nacho_created =\n"
        "              created_pipeline_count.fetch_add(1) + 1;\n"
        "          if (nacho_created % 50 == 0 ||\n"
        "              nacho_created == pipeline_creations.size()) {\n"
        "            REXGPU_INFO(\n"
        "                \"NACHO_VK_PIPELINE_CACHE: precompiling shaders \"\n"
        "                \"{}/{} pipelines\",\n"
        "                nacho_created, pipeline_creations.size());\n"
        "          }\n"
        "        }\n",
        1,
    )

    cpp.write_text(text)
    print(f"patched: {cpp}")


def patch_vulkan_custom_driver(sdk: pathlib.Path) -> None:
    """Custom Vulkan ICD (RADV Xclipse) instead of the system loader.

    The SDK loads libvulkan.so and takes vkGetInstanceProcAddr /
    vkDestroyInstance from it; everything else already goes through
    vkGetInstanceProcAddr. A Mesa Android ICD (vulkan.radeon.so from
    JimVulkan/radv-xclipse, verified: arm64, exports only
    vk_icdGetInstanceProcAddr / vk_icdNegotiateLoaderICDInterfaceVersion /
    vk_icdGetPhysicalDeviceProcAddr, and provides VK_KHR_android_surface
    itself) can therefore replace the loader wholesale: its
    vk_icdGetInstanceProcAddr becomes our vkGetInstanceProcAddr.

    main.cpp copies the driver from /sdcard/Doritos/driver/ into the
    app's internal storage (dlopen from shared storage is blocked by
    W^X / linker namespaces) and writes the internal path into
    `nacho_vulkan_driver_path` via dlsym before graphics init. Empty
    path = system driver, the default.

    Fallback: the custom driver is probed first (dlopen, negotiate,
    create a throwaway instance, enumerate a physical device, log its
    name/driver version). Any failure logs NACHO_DRIVER and falls back
    to the system loader in the same launch.
    """
    cpp = sdk / "src/ui/vulkan/vulkan_instance.cpp"
    if not cpp.is_file():
        print(f"warning: {cpp} not found, custom driver skipped")
        return
    text = cpp.read_text()
    if "NACHO_DRIVER" in text:
        print(f"already patched: {cpp}")
        return

    anchor = '#include <rex/ui/vulkan/presenter.h>\n'
    if anchor not in text:
        print(f"warning: include anchor moved in {cpp}, custom driver skipped")
        return
    text = text.replace(
        anchor,
        anchor + "#ifndef _WIN32\n#include <dlfcn.h>  // NACHO_DRIVER\n#endif\n",
        1,
    )

    helper = r'''
// NACHO_DRIVER: custom Vulkan ICD (RADV Xclipse) support. main.cpp
// writes the internal-storage path of the driver .so here via dlsym
// before graphics init; empty means the system driver. See
// tools/patch_rexglue.py (patch_vulkan_custom_driver).
extern "C" char nacho_vulkan_driver_path[512] = {0};
namespace {
void* nacho_driver_handle = nullptr;
PFN_vkGetInstanceProcAddr nacho_icd_gipa = nullptr;
void NachoDestroyInstance(VkInstance instance,
                          const VkAllocationCallbacks* allocator) {
  if (nacho_icd_gipa) {
    const auto destroy = PFN_vkDestroyInstance(
        nacho_icd_gipa(instance, "vkDestroyInstance"));
    if (destroy) {
      destroy(instance, allocator);
    }
  }
}
// Probe the custom ICD and, on success, wire it into `ifn` in place of
// the system loader. Any failure logs NACHO_DRIVER and returns false so
// the caller falls back to libvulkan.so in the same launch.
bool NachoTryCustomDriver(VulkanInstance::Functions& ifn) {
#ifndef _WIN32
  if (!nacho_vulkan_driver_path[0]) {
    return false;
  }
  REXLOG_INFO("NACHO_DRIVER: trying custom Vulkan driver {}", nacho_vulkan_driver_path);
  void* handle = dlopen(nacho_vulkan_driver_path, RTLD_NOW | RTLD_LOCAL);
  if (!handle) {
    REXLOG_ERROR("NACHO_DRIVER: dlopen failed: {} - falling back to system driver",
                 dlerror() ? dlerror() : "unknown error");
    return false;
  }
  const auto gipa = PFN_vkGetInstanceProcAddr(
      dlsym(handle, "vk_icdGetInstanceProcAddr"));
  if (!gipa) {
    REXLOG_ERROR("NACHO_DRIVER: no vk_icdGetInstanceProcAddr - falling back to system driver");
    dlclose(handle);
    return false;
  }
  if (const auto negotiate =
          reinterpret_cast<VkResult (*)(uint32_t*)>(
              dlsym(handle, "vk_icdNegotiateLoaderICDInterfaceVersion"))) {
    uint32_t interface_version = 7;
    negotiate(&interface_version);
    REXLOG_INFO("NACHO_DRIVER: ICD interface version {}", interface_version);
  }
  nacho_icd_gipa = gipa;  // so NachoDestroyInstance works for the probe
  // Probe: a throwaway instance + one physical device. This catches a
  // driver for the wrong GPU before the real instance creation, while
  // falling back is still possible.
  const auto create_instance =
      PFN_vkCreateInstance(gipa(nullptr, "vkCreateInstance"));
  const auto enumerate_devices = PFN_vkEnumeratePhysicalDevices(
      gipa(nullptr, "vkEnumeratePhysicalDevices"));
  if (!create_instance || !enumerate_devices) {
    REXLOG_ERROR("NACHO_DRIVER: missing vkCreateInstance/vkEnumeratePhysicalDevices - falling back to system driver");
    dlclose(handle);
    return false;
  }
  VkApplicationInfo app_info{};
  app_info.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO;
  app_info.apiVersion = VK_MAKE_API_VERSION(0, 1, 1, 0);
  VkInstanceCreateInfo create_info{};
  create_info.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
  create_info.pApplicationInfo = &app_info;
  VkInstance probe_instance = VK_NULL_HANDLE;
  const VkResult probe_result =
      create_instance(&create_info, nullptr, &probe_instance);
  if (probe_result != VK_SUCCESS || !probe_instance) {
    REXLOG_ERROR("NACHO_DRIVER: probe vkCreateInstance failed ({}) - falling back to system driver",
                 int(probe_result));
    dlclose(handle);
    return false;
  }
  uint32_t device_count = 0;
  enumerate_devices(probe_instance, &device_count, nullptr);
  if (!device_count) {
    REXLOG_ERROR("NACHO_DRIVER: no physical device - falling back to system driver");
    NachoDestroyInstance(probe_instance, nullptr);
    dlclose(handle);
    return false;
  }
  VkPhysicalDevice probe_device = VK_NULL_HANDLE;
  uint32_t one = 1;
  enumerate_devices(probe_instance, &one, &probe_device);
  if (const auto get_properties = PFN_vkGetPhysicalDeviceProperties(
          gipa(probe_instance, "vkGetPhysicalDeviceProperties"))) {
    VkPhysicalDeviceProperties properties{};
    get_properties(probe_device, &properties);
    REXLOG_INFO("NACHO_DRIVER: custom driver OK - device '{}' driverVersion={:#x} apiVersion={}.{}.{}",
                properties.deviceName, properties.driverVersion,
                VK_API_VERSION_MAJOR(properties.apiVersion),
                VK_API_VERSION_MINOR(properties.apiVersion),
                VK_API_VERSION_PATCH(properties.apiVersion));
  }
  NachoDestroyInstance(probe_instance, nullptr);
  nacho_driver_handle = handle;  // kept open for the process lifetime
  ifn.vkGetInstanceProcAddr = gipa;
  ifn.vkDestroyInstance = &NachoDestroyInstance;
  return true;
#else
  (void)ifn;
  return false;
#endif
}
}  // namespace

'''
    anchor = "std::unique_ptr<VulkanInstance> VulkanInstance::Create("
    if anchor not in text:
        print(f"warning: Create anchor moved in {cpp}, custom driver skipped")
        return
    text = text.replace(anchor, helper.lstrip("\n") + anchor, 1)

    old = """#else
  loader_loaded = vulkan_instance->loader_.Load(platform::lib_names::kVulkanLoader);
  if (!loader_loaded) {
    REXLOG_ERROR("Failed to load {}", platform::lib_names::kVulkanLoader);
    return nullptr;
  }
#endif
"""
    new = """#else
  // NACHO_DRIVER: custom ICD first (probed, with fallback), system
  // loader otherwise.
  const bool nacho_custom_driver = NachoTryCustomDriver(ifn);
  if (nacho_custom_driver) {
    loader_loaded = true;
  } else {
    if (nacho_vulkan_driver_path[0]) {
      REXLOG_INFO("NACHO_DRIVER: using system driver (fallback)");
    } else {
      REXLOG_INFO("NACHO_DRIVER: using system driver");
    }
    loader_loaded = vulkan_instance->loader_.Load(platform::lib_names::kVulkanLoader);
    if (!loader_loaded) {
      REXLOG_ERROR("Failed to load {}", platform::lib_names::kVulkanLoader);
      return nullptr;
    }
  }
#endif
"""
    if old not in text:
        print(f"warning: loader anchor moved in {cpp}, custom driver skipped")
        return
    text = text.replace(old, new, 1)

    old = """#define XE_VULKAN_LOAD_LOADER_FUNCTION(name) \\
  functions_loaded &= (ifn.name = vulkan_instance->loader_.GetSymbol<PFN_##name>(#name)) != nullptr;
  XE_VULKAN_LOAD_LOADER_FUNCTION(vkGetInstanceProcAddr);
  XE_VULKAN_LOAD_LOADER_FUNCTION(vkDestroyInstance);
#undef XE_VULKAN_LOAD_LOADER_FUNCTION
"""
    new = """#if !REX_PLATFORM_MAC
  if (!nacho_custom_driver) {
#endif
#define XE_VULKAN_LOAD_LOADER_FUNCTION(name) \\
  functions_loaded &= (ifn.name = vulkan_instance->loader_.GetSymbol<PFN_##name>(#name)) != nullptr;
    XE_VULKAN_LOAD_LOADER_FUNCTION(vkGetInstanceProcAddr);
    XE_VULKAN_LOAD_LOADER_FUNCTION(vkDestroyInstance);
#undef XE_VULKAN_LOAD_LOADER_FUNCTION
#if !REX_PLATFORM_MAC
  }
#endif
"""
    if old not in text:
        print(f"warning: loader-function anchor moved in {cpp}, custom driver skipped")
        return
    text = text.replace(old, new, 1)

    cpp.write_text(text)
    print(f"patched: {cpp}")


def patch_fpscr_and_runtime_compat(sdk: pathlib.Path) -> None:
    """Fix two SDK compile breaks seen in CI run #47.

    1. fpscr.h (rex/platform/fpscr.h in the pinned SDK, rex/arch/fpscr.h
       in other layouts): the aarch64 setcsr passes a u32 to
       `msr fpcr, %0`. The instruction needs a 64-bit register; when the
       compiler allocates a w register the assembler rejects it
       ("invalid operand for instruction: msr fpcr, x8/w8"). Cast to
       u64 so the operand is always an x register. This is latent in
       the pinned SDK and only bites in TUs/register allocations that
       materialize the value in a w register, which is why earlier
       runs compiled.
    2. Some SDK trees in the CI cache reference `guest_memory_` on the
       Runtime class while the runtime header in the same tree only
       declares `memory_` ("no member named 'guest_memory_' in
       'rex::runtime::Runtime'"). On the pinned SDK there are no such
       references and this is a no-op; when they exist and the header
       does not declare the member, rewrite the references to the
       declared `memory_` member so the tree compiles as one version.
    """
    for rel in ("include/rex/platform/fpscr.h", "include/rex/arch/fpscr.h"):
        path = sdk / rel
        if not path.is_file():
            continue
        text = path.read_text()
        # Repair the first version of this patch (runs #48-#50): the
        # marker was a // comment placed before setcsr's closing
        # brace, commenting the brace out and leaving the function
        # unclosed -- the parse error then cascaded into whichever
        # headers came next (libc++ __iterator/pointer_traits, simde),
        # which looked like a poisoned CI cache but was ours.
        broken = '"r"(static_cast<u64>(csr)));  // NACHO_FPSCR_U64 }'
        if broken in text:
            text = text.replace(
                broken,
                '"r"(static_cast<u64>(csr))); } /* NACHO_FPSCR_U64 */',
                1)
            path.write_text(text)
            print(f"patched (fpscr brace repair): {path}")
            continue
        if "NACHO_FPSCR_U64" in text:
            print(f"already patched: {path}")
            continue
        old = '__asm__ __volatile__("msr fpcr, %0" : : "r"(csr));'
        if old not in text:
            print(f"warning: fpscr setcsr anchor moved in {path}, skipped")
            continue
        new = ('__asm__ __volatile__("msr fpcr, %0" : : '
               '"r"(static_cast<u64>(csr))); /* NACHO_FPSCR_U64 */')
        path.write_text(text.replace(old, new, 1))
        print(f"patched: {path}")

    # Repair a vexing-parse bug shipped in the periodic pipeline-cache
    # dump (run #47): `std::vector<uint8_t> nacho_blob(size_t(n));`
    # declares a function, not a vector. Fix it even when the cache
    # patch marker is already present in a cached SDK tree.
    cache_cpp = sdk / "src/graphics/vulkan/pipeline_cache.cpp"
    if cache_cpp.is_file():
        text = cache_cpp.read_text()
        broken = "std::vector<uint8_t> nacho_blob(size_t(nacho_size));"
        if broken in text:
            cache_cpp.write_text(text.replace(
                broken,
                "std::vector<uint8_t> nacho_blob("
                "static_cast<size_t>(nacho_size));",
                1))
            print(f"patched (vexing-parse repair): {cache_cpp}")

    runtime_headers = [
        p for p in (sdk / "include").rglob("runtime.h")
    ] + [
        p for p in (sdk / "include").rglob("title_runtime.h")
    ]
    declares_guest_memory = any(
        "guest_memory_" in p.read_text(errors="ignore")
        for p in runtime_headers
    )
    if declares_guest_memory:
        return
    # Strictly scoped fallback (only reached when self-heal could not
    # restore the pinned tree): SDK sources and rex headers only,
    # never symlinks, never vendored/third-party code, never anything
    # outside the SDK dir -- in particular this can never touch NDK
    # or libc++ headers. Member-access references only, plus bare
    # use inside Runtime member functions.
    sdk_resolved = sdk.resolve()
    for root in (sdk / "src", sdk / "include/rex"):
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.suffix not in (".cpp", ".h", ".hpp", ".cc"):
                continue
            if path.is_symlink() or not path.is_file():
                continue
            if any(part in ("third_party", "extern", "vendor")
                   for part in path.parts):
                continue
            if sdk_resolved not in path.resolve().parents:
                continue
            text = path.read_text(errors="ignore")
            if "guest_memory_" not in text:
                continue
            new_text = text.replace(".guest_memory_", ".memory_")
            new_text = new_text.replace("->guest_memory_", "->memory_")
            if new_text == text and "Runtime::" in text:
                new_text = re.sub(r"\bguest_memory_\b", "memory_", text)
            if new_text != text:
                path.write_text(new_text)
                print(f"patched (guest_memory_ compat): {path}")


def clean_poisoned_workspace(sdk: pathlib.Path, from_cmake: bool) -> None:
    """Remove cache-restored debris that is not in the repository.

    Run #49 failed in 2m compiling app/src/main/cpp/native-lib.cpp
    ('jni.h' file not found) -- a file that does not exist in the repo
    (only CMakeLists.txt, avatar/ and main.cpp live there) and that
    our CMakeLists never references (explicit source list, no glob).
    It can only have come from the fixed-key CI cache restoring an
    old workspace snapshot over the checkout, together with a stale
    android/app/.cxx whose build.ninja still lists the template file
    and whose CMakeCache points at another runner's NDK sysroot --
    hence jni.h missing. The same frozen cache poisoned the SDK tree
    in runs #47/#48 (see ensure_pinned_sdk).

    Deleting the stray template source is always safe: nothing in the
    repo references its symbols. Deleting .cxx/build is only safe
    before Gradle starts, so it is skipped when CMake invokes us
    mid-configure (--from-cmake); in that path the NACHO_CACHE_EPOCH
    cmake argument in build.gradle.kts is what forces AGP to wipe
    and reconfigure .cxx instead of trusting the restored metadata.
    """
    repo_root = sdk.resolve().parent
    cpp_dir = repo_root / "android/app/src/main/cpp"
    if not (cpp_dir / "CMakeLists.txt").is_file():
        return  # not the CI layout (e.g. local scan); touch nothing
    stray = cpp_dir / "native-lib.cpp"
    if stray.is_file():
        stray.unlink()
        print(f"removed cache-restored template file: {stray}")
    if from_cmake:
        return
    for stale in (repo_root / "android/app/.cxx",
                  repo_root / "android/app/build"):
        if stale.is_dir():
            shutil.rmtree(stale, ignore_errors=True)
            print(f"removed stale native build dir: {stale}")


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--from-cmake"]
    from_cmake = "--from-cmake" in sys.argv[1:]
    if len(args) != 1:
        print(f"usage: {sys.argv[0]} <rexglue-sdk-dir> [--from-cmake]",
              file=sys.stderr)
        return 2
    sdk = pathlib.Path(args[0])
    clean_poisoned_workspace(sdk, from_cmake)
    if not (sdk / "src/system/mmio_handler.cpp").is_file():
        print(f"not a ReXGlue SDK checkout: {sdk}", file=sys.stderr)
        return 2
    ensure_pinned_sdk(sdk)
    patch_function_dispatcher(sdk)
    patch_mmio_handler(sdk)
    patch_xmemory(sdk)
    patch_xma(sdk)
    patch_exception_handler(sdk)
    patch_host_stack(sdk)
    patch_present_pacing(sdk)
    patch_avatar_exports(sdk)
    patch_vulkan_pipeline_cache(sdk)
    patch_vulkan_custom_driver(sdk)
    patch_fpscr_and_runtime_compat(sdk)
    fix_generated_gotos(pathlib.Path.cwd())
    print("Nacho ReXGlue patches applied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
