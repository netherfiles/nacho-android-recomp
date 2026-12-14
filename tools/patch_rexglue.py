#!/usr/bin/env python3
"""Apply Nacho bring-up patches to the pinned ReXGlue SDK checkout.

The Android workflow downloads a pristine SDK and then runs this script.
Every replacement is anchored and idempotent: if upstream moves, the build
fails loudly instead of silently producing an APK without the diagnostics.
"""

from __future__ import annotations

import pathlib
import sys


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
    """Turn cross-function gotos in generated code into tail calls.

    Registering every pointer-called address splits some original
    functions at loop heads. The codegen then emits `goto loc_<addr>`
    in the parent even though that label now lives in the split-off
    function, which does not compile. The target is a registered
    function, so a tail call preserves the semantics.
    """
    import re

    gen = root / "generated/default"
    if not gen.is_dir():
        print(f"no generated code at {gen}, skipping goto fix")
        return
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
                return f"sub_{label[4:]}(ctx, base); return;"

            body = re.sub(r"goto (loc_[0-9A-Fa-f]+);", repl, body)
            # Unresolved jump/branch/call sites whose target is a
            # registered function: dispatch indirectly as a tail call
            # instead of aborting.
            def fatal_repl(m: "re.Match[str]") -> str:
                nonlocal changed, fixed
                changed = True
                fixed += 1
                return f"REX_CALL_INDIRECT_FUNC({m.group(1)}); return;"

            body = re.sub(
                r'REX_FATAL\("Jump target (0x[0-9A-F]+) unresolved at bctr 0x[0-9A-F]+"\);',
                fatal_repl, body)
            body = re.sub(
                r'REX_FATAL\("Unresolved (?:branch|call) from 0x[0-9A-F]+ to (0x[0-9A-F]+)"\);',
                fatal_repl, body)
            # Conditional forms need braces around the tail call.
            body = re.sub(
                r"(if \([^)]*\) )REX_CALL_INDIRECT_FUNC\((0x[0-9A-F]+)\); return;",
                r"\1{ REX_CALL_INDIRECT_FUNC(\2); return; }", body)
            out.append(body)
        if changed:
            header = "\n".join(sorted(set(decls))) + "\n"
            path.write_text(out[0] + header + "".join(out[1:]))
            print(f"fixed cross-function gotos in {path.name}")
    print(f"cross-function goto fix: {fixed} replaced")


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


def main() -> int:
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} <rexglue-sdk-dir>", file=sys.stderr)
        return 2
    sdk = pathlib.Path(sys.argv[1])
    if not (sdk / "src/system/mmio_handler.cpp").is_file():
        print(f"not a ReXGlue SDK checkout: {sdk}", file=sys.stderr)
        return 2
    patch_function_dispatcher(sdk)
    patch_mmio_handler(sdk)
    patch_xmemory(sdk)
    patch_xma(sdk)
    patch_exception_handler(sdk)
    fix_generated_gotos(pathlib.Path.cwd())
    print("Nacho ReXGlue patches applied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
