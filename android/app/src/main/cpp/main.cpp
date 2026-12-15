/**
 * Doritos Crash Course - Android native entry point.
 *
 * Largely based on the Android port in EvilNathan/cod3-android (BSD-3-Clause).
 * SDLActivity starts this thread, the ReXGlue runtime mounts the game folder
 * from the phone, loads default.xex and runs the recompiled guest.
 */

#include <SDL3/SDL_main.h>
#include <SDL3/SDL_hints.h>
#include <SDL3/SDL_system.h>

#include <android/log.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <jni.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#include <unwind.h>

#include <atomic>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <memory>
#include <mutex>
#include <thread>
#include <chrono>
#include <string>
#include <utility>

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/main_android.h>
#include <rex/platform.h>
#include <rex/rex_app.h>
#include <rex/ui/windowed_app.h>
#include <rex/ui/windowed_app_context_sdl.h>

#include "avatar/avatar_profile.h"
#include "dcc_init.h"

#if REX_PLATFORM_ANDROID

namespace {

constexpr char kAppIdentifier[] = "dcc";

#define ALOGE(...) __android_log_print(ANDROID_LOG_ERROR, "nacho", __VA_ARGS__)
#define ALOGI(...) __android_log_print(ANDROID_LOG_INFO, "nacho", __VA_ARGS__)

// Written by Java before the SDL thread starts, read on the SDL thread.
std::mutex g_paths_mutex;
std::string g_game_data_path;

// Kept open so a crashing thread can still write to it.
std::atomic<int> g_crash_fd{-1};
char g_crash_path[512] = "/sdcard/Doritos/nacho-crash.txt";

void SetHostPaths(std::string game_data) {
  // Avatar: AvatarAssetPack.toc/manifest.bin vivem na pasta do jogo.
  dcc::SetAvatarGameDir(game_data);
  std::lock_guard lock(g_paths_mutex);
  g_game_data_path = std::move(game_data);
}

std::string GetGameDataPath() {
  std::lock_guard lock(g_paths_mutex);
  return g_game_data_path;
}

// Launcher options (MainActivity writes nacho-options.txt in the game
// folder; SharedPreferences is the UI-side copy). Read once at startup:
// resolution_scale needs a restart in the SDK anyway, and fps_cap /
// frame_gen are applied to the presenter globals before the app starts.
struct NachoOptions {
  int fps_cap = 60;          // 0 = unlimited
  int resolution_scale = 1;  // integer draw scale: 1=720p 2=1440p 3=2160p
  int frame_gen = 1;         // 1 = off, 2 = duplication pacing 2x
  // Performance A/B toggles (Desempenho tab). Defaults are the fast path:
  // memexport readback and host occlusion queries both force mid-frame
  // GPU/CPU synchronization; anisotropic_override=3 (8x) taxes texture
  // sampling on a tile GPU. All reversible from the launcher, no rebuild.
  int memexport_readback = 0;  // 0 = off (fast), 1 = on (accurate)
  int occlusion_query = 0;     // 0 = fake count, 1 = host queries
  int anisotropic = 0;         // 0 = off, 1 = 8x override
  int video_mode = 720;        int submit_each_buffer = 1;  // vulkan_submit_on_primary_buffer_end        // guest video mode height: 720 or 540
  std::string vulkan_driver = "system";  // "system" or "radv" (custom ICD)
};

NachoOptions ReadNachoOptions(const std::string& game_data) {
  NachoOptions options;
  if (game_data.empty()) {
    return options;
  }
  const std::string path = game_data + "/nacho-options.txt";
  FILE* file = std::fopen(path.c_str(), "r");
  if (!file) {
    return options;
  }
  char line[128];
  while (std::fgets(line, sizeof(line), file)) {
    int value = 0;
    if (std::sscanf(line, "fps_cap=%d", &value) == 1) {
      options.fps_cap = value;
    } else if (std::sscanf(line, "resolution_scale=%d", &value) == 1) {
      options.resolution_scale = value;
    } else if (std::sscanf(line, "frame_gen=%d", &value) == 1) {
      options.frame_gen = value;
    } else if (std::sscanf(line, "memexport_readback=%d", &value) == 1) {
      options.memexport_readback = value;
    } else if (std::sscanf(line, "occlusion_query=%d", &value) == 1) {
      options.occlusion_query = value;
    } else if (std::sscanf(line, "anisotropic=%d", &value) == 1) {
      options.anisotropic = value;
    } else if (std::sscanf(line, "video_mode=%d", &value) == 1) {
      options.video_mode = value;
    } else if (std::sscanf(line, "submit_each_buffer=%d", &value) == 1) {
      options.submit_each_buffer = value;
    } else if (char driver[64];
               std::sscanf(line, "vulkan_driver=%63s", driver) == 1) {
      options.vulkan_driver = driver;
    }
  }
  std::fclose(file);
  if (options.fps_cap < 0 || options.fps_cap > 240) options.fps_cap = 60;
  if (options.resolution_scale < 1 || options.resolution_scale > 3) {
    options.resolution_scale = 1;
  }
  if (options.frame_gen != 2) options.frame_gen = 1;
  options.memexport_readback = options.memexport_readback ? 1 : 0;
  options.occlusion_query = options.occlusion_query ? 1 : 0;
  options.anisotropic = options.anisotropic ? 1 : 0;
  if (options.video_mode != 540) options.video_mode = 720;
  options.submit_each_buffer = options.submit_each_buffer ? 1 : 0;
  if (options.vulkan_driver != "radv") options.vulkan_driver = "system";
  return options;
}

// The pacing globals live in librexruntime (NACHO_PACING patch in
// tools/patch_rexglue.py); resolve via dlsym so a missing symbol just
// leaves the presenter defaults (cap 60, frame gen off).
void ApplyPacingOptions(const NachoOptions& options) {
  if (auto* cap = static_cast<std::atomic<int>*>(
          dlsym(RTLD_DEFAULT, "nacho_fps_cap"))) {
    cap->store(options.fps_cap, std::memory_order_relaxed);
  }
  if (auto* gen = static_cast<std::atomic<int>*>(
          dlsym(RTLD_DEFAULT, "nacho_frame_gen"))) {
    gen->store(options.frame_gen, std::memory_order_relaxed);
  }
}

// Custom Vulkan driver (RADV Xclipse): the professor drops the driver
// zip/.so in <game>/driver/ (the launcher extracts the zip there), but
// dlopen from shared storage is blocked by W^X / linker namespaces, so
// copy the .so into the app's internal storage and hand that path to
// the SDK via the nacho_vulkan_driver_path global (NACHO_DRIVER patch
// in tools/patch_rexglue.py). The SDK probes the ICD and falls back to
// the system driver in the same launch if anything fails. Returns a
// human-readable status for the log.
std::string PrepareVulkanDriver(const std::string& game_data,
                                const NachoOptions& options) {
  if (options.vulkan_driver != "radv") {
    return "system";
  }
  namespace fs = std::filesystem;
  const fs::path driver_dir = fs::path(game_data) / "driver";
  fs::path source = driver_dir / "vulkan.radeon.so";
  std::error_code ec;
  if (!fs::is_regular_file(source, ec)) {
    // Any other .so in driver/ counts (renamed driver builds).
    source.clear();
    for (const auto& entry : fs::directory_iterator(driver_dir, ec)) {
      if (entry.is_regular_file(ec) &&
          entry.path().extension() == ".so") {
        source = entry.path();
        break;
      }
    }
    if (source.empty()) {
      return "radv requested but no .so in " + driver_dir.string() +
             " (system fallback)";
    }
  }
  const char* internal = SDL_GetAndroidInternalStoragePath();
  if (!internal || !*internal) {
    return "radv requested but internal storage unavailable (system fallback)";
  }
  const fs::path dest_dir = fs::path(internal) / "driver";
  fs::create_directories(dest_dir, ec);
  const fs::path dest = dest_dir / source.filename();
  const auto source_size = fs::file_size(source, ec);
  ec.clear();
  const auto dest_size = fs::file_size(dest, ec);
  if (ec || dest_size != source_size) {
    ec.clear();
    if (!fs::copy_file(source, dest, fs::copy_options::overwrite_existing,
                       ec)) {
      return "radv copy to internal storage failed: " + ec.message() +
             " (system fallback)";
    }
  }
  ::chmod(dest.c_str(), 0755);
  auto* path_global =
      static_cast<char*>(dlsym(RTLD_DEFAULT, "nacho_vulkan_driver_path"));
  if (!path_global) {
    return "radv staged but SDK global missing (system fallback)";
  }
  std::snprintf(path_global, 512, "%s", dest.c_str());
  return "radv staged at " + dest.string() + " (from " + source.string() +
         ")";
}

void WriteRaw(int fd, const char* text) {
  if (fd < 0 || !text) {
    return;
  }
  const size_t len = std::strlen(text);
  ssize_t written = 0;
  while (static_cast<size_t>(written) < len) {
    const ssize_t n = ::write(fd, text + written, len - written);
    if (n <= 0) {
      return;
    }
    written += n;
  }
}

struct TraceState {
  int fd;
  int depth;
};

_Unwind_Reason_Code TraceFrame(struct _Unwind_Context* ctx, void* arg) {
  auto* state = static_cast<TraceState*>(arg);
  if (state->depth >= 40) {
    return _URC_END_OF_STACK;
  }
  const uintptr_t ip = _Unwind_GetIP(ctx);
  if (ip) {
    char line[40];
    const int n = std::snprintf(line, sizeof(line), "  #%02d %p\n",
                                state->depth, reinterpret_cast<void*>(ip));
    if (n > 0) {
      WriteRaw(state->fd, line);
    }
    ++state->depth;
  }
  return _URC_NO_REASON;
}

void CrashHandler(int sig) {
  int fd = g_crash_fd.load();
  if (fd < 0) {
    fd = ::open(g_crash_path, O_WRONLY | O_CREAT | O_APPEND, 0644);
  }
  char header[64];
  const int n = std::snprintf(header, sizeof(header),
                              "\n=== native crash, signal %d ===\n", sig);
  WriteRaw(fd, header);
  TraceState state{fd, 0};
  _Unwind_Backtrace(TraceFrame, &state);
  ::fsync(fd);
  if (fd >= 0 && fd != g_crash_fd.load()) {
    ::close(fd);
  }
  ::signal(sig, SIG_DFL);
  ::raise(sig);
}

// Give the crash handler its own stack on this thread, so even a host
// stack overflow (the runs #36/#37 silent death) still writes a dump
// instead of double-faulting inside the handler. Guest threads get
// theirs from the SDK patch (NACHO_SIGALTSTACK in threading_posix.cpp).
void InstallAltStack() {
  stack_t alt{};
  alt.ss_size = 64 * 1024;
  alt.ss_sp = std::malloc(alt.ss_size);
  if (alt.ss_sp) {
    ::sigaltstack(&alt, nullptr);
  }
}

void InstallCrashHandler() {
  InstallAltStack();
  struct sigaction action {};
  action.sa_handler = CrashHandler;
  action.sa_flags = SA_RESETHAND | SA_ONSTACK;
  sigemptyset(&action.sa_mask);
  for (const int sig : {SIGSEGV, SIGABRT, SIGILL, SIGFPE, SIGBUS, SIGTRAP}) {
    ::sigaction(sig, &action, nullptr);
  }
}

// The SDK installs its own SIGSEGV/SIGILL handler for guest faults after
// JNI_OnLoad, replacing ours. Reclaim the signals it does not own, and
// leave an atexit marker so a clean exit is distinguishable from a kill.
void InstallLateDiagnostics() {
  InstallAltStack();
  struct sigaction action {};
  action.sa_handler = CrashHandler;
  action.sa_flags = SA_RESETHAND | SA_ONSTACK;
  sigemptyset(&action.sa_mask);
  for (const int sig : {SIGABRT, SIGFPE, SIGBUS, SIGTERM, SIGTRAP}) {
    ::sigaction(sig, &action, nullptr);
  }
  std::atexit([]() {
    int fd = g_crash_fd.load();
    if (fd >= 0) {
      const char msg[] = "\n=== atexit: clean native exit ===\n";
      ssize_t unused = ::write(fd, msg, sizeof(msg) - 1);
      (void)unused;
      ::fsync(fd);
    }
  });
  // Performance summary every 10 s (was: 1 s heartbeat + forced flush,
  // which kept the storage busy for the whole session). FPS comes from
  // the same present counter the overlay reads; no FlushLogging here,
  // the log_flush_interval cvar batches the writes.
  std::thread([]() {
    auto* counter = static_cast<std::atomic<unsigned long long>*>(
        dlsym(RTLD_DEFAULT, "nacho_present_count"));
    auto* generated = static_cast<std::atomic<unsigned long long>*>(
        dlsym(RTLD_DEFAULT, "nacho_generated_count"));
    unsigned long long last_frames =
        counter ? counter->load(std::memory_order_relaxed) : 0;
    unsigned long long last_generated =
        generated ? generated->load(std::memory_order_relaxed) : 0;
    for (int i = 1;; ++i) {
      std::this_thread::sleep_for(std::chrono::seconds(10));
      long rss_kb = -1;
      long threads = -1;
      if (FILE* f = std::fopen("/proc/self/status", "r")) {
        char line[256];
        while (std::fgets(line, sizeof(line), f)) {
          std::sscanf(line, "VmRSS: %ld kB", &rss_kb);
          std::sscanf(line, "Threads: %ld", &threads);
        }
        std::fclose(f);
      }
      // Process CPU time (user+sys) delta over the window: >100% means
      // multiple cores busy; low CPU + low FPS points at GPU/sync waits.
      static double last_cpu_s = -1.0;
      double cpu_pct = -1.0;
      {
        struct rusage ru {};
        if (getrusage(RUSAGE_SELF, &ru) == 0) {
          const double cpu_s =
              ru.ru_utime.tv_sec + ru.ru_utime.tv_usec / 1e6 +
              ru.ru_stime.tv_sec + ru.ru_stime.tv_usec / 1e6;
          if (last_cpu_s >= 0.0) cpu_pct = (cpu_s - last_cpu_s) * 10.0;
          last_cpu_s = cpu_s;
        }
      }
      bool counter_just_found = false;
      if (!counter) {
        counter = static_cast<std::atomic<unsigned long long>*>(
            dlsym(RTLD_DEFAULT, "nacho_present_count"));
        counter_just_found = counter != nullptr;
        last_frames =
            counter ? counter->load(std::memory_order_relaxed) : 0;
      }
      double fps = -1.0;
      double gen_fps = 0.0;
      if (counter && !counter_just_found) {
        const unsigned long long frames =
            counter->load(std::memory_order_relaxed);
        const unsigned long long gen_frames =
            generated ? generated->load(std::memory_order_relaxed)
                      : last_generated;
        gen_fps = static_cast<double>(gen_frames - last_generated) / 10.0;
        // fps_avg is REAL guest frames; generated duplicates are apart.
        fps = static_cast<double>((frames - last_frames) -
                                  (gen_frames - last_generated)) /
              10.0;
        last_frames = frames;
        last_generated = gen_frames;
      }
      REXLOG_INFO(
          "nacho perf t={}s fps_avg={:.1f} gen_fps={:.1f} cpu={:.0f}% "
          "threads={} rss={}MB",
          i * 10, fps, gen_fps, cpu_pct, threads, rss_kb / 1024);
    }
  }).detach();
}

// ApplicationInfo.nativeLibraryDir without JNI: the load path of this library.
std::string QueryNativeLibraryDir() {
  Dl_info info{};
  if (dladdr(reinterpret_cast<void*>(&QueryNativeLibraryDir), &info) &&
      info.dli_fname) {
    std::string path(info.dli_fname);
    const size_t slash = path.find_last_of('/');
    if (slash != std::string::npos) {
      return path.substr(0, slash);
    }
  }
  return {};
}

JavaVM* QueryJavaVm() {
  auto* env = static_cast<JNIEnv*>(SDL_GetAndroidJNIEnv());
  JavaVM* vm = nullptr;
  if (env && env->GetJavaVM(&vm) == JNI_OK) {
    return vm;
  }
  return nullptr;
}

class DccAndroidApp final : public rex::ReXApp {
 public:
  using rex::ReXApp::ReXApp;

  static std::unique_ptr<rex::ui::WindowedApp> Create(
      rex::ui::WindowedAppContext& app_context) {
    return std::unique_ptr<DccAndroidApp>(
        new DccAndroidApp(app_context, "dcc", PPCImageConfig));
  }

  void OnPreSetup(rex::RuntimeConfig& config) override {
    // The SDK default is headless. The Xenos plugin ships next to libmain.so.
    config.gpu_plugin = "xenos";
  }

  void OnConfigurePaths(rex::PathConfig& paths) override {
    const std::string game_data = GetGameDataPath();
    if (!game_data.empty()) {
      paths.game_data_root = game_data;
      paths.update_data_root.clear();
      const std::filesystem::path user_root =
          std::filesystem::path(game_data) / "nacho-data";
      paths.user_data_root = user_root;
      paths.cache_root = user_root / "cache";
      paths.metadata_root = user_root / "metadata";
      paths.config_path = user_root / "dcc.toml";
    }
  }
};

int RunAndroidApp(int argc, char** argv) {
  const std::string game_data = GetGameDataPath();
  ALOGI("android_main: enter, game data dir=%s", game_data.c_str());

  const std::string lib_dir = QueryNativeLibraryDir();
  JavaVM* java_vm = QueryJavaVm();
  if (!java_vm) {
    ALOGE("android_main: JavaVM unavailable");
    return EXIT_FAILURE;
  }

  SDL_SetHint(SDL_HINT_ORIENTATIONS, "LandscapeLeft LandscapeRight");
  rex::SetAndroidApplicationContext(java_vm, SDL_GetAndroidActivity(),
                                    lib_dir.c_str());

  auto remaining = rex::cvar::Init(argc, argv);
  (void)remaining;
  rex::cvar::ApplyEnvironment();

  // Keep a log next to the game so a phone-only test can still be debugged.
  // Archive the previous run's log first so each launch starts a fresh
  // nacho-log.txt instead of appending to (and rotating) the old one.
  if (!game_data.empty()) {
    namespace fs = std::filesystem;
    std::error_code ec;
    const fs::path log_file = fs::path(game_data) / "nacho-log.txt";
    const fs::path prev_file = fs::path(game_data) / "nacho-log-prev.txt";
    fs::remove(prev_file, ec);
    ec.clear();
    fs::rename(log_file, prev_file, ec);
    for (int i = 1; i <= 9; ++i) {
      ec.clear();
      fs::remove(fs::path(game_data) / ("nacho-log." + std::to_string(i)), ec);
    }
    const std::string log_path = log_file.string();
    if (FILE* probe = std::fopen(log_path.c_str(), "a")) {
      std::fclose(probe);
      rex::cvar::SetFlagByName("log_file", log_path);
    }
  }
  // Runtime logging stays at info: debug logs one PRESENT line per frame
  // (4.915 lines in a 2-minute session) plus per-draw GPU chatter, all
  // written to /sdcard while playing - measurable CPU/IO and heat on the
  // phone. Errors/warnings and the 10 s perf summary still land in the
  // log. For a bring-up session, drop an empty "nacho-debug-log" file in
  // the game folder to get the old debug verbosity back for that launch.
  const bool debug_log =
      !game_data.empty() &&
      std::filesystem::exists(std::filesystem::path(game_data) /
                              "nacho-debug-log");
  rex::cvar::SetFlagByName("log_level", debug_log ? "debug" : "info");
  rex::cvar::SetFlagByName("log_flush_interval", debug_log ? "1" : "5");
  rex::cvar::SetFlagByName("log_max_file_size_mb", "5");
  // Persistent shader storage + async pipeline creation are SDK defaults;
  // pin them so a stray dcc.toml cannot turn the caches off. The shader
  // storage lives under cache_root (nacho-data/cache), and the Vulkan
  // driver pipeline cache blob is persisted next to it by the
  // NACHO_VK_PIPELINE_CACHE patch in tools/patch_rexglue.py.
  rex::cvar::SetFlagByName("store_shaders", "true");
  rex::cvar::SetFlagByName("async_shader_compilation", "true");
  // Bring-up: the guest currently dereferences a null object at +0x4 during
  // loading. Mapping the first 64 KiB as readable/writable zeroes lets that
  // read complete instead of fault-looping on the loading frame; the
  // NACHO_UNREGISTERED log still identifies the skipped function/caller that
  // produced the null pointer so this can be removed once that is fixed.
  // Perf note (run #41 session): zero NACHO_UNREGISTERED/NACHO_NULL_FAULT
  // hits in menu + USA track, and the mapping itself costs nothing per
  // frame - but Japan/Europe content is untested, so it stays until those
  // tracks also run clean. Same for the unregistered-function trap and
  // the null-fault recovery: both only execute on a fault/unregistered
  // call, so their steady-state cost is zero.
  rex::cvar::SetFlagByName("protect_zero", "false");
  // Launcher options: FPS cap + frame generation go to the presenter
  // pacing globals; resolution is the SDK's integer draw scale (the
  // guest renders 1280x720, so 1=720p, 2=2560x1440, 3=3840x2160; the
  // SDK has no fractional/downscale option). Present mode: forbid
  // IMMEDIATE (tearing + spin), keep MAILBOX under the pacing cap.
  const NachoOptions options = ReadNachoOptions(game_data);
  ApplyPacingOptions(options);
  const std::string driver_status = PrepareVulkanDriver(game_data, options);
  rex::cvar::SetFlagByName("resolution_scale",
                           std::to_string(options.resolution_scale));
  rex::cvar::SetFlagByName("vulkan_allow_present_mode_immediate", "false");
  rex::cvar::SetFlagByName("vsync", "true");
  // Performance toggles. NOTE the readback trap in this SDK: the Vulkan
  // override (vulkan_readback_memexport=false) only applies when it is
  // NON-default, so by default the generic readback_memexport=true wins
  // and every memexport forces a mid-frame GPU->CPU sync. Setting the
  // generic flag is the only reliable off switch.
  rex::cvar::SetFlagByName("readback_memexport",
                           options.memexport_readback ? "true" : "false");
  rex::cvar::SetFlagByName("occlusion_query_enable",
                           options.occlusion_query ? "true" : "false");
  rex::cvar::SetFlagByName("anisotropic_override",
                           options.anisotropic ? "3" : "0");
  rex::cvar::SetFlagByName("vulkan_log_debug_messages", "false");
  rex::cvar::SetFlagByName("vulkan_submit_on_primary_buffer_end",
                           options.submit_each_buffer ? "true" : "false");
  if (options.video_mode == 540) {
    rex::cvar::SetFlagByName("video_mode_width", "960");
    rex::cvar::SetFlagByName("video_mode_height", "540");
  }

  rex::InitLoggingEarly();

  REXLOG_INFO("android_main: app={} lib_dir={} protect_zero={}", kAppIdentifier, lib_dir,
              rex::cvar::GetFlagByName("protect_zero"));
  REXLOG_INFO("android_main: game data dir={}", game_data);
  REXLOG_INFO(
      "nacho options fps_cap={} resolution_scale={} frame_gen={} "
      "memexport_readback={} occlusion_query={} anisotropic={} video_mode={} submit_each_buffer={}",
      options.fps_cap, options.resolution_scale, options.frame_gen,
      options.memexport_readback, options.occlusion_query, options.anisotropic,
      options.video_mode, options.submit_each_buffer);
  REXLOG_INFO("NACHO_DRIVER: option={} {}", options.vulkan_driver,
              driver_status);

  if (game_data.empty()) {
    REXLOG_ERROR("android_main: no game data directory");
  } else {
    std::error_code ec;
    const auto xex = std::filesystem::path(game_data) / "default.xex";
    const auto size = std::filesystem::file_size(xex, ec);
    if (ec) {
      REXLOG_ERROR("android_main: default.xex missing in {}", game_data);
    } else {
      REXLOG_INFO("android_main: default.xex found ({} bytes)", size);
    }
  }
  rex::FlushLogging();

  InstallLateDiagnostics();
  if (!rex::InitializeAndroidSystemForApplicationContext()) {
    REXLOG_ERROR("android_main: InitializeAndroidSystemForApplicationContext failed");
    return EXIT_FAILURE;
  }

  int result = EXIT_FAILURE;
  {
    rex::ui::SDLWindowedAppContext app_context;
    if (!app_context.Initialize()) {
      REXLOG_ERROR("android_main: SDLWindowedAppContext::Initialize failed: {}",
                   SDL_GetError());
      return EXIT_FAILURE;
    }

    const auto creator = rex::ui::WindowedApp::GetCreator(kAppIdentifier);
    if (!creator) {
      REXLOG_ERROR("android_main: app '{}' is not registered", kAppIdentifier);
      return EXIT_FAILURE;
    }

    std::unique_ptr<rex::ui::WindowedApp> app = creator(app_context);
    if (!app->OnInitialize()) {
      REXLOG_ERROR("android_main: OnInitialize failed");
      return EXIT_FAILURE;
    }

    result = app_context.RunMainMessageLoop();
    app->InvokeOnDestroy();
  }

  rex::ShutdownAndroidSystem();
  REXLOG_INFO("android_main: exiting with code {}", result);
  rex::FlushLogging();
  return result;
}

}  // namespace

// Called from GameActivity.onCreate() before SDL starts the native thread.
extern "C" JNIEXPORT void JNICALL
Java_com_nacho_recomp_GameActivity_nativeSetPaths(JNIEnv* env, jclass,
                                                  jstring game_dir) {
  std::string value;
  if (game_dir) {
    const char* utf = env->GetStringUTFChars(game_dir, nullptr);
    if (utf) {
      value = utf;
      env->ReleaseStringUTFChars(game_dir, utf);
    }
  }
  if (!value.empty()) {
    std::snprintf(g_crash_path, sizeof(g_crash_path), "%s/nacho-crash.txt",
                  value.c_str());
    const int fd = ::open(g_crash_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd >= 0) {
      g_crash_fd.store(fd);
    }
  }
  ALOGI("nativeSetPaths: %s", value.c_str());
  SetHostPaths(std::move(value));
}

// Frames presented so far, for the FPS overlay in GameActivity. The counter
// lives in librexruntime (added by tools/patch_rexglue.py); resolved with
// dlsym so a missing symbol degrades to -1 instead of failing to link/load.
extern "C" JNIEXPORT jlong JNICALL
Java_com_nacho_recomp_GameActivity_nativePresentCount(JNIEnv*, jclass) {
  static auto* counter = static_cast<std::atomic<unsigned long long>*>(
      dlsym(RTLD_DEFAULT, "nacho_present_count"));
  if (!counter) {
    return -1;
  }
  return static_cast<jlong>(counter->load(std::memory_order_relaxed));
}

REX_DEFINE_APP(dcc, DccAndroidApp::Create);

int main(int argc, char* argv[]) {
  return RunAndroidApp(argc, argv);
}

// Runs as soon as libmain.so is loaded, before any native call from Java.
extern "C" JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM*, void*) {
  InstallCrashHandler();
  return JNI_VERSION_1_6;
}

#endif  // REX_PLATFORM_ANDROID
