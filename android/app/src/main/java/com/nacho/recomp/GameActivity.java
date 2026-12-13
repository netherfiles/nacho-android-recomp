package com.nacho.recomp;

import android.content.pm.ActivityInfo;
import android.net.Uri;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;
import android.view.Gravity;
import android.widget.TextView;

import org.libsdl.app.SDLActivity;

/** SDL3 host activity. SDL owns the surface and calls SDL_main in libmain.so. */
public final class GameActivity extends SDLActivity {
    static {
        System.loadLibrary("rexruntime");
        System.loadLibrary("main");
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        Diag.log("GameActivity.onCreate enter");
        try {
            String gameDir = getIntent().getStringExtra("game_dir");
            if (gameDir == null || gameDir.isEmpty()) {
                gameDir = MainActivity.GAME_DIR;
            }
            Diag.log("GameActivity game_dir=" + gameDir);
            try {
                nativeSetPaths(gameDir);
                Diag.log("GameActivity nativeSetPaths ok");
            } catch (Throwable error) {
                Diag.logThrowable("nativeSetPaths", error);
            }
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
            super.onCreate(savedInstanceState);
            Diag.log("GameActivity.onCreate returned from SDLActivity");
        } catch (Throwable error) {
            Diag.logThrowable("GameActivity.onCreate", error);
            showError(error);
        }
    }

    /** Called from native code to open a content:// URI. */
    public static ParcelFileDescriptor openContentFd(String uri, String mode) {
        try {
            return getContext().getContentResolver()
                    .openFileDescriptor(Uri.parse(uri), mode == null ? "r" : mode);
        } catch (Throwable error) {
            Diag.logThrowable("openContentFd " + uri, error);
            return null;
        }
    }

    private void showError(Throwable error) {
        TextView text = new TextView(this);
        text.setGravity(Gravity.CENTER);
        text.setTextSize(14);
        text.setText("Falha ao iniciar o jogo:\n" + error + "\n\nVeja "
                + MainActivity.GAME_DIR + "/nacho-java.txt");
        text.setPadding(48, 48, 48, 48);
        setContentView(text);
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
