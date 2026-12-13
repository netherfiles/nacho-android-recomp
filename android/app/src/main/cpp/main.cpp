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
#include <jni.h>

#include <cstdlib>
#include <filesystem>
#include <memory>
#include <mutex>
#include <string>
#include <utility>

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/main_android.h>
#include <rex/platform.h>
#include <rex/rex_app.h>
#include <rex/ui/windowed_app.h>
#include <rex/ui/windowed_app_context_sdl.h>

#include "dcc_init.h"

#if REX_PLATFORM_ANDROID

namespace {

constexpr char kAppIdentifier[] = "dcc";

#define ALOGE(...) __android_log_print(ANDROID_LOG_ERROR, "nacho", __VA_ARGS__)

// Written by Java before the SDL thread starts, read on the SDL thread.
std::mutex g_paths_mutex;
std::string g_game_data_path;

void SetHostPaths(std::string game_data) {
  std::lock_guard lock(g_paths_mutex);
  g_game_data_path = std::move(game_data);
}

std::string GetGameDataPath() {
  std::lock_guard lock(g_paths_mutex);
  return g_game_data_path;
}

// ApplicationInfo.nativeLibraryDir without JNI: the load path of this library.
std::string QueryNativeLibraryDir() {
  Dl_info info{};
  if (dladdr(reinterpret_cast<void*>(&QueryNativeLibraryDir), &info) && info.dli_fname) {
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
  const std::string lib_dir = QueryNativeLibraryDir();
  JavaVM* java_vm = QueryJavaVm();
  if (!java_vm) {
    ALOGE("JavaVM unavailable");
    return EXIT_FAILURE;
  }

  SDL_SetHint(SDL_HINT_ORIENTATIONS, "LandscapeLeft LandscapeRight");
  rex::SetAndroidApplicationContext(java_vm, SDL_GetAndroidActivity(), lib_dir.c_str());

  auto remaining = rex::cvar::Init(argc, argv);
  (void)remaining;
  rex::cvar::ApplyEnvironment();
  rex::InitLoggingEarly();

  const std::string game_data = GetGameDataPath();
  REXLOG_INFO("android_main: app={} lib_dir={}", kAppIdentifier, lib_dir);
  REXLOG_INFO("android_main: game data dir={}", game_data);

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

  if (!rex::InitializeAndroidSystemForApplicationContext()) {
    return EXIT_FAILURE;
  }

  int result = EXIT_FAILURE;
  {
    rex::ui::SDLWindowedAppContext app_context;
    if (!app_context.Initialize()) {
      REXLOG_ERROR("android_main: SDLWindowedAppContext::Initialize failed: {}", SDL_GetError());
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
Java_com_nacho_recomp_GameActivity_nativeSetPaths(JNIEnv* env, jclass, jstring game_dir) {
  std::string value;
  if (game_dir) {
    const char* utf = env->GetStringUTFChars(game_dir, nullptr);
    if (utf) {
      value = utf;
      env->ReleaseStringUTFChars(game_dir, utf);
    }
  }
  SetHostPaths(std::move(value));
}

REX_DEFINE_APP(dcc, DccAndroidApp::Create);

int main(int argc, char* argv[]) {
  return RunAndroidApp(argc, argv);
}

#endif  // REX_PLATFORM_ANDROID
