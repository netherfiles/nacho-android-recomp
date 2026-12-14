package com.nacho.recomp;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.io.InputStream;

/**
 * Launcher: game-file status, performance options and start button.
 *
 * Background image slot (fullscreen, center-crop): drop the artwork as
 * assets/launcher_bg.jpg (or .png) in the APK, or as a drawable named
 * launcher_bg. Until then a dark placeholder is shown. The layout is
 * landscape fullscreen; on the S24 FE that is 2340x1080 (19.5:9), so
 * artwork at 2340x1080 (or any 19.5:9, e.g. 1950x900) covers the whole
 * screen with no crop; other aspect ratios are center-cropped.
 *
 * Options are persisted in SharedPreferences and mirrored to
 * /sdcard/Doritos/nacho-options.txt, which main.cpp reads at startup.
 */
public final class MainActivity extends Activity {
    /** This is where the game files go. */
    static final String GAME_DIR = "/sdcard/Doritos";
    /** Expected size of data.pak in bytes. */
    static final long EXPECTED_DATA_PAK_SIZE = 55672832L;

    private static final String PREFS = "nacho_options";
    private static final int[] FPS_CAPS = {30, 60, 90, 120, 0};
    private static final String[] FPS_LABELS =
            {"30 FPS", "60 FPS (recomendado)", "90 FPS", "120 FPS", "Ilimitado"};
    private static final int[] RES_SCALES = {1, 2, 3};
    private static final String[] RES_LABELS = {
            "1280x720 (padrao)", "2560x1440 (pesado)", "3840x2160 (muito pesado)"};
    private static final int[] FRAME_GENS = {1, 2};
    private static final String[] FRAME_GEN_LABELS =
            {"Desligado", "2x (experimental)"};

    private TextView status;
    private Spinner fpsSpinner;
    private Spinner resSpinner;
    private Spinner frameGenSpinner;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Diag.log("MainActivity.onCreate enter, sdk=" + Build.VERSION.SDK_INT);

        Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
            Diag.logThrowable("uncaught in " + thread.getName(), error);
            if (previous != null) {
                previous.uncaughtException(thread, error);
            }
        });

        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(0xFF101014);
        ImageView background = backgroundImage();
        if (background != null) {
            frame.addView(background, new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT));
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setPadding(48, 32, 48, 32);
        // Translucent panel so the background art stays visible around it.
        root.setBackgroundColor(0xB3101014);

        TextView title = label("Doritos Crash Course", 24);
        title.setGravity(Gravity.CENTER);

        status = label("", 14);
        status.setPadding(0, 16, 0, 16);

        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        fpsSpinner = optionSpinner(FPS_LABELS,
                indexOf(FPS_CAPS, prefs.getInt("fps_cap", 60)));
        resSpinner = optionSpinner(RES_LABELS,
                indexOf(RES_SCALES, prefs.getInt("resolution_scale", 1)));
        frameGenSpinner = optionSpinner(FRAME_GEN_LABELS,
                indexOf(FRAME_GENS, prefs.getInt("frame_gen", 1)));

        Button perm = new Button(this);
        perm.setText("Dar acesso aos arquivos");
        perm.setOnClickListener(v -> askAllFiles());

        Button play = new Button(this);
        play.setText("Jogar");
        play.setTextSize(20);
        play.setOnClickListener(v -> startGame());

        root.addView(title);
        root.addView(status);
        root.addView(optionRow("Limite de FPS", fpsSpinner));
        root.addView(optionRow("Resolucao interna", resSpinner));
        root.addView(optionRow("Gerador de quadros", frameGenSpinner));
        root.addView(perm);
        root.addView(play);

        ScrollView scroll = new ScrollView(this);
        scroll.addView(root);
        FrameLayout.LayoutParams scrollParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.MATCH_PARENT, Gravity.CENTER);
        frame.addView(scroll, scrollParams);
        setContentView(frame);

        refresh();
        Diag.log("MainActivity.onCreate done");
    }

    @Override
    protected void onResume() {
        super.onResume();
        refresh();
    }

    @Override
    protected void onPause() {
        saveOptions();
        super.onPause();
    }

    private TextView label(String text, float size) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(Color.WHITE);
        return view;
    }

    private Spinner optionSpinner(String[] labels, int selection) {
        Spinner spinner = new Spinner(this);
        ArrayAdapter<String> adapter = new ArrayAdapter<>(
                this, android.R.layout.simple_spinner_item, labels);
        adapter.setDropDownViewResource(
                android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
        spinner.setSelection(selection);
        return spinner;
    }

    private View optionRow(String name, Spinner spinner) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, 6, 0, 6);
        TextView text = label(name, 15);
        row.addView(text, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        row.addView(spinner, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.4f));
        return row;
    }

    private static int indexOf(int[] values, int wanted) {
        for (int i = 0; i < values.length; i++) {
            if (values[i] == wanted) {
                return i;
            }
        }
        return 0;
    }

    /**
     * Fullscreen background, center-crop. Looks for assets/launcher_bg.jpg
     * or .png first, then a drawable named launcher_bg. Returns null (dark
     * placeholder color) when no artwork is bundled yet.
     */
    private ImageView backgroundImage() {
        Bitmap bitmap = null;
        for (String asset : new String[] {"launcher_bg.jpg", "launcher_bg.png"}) {
            try (InputStream in = getAssets().open(asset)) {
                bitmap = BitmapFactory.decodeStream(in);
            } catch (IOException ignored) {
                // Not bundled yet; try the next candidate.
            }
            if (bitmap != null) {
                break;
            }
        }
        ImageView view = new ImageView(this);
        view.setScaleType(ImageView.ScaleType.CENTER_CROP);
        if (bitmap != null) {
            view.setImageBitmap(bitmap);
            return view;
        }
        int drawable = getResources().getIdentifier(
                "launcher_bg", "drawable", getPackageName());
        if (drawable != 0) {
            view.setImageResource(drawable);
            return view;
        }
        return null;
    }

    /** Persist options to SharedPreferences and to the file native reads. */
    private void saveOptions() {
        if (fpsSpinner == null) {
            return;
        }
        int fpsCap = FPS_CAPS[fpsSpinner.getSelectedItemPosition()];
        int resScale = RES_SCALES[resSpinner.getSelectedItemPosition()];
        int frameGen = FRAME_GENS[frameGenSpinner.getSelectedItemPosition()];
        getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                .putInt("fps_cap", fpsCap)
                .putInt("resolution_scale", resScale)
                .putInt("frame_gen", frameGen)
                .apply();
        try (FileWriter writer = new FileWriter(
                new File(GAME_DIR, "nacho-options.txt"))) {
            writer.write("fps_cap=" + fpsCap + "\n");
            writer.write("resolution_scale=" + resScale + "\n");
            writer.write("frame_gen=" + frameGen + "\n");
        } catch (IOException e) {
            Diag.logThrowable("saveOptions", e);
        }
        Diag.log("options fps_cap=" + fpsCap + " resolution_scale=" + resScale
                + " frame_gen=" + frameGen);
    }

    private boolean hasAllFiles() {
        return Build.VERSION.SDK_INT < 30 || Environment.isExternalStorageManager();
    }

    private void refresh() {
        if (status == null) {
            return;
        }
        File dir = new File(GAME_DIR);
        if (!dir.isDirectory()) {
            //noinspection ResultOfMethodCallIgnored
            dir.mkdirs();
        }
        File xexFile = new File(GAME_DIR, "default.xex");
        File dataPak = new File(GAME_DIR, "data.pak");
        boolean xex = xexFile.isFile();
        boolean dataOk = dataPak.isFile() && dataPak.length() == EXPECTED_DATA_PAK_SIZE;
        String access = hasAllFiles() ? "sim" : "nao";
        String files = xex ? "encontrado" : "NAO ENCONTRADO";
        String pakStatus = !dataPak.isFile() ? "NAO ENCONTRADO"
                : (dataPak.length() == EXPECTED_DATA_PAK_SIZE ? "ok (" + dataPak.length() + " bytes)"
                        : "tamanho errado (" + dataPak.length() + " bytes, esperado " + EXPECTED_DATA_PAK_SIZE + ")");

        StringBuilder warning = new StringBuilder();
        if (!xex) {
            warning.append("AVISO: default.xex nao encontrado em ").append(GAME_DIR).append(".\n");
        }
        if (!dataOk) {
            warning.append("AVISO: data.pak ausente ou com tamanho errado em ").append(GAME_DIR).append(".\n");
        }

        status.setText("Pasta: " + GAME_DIR + "\n"
                + "default.xex: " + files + "\n"
                + "data.pak: " + pakStatus + "\n"
                + "Acesso a arquivos: " + access + "\n\n"
                + (warning.length() > 0 ? warning + "\n" : "")
                + libraryReport() + "\n"
                + "Log: " + GAME_DIR + "/nacho-java.txt");
    }

    /** Tries to load the native libraries and reports the result on screen. */
    private String libraryReport() {
        StringBuilder text = new StringBuilder("Bibliotecas:\n");
        for (String name : new String[] {"c++_shared", "rexruntime", "rexgpu-xenos", "main"}) {
            try {
                System.loadLibrary(name);
                text.append("  ").append(name).append(": ok\n");
            } catch (Throwable error) {
                text.append("  ").append(name).append(": ").append(error).append("\n");
                Diag.logThrowable("load " + name, error);
            }
        }
        return text.toString();
    }

    private void askAllFiles() {
        Diag.log("askAllFiles");
        if (Build.VERSION.SDK_INT < 30) {
            return;
        }
        try {
            Intent intent = new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                    Uri.parse("package:" + getPackageName()));
            startActivity(intent);
        } catch (Exception e) {
            Diag.logThrowable("askAllFiles", e);
            startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
        }
    }

    private void startGame() {
        Diag.log("startGame");
        saveOptions();
        File xexFile = new File(GAME_DIR, "default.xex");
        File dataPak = new File(GAME_DIR, "data.pak");
        if (!xexFile.isFile() || !dataPak.isFile()
                || dataPak.length() != EXPECTED_DATA_PAK_SIZE) {
            Diag.log("startGame blocked: missing game files");
            refresh();
            android.widget.Toast.makeText(this,
                    "Faltam arquivos do jogo em " + GAME_DIR, android.widget.Toast.LENGTH_LONG).show();
            return;
        }
        Intent intent = new Intent(this, GameActivity.class);
        intent.putExtra("game_dir", GAME_DIR);
        startActivity(intent);
    }
}
