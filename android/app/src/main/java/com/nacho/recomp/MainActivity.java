package com.nacho.recomp;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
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
 * Themed after the bundled background art (assets/launcher_bg.jpg,
 * fullscreen center-crop): deep blue/purple arena, cyan neon trim and
 * Doritos red accents. The options panel sits as a translucent bar along
 * the bottom so the artwork's central logo stays visible. Landscape
 * fullscreen; on the S24 FE that is 2340x1080 (19.5:9).
 *
 * Options are persisted in SharedPreferences and mirrored to
 * /sdcard/Doritos/nacho-options.txt, which main.cpp reads at startup.
 */
public final class MainActivity extends Activity {
    /** This is where the game files go. */
    static final String GAME_DIR = "/sdcard/Doritos";
    /** Expected size of data.pak in bytes. */
    static final long EXPECTED_DATA_PAK_SIZE = 55672832L;

    // Palette sampled from the background art.
    private static final int ARENA_DEEP = 0xFF0B1030;   // deep blue-purple sky
    private static final int ARENA_PANEL = 0xD91A1E4E;  // translucent panel
    private static final int NEON_CYAN = 0xFF22D3EE;    // neon trim
    private static final int DORITOS_RED = 0xFFE63312;  // play-button accent
    private static final int DORITOS_RED_DARK = 0xFFB81F0A;
    private static final int TEXT_MAIN = 0xFFF4F7FF;
    private static final int TEXT_DIM = 0xFFB9C6E8;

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
        frame.setBackgroundColor(ARENA_DEEP);
        ImageView background = backgroundImage();
        if (background != null) {
            frame.addView(background, new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT));
        }
        // Soft vignette so the panel and text stay readable over the art.
        View scrim = new View(this);
        GradientDrawable scrimGradient = new GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                new int[] {0x330B1030, 0x000B1030, 0xB30B1030});
        scrim.setBackground(scrimGradient);
        frame.addView(scrim, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));

        // Small neon tag in the corner; the artwork carries the big logo.
        TextView tag = label("RECOMP  •  ANDROID ARM64", 12);
        tag.setTextColor(NEON_CYAN);
        tag.setTypeface(Typeface.DEFAULT_BOLD);
        tag.setLetterSpacing(0.18f);
        tag.setShadowLayer(6f, 0f, 2f, 0xCC000000);
        FrameLayout.LayoutParams tagParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.TOP | Gravity.START);
        tagParams.setMargins(dp(20), dp(14), 0, 0);
        frame.addView(tag, tagParams);

        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        fpsSpinner = optionSpinner(FPS_LABELS,
                indexOf(FPS_CAPS, prefs.getInt("fps_cap", 60)));
        resSpinner = optionSpinner(RES_LABELS,
                indexOf(RES_SCALES, prefs.getInt("resolution_scale", 1)));
        frameGenSpinner = optionSpinner(FRAME_GEN_LABELS,
                indexOf(FRAME_GENS, prefs.getInt("frame_gen", 1)));

        status = label("", 12);
        status.setTextColor(TEXT_DIM);
        status.setLineSpacing(0f, 1.15f);

        Button perm = new Button(this);
        perm.setText("Dar acesso aos arquivos");
        perm.setTextColor(NEON_CYAN);
        perm.setTextSize(13);
        perm.setAllCaps(false);
        perm.setBackground(roundedStroke(0x3322D3EE, NEON_CYAN, dp(10)));
        perm.setPadding(dp(16), dp(8), dp(16), dp(8));
        perm.setOnClickListener(v -> askAllFiles());

        Button play = new Button(this);
        play.setText("▶  JOGAR");
        play.setTextColor(Color.WHITE);
        play.setTextSize(22);
        play.setTypeface(Typeface.DEFAULT_BOLD);
        play.setLetterSpacing(0.08f);
        GradientDrawable playBg = new GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                new int[] {DORITOS_RED, DORITOS_RED_DARK});
        playBg.setCornerRadius(dp(14));
        playBg.setStroke(dp(2), 0xFFFFD23F);
        play.setBackground(playBg);
        play.setPadding(dp(36), dp(14), dp(36), dp(14));
        play.setOnClickListener(v -> startGame());

        // Options column (middle).
        LinearLayout options = new LinearLayout(this);
        options.setOrientation(LinearLayout.VERTICAL);
        options.addView(optionRow("Limite de FPS", fpsSpinner));
        options.addView(optionRow("Resolucao interna", resSpinner));
        options.addView(optionRow("Gerador de quadros", frameGenSpinner));

        // Buttons column (right).
        LinearLayout buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.VERTICAL);
        buttons.setGravity(Gravity.CENTER);
        buttons.addView(play);
        LinearLayout.LayoutParams permParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        permParams.topMargin = dp(10);
        buttons.addView(perm, permParams);

        // Status column (left, scrollable for the library report).
        ScrollView statusScroll = new ScrollView(this);
        statusScroll.addView(status);

        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.HORIZONTAL);
        panel.setGravity(Gravity.CENTER_VERTICAL);
        panel.setPadding(dp(20), dp(14), dp(20), dp(14));
        GradientDrawable panelBg = new GradientDrawable(
                GradientDrawable.Orientation.LEFT_RIGHT,
                new int[] {0xE6121642, ARENA_PANEL, 0xE62A1450});
        panelBg.setCornerRadii(new float[] {
                dp(18), dp(18), dp(18), dp(18), 0, 0, 0, 0});
        panelBg.setStroke(dp(1), 0x8022D3EE);
        panel.setBackground(panelBg);
        panel.addView(statusScroll, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.15f));
        LinearLayout.LayoutParams optionsParams = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.5f);
        optionsParams.setMargins(dp(18), 0, dp(18), 0);
        panel.addView(options, optionsParams);
        panel.addView(buttons, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));

        FrameLayout.LayoutParams panelParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM);
        frame.addView(panel, panelParams);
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

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable roundedStroke(int fill, int stroke, int radius) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(fill);
        drawable.setCornerRadius(radius);
        drawable.setStroke(dp(1), stroke);
        return drawable;
    }

    private TextView label(String text, float size) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(TEXT_MAIN);
        return view;
    }

    private Spinner optionSpinner(String[] labels, int selection) {
        Spinner spinner = new Spinner(this);
        ArrayAdapter<String> adapter = new ArrayAdapter<String>(
                this, android.R.layout.simple_spinner_item, labels) {
            @Override
            public View getView(int position, View convertView, ViewGroup parent) {
                TextView view = (TextView) super.getView(position, convertView, parent);
                view.setTextColor(TEXT_MAIN);
                view.setTextSize(14);
                view.setPadding(dp(12), dp(8), dp(12), dp(8));
                return view;
            }

            @Override
            public View getDropDownView(int position, View convertView, ViewGroup parent) {
                TextView view = (TextView) super.getDropDownView(position, convertView, parent);
                view.setTextColor(TEXT_MAIN);
                view.setBackgroundColor(0xFF1A1E4E);
                view.setPadding(dp(14), dp(12), dp(14), dp(12));
                return view;
            }
        };
        adapter.setDropDownViewResource(
                android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
        spinner.setSelection(selection);
        spinner.setBackground(roundedStroke(0xCC0B1030, 0x9922D3EE, dp(10)));
        spinner.setPopupBackgroundDrawable(roundedStroke(0xFF1A1E4E, NEON_CYAN, dp(10)));
        return spinner;
    }

    private View optionRow(String name, Spinner spinner) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(4), 0, dp(4));
        TextView text = label(name, 14);
        text.setTextColor(TEXT_DIM);
        row.addView(text, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        row.addView(spinner, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.5f));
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

    private static byte[] readAll(InputStream in) throws IOException {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buffer = new byte[16384];
        int read;
        while ((read = in.read(buffer)) != -1) {
            out.write(buffer, 0, read);
        }
        return out.toByteArray();
    }

    /**
     * Fullscreen background, center-crop. Looks for assets/launcher_bg.b64
     * (base64 JPEG, the bundled art), then assets/launcher_bg.jpg
     * or .png first, then a drawable named launcher_bg. Returns null (dark
     * placeholder color) when no artwork is bundled.
     */
    private ImageView backgroundImage() {
        Bitmap bitmap = null;
        // Bundled art ships base64-encoded (the publish path is text-only).
        try (InputStream in = getAssets().open("launcher_bg.b64")) {
            byte[] encoded = readAll(in);
            byte[] jpeg = android.util.Base64.decode(encoded, android.util.Base64.DEFAULT);
            bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length);
        } catch (IOException | IllegalArgumentException ignored) {
            // Not bundled; fall through to plain image assets.
        }
        for (String asset : new String[] {"launcher_bg.jpg", "launcher_bg.png"}) {
            if (bitmap != null) {
                break;
            }
            try (InputStream in = getAssets().open(asset)) {
                bitmap = BitmapFactory.decodeStream(in);
            } catch (IOException ignored) {
                // Not bundled; try the next candidate.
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
