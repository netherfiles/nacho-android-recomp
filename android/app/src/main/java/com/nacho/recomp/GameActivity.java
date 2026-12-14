package com.nacho.recomp;

import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ActivityInfo;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.PowerManager;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.TextView;

import org.libsdl.app.SDLActivity;

/** SDL3 host activity. SDL owns the surface and calls SDL_main in libmain.so. */
public final class GameActivity extends SDLActivity {
    static {
        System.loadLibrary("rexruntime");
        System.loadLibrary("main");
    }

    private final Handler overlayHandler = new Handler(Looper.getMainLooper());
    private TextView overlay;
    private long lastPresentCount = -1;
    private long lastOverlayMs;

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
            installOverlay();
        } catch (Throwable error) {
            Diag.logThrowable("GameActivity.onCreate", error);
            showError(error);
        }
    }

    /**
     * Monitoring panel (top-left): FPS from frames actually presented by the
     * native presenter, battery temperature, and the device thermal status.
     * Android does not expose GPU temperature to regular apps, so the thermal
     * status is the honest proxy for SoC/GPU heat.
     */
    private void installOverlay() {
        overlay = new TextView(this);
        overlay.setTextColor(Color.WHITE);
        overlay.setTextSize(13);
        overlay.setTypeface(Typeface.MONOSPACE);
        overlay.setBackgroundColor(0x66000000);
        overlay.setPadding(16, 8, 16, 8);
        overlay.setText("FPS --");
        FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.START);
        params.setMargins(12, 12, 0, 0);
        addContentView(overlay, params);
        lastOverlayMs = SystemClock.elapsedRealtime();
        overlayHandler.postDelayed(this::updateOverlay, 500);
    }

    private void updateOverlay() {
        try {
            long now = SystemClock.elapsedRealtime();
            long count = -1;
            try {
                count = nativePresentCount();
            } catch (Throwable ignored) {
                // Counter symbol missing: FPS stays unavailable.
            }
            String fps = "--";
            if (count >= 0 && lastPresentCount >= 0 && now > lastOverlayMs) {
                double value = (count - lastPresentCount) * 1000.0 / (now - lastOverlayMs);
                fps = String.format(java.util.Locale.US, "%.0f", value);
            }
            if (count >= 0) {
                lastPresentCount = count;
            }
            lastOverlayMs = now;

            String battery = "--";
            Intent batt = registerReceiver(null,
                    new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            if (batt != null) {
                int temp = batt.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, -1);
                int level = batt.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
                int scale = batt.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
                if (temp >= 0) {
                    battery = String.format(java.util.Locale.US, "%.1f\u00B0C", temp / 10.0);
                }
                if (level >= 0 && scale > 0) {
                    battery += " " + (level * 100 / scale) + "%";
                }
            }

            String thermal = "--";
            PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
            if (pm != null) {
                thermal = thermalLabel(pm.getCurrentThermalStatus());
            }

            overlay.setText("FPS " + fps + "  Bat " + battery + "  T\u00E9rmico " + thermal);
        } catch (Throwable error) {
            Diag.logThrowable("overlay", error);
        }
        overlayHandler.postDelayed(this::updateOverlay, 500);
    }

    private static String thermalLabel(int status) {
        switch (status) {
            case PowerManager.THERMAL_STATUS_NONE: return "ok";
            case PowerManager.THERMAL_STATUS_LIGHT: return "leve";
            case PowerManager.THERMAL_STATUS_MODERATE: return "moderado";
            case PowerManager.THERMAL_STATUS_SEVERE: return "severo";
            case PowerManager.THERMAL_STATUS_CRITICAL: return "cr\u00EDtico";
            case PowerManager.THERMAL_STATUS_EMERGENCY: return "emerg\u00EAncia";
            case PowerManager.THERMAL_STATUS_SHUTDOWN: return "desligando";
            default: return String.valueOf(status);
        }
    }

    @Override
    protected void onDestroy() {
        overlayHandler.removeCallbacksAndMessages(null);
        super.onDestroy();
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

    private static native long nativePresentCount();
}
