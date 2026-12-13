package com.nacho.recomp;

import android.content.pm.ActivityInfo;
import android.os.Bundle;

import org.libsdl.app.SDLActivity;

/** SDL3 host activity. SDL owns the surface and calls SDL_main in libmain.so. */
public final class GameActivity extends SDLActivity {
    static {
        System.loadLibrary("rexruntime");
        System.loadLibrary("main");
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        String gameDir = getIntent().getStringExtra("game_dir");
        if (gameDir == null || gameDir.isEmpty()) {
            gameDir = MainActivity.GAME_DIR;
        }
        try {
            nativeSetPaths(gameDir);
        } catch (UnsatisfiedLinkError e) {
            // The native side reports the missing path in its own log.
        }
        setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
        super.onCreate(savedInstanceState);
    }

    @Override
    protected String[] getLibraries() {
        return new String[] {"rexruntime", "main"};
    }

    @Override
    protected String getMainSharedObject() {
        return getApplicationInfo().nativeLibraryDir + "/libmain.so";
    }

    @Override
    protected String getMainFunction() {
        return "SDL_main";
    }

    private static native void nativeSetPaths(String gameDir);
}
