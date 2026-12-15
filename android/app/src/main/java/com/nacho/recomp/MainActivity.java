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
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Launcher with swipeable tabs over the bundled background art
 * (assets/launcher_bg.b64, fullscreen center-crop): deep blue/purple
 * arena, cyan neon trim and Doritos red accents. The tab panel sits as a
 * translucent bar along the bottom so the artwork's central logo stays
 * visible. Landscape fullscreen; on the S24 FE that is 2340x1080 (19.5:9).
 *
 * Tabs (swipe sideways with page snap, or tap the tab titles):
 *   Jogar       - game-file status, storage permission, big play button
 *   Graficos    - internal resolution, frame generation
 *   Desempenho  - FPS cap, performance toggles, Vulkan driver (RADV)
 *   Relatorios  - tail of nacho-log.txt (nacho perf lines + recent errors)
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
    private static final String[] TAB_TITLES =
            {"Jogar", "Gráficos", "Desempenho", "Relatórios"};
    private static final int[] FPS_CAPS = {30, 60, 90, 120, 0};
    private static final String[] FPS_LABELS =
            {"30 FPS", "60 FPS (recomendado)", "90 FPS", "120 FPS", "Ilimitado"};
    // Unified internal resolution (Graficos tab): heights below 720 use
    // the guest video mode (kernel clamps to >=640x480, so 854x480 is
    // the floor), above 720 use the SDK integer draw scale.
    private static final int[] RES_HEIGHTS = {480, 540, 720, 1440, 2160};
    private static final String[] RES_LABELS = {
            "854x480 (mais leve)", "960x540 (leve)", "1280x720 (padrão)",
            "2560x1440 (pesado)", "3840x2160 (muito pesado)"};
    private static final int[] FRAME_GENS = {1, 2};
    private static final String[] FRAME_GEN_LABELS =
            {"Desligado", "2x (experimental)"};
    // Performance A/B toggles: 0 = fast path (default), 1 = accurate.
    private static final int[] TOGGLES = {0, 1};
    private static final String[] MEMEXPORT_LABELS =
            {"Desligado (rápido)", "Ligado (preciso)"};
    private static final String[] OCCLUSION_LABELS =
            {"Contagem falsa (rápido)", "Real (preciso)"};
    private static final String[] ANISO_LABELS =
            {"Desligado (rápido)", "8x (nítido)"};
    // Custom Vulkan driver: 0 = system, 1 = RADV Xclipse from
    // /sdcard/Doritos/driver/ (zip or .so dropped there by the user).
    private static final String[] SKIP_INCOMPLETE_LABELS =
            {"Apresentar (suave)", "Pular frame (padrão SDK)"};
    private static final int[] PIPELINE_THREADS = {1, 2, 4};
    private static final String[] PIPELINE_THREADS_LABELS =
            {"1 (leve)", "2 (recomendado)", "4 (compila rápido)"};
    private static final String[] DRIVER_VALUES = {"system", "radv"};
    private static final String[] DRIVER_LABELS =
            {"Sistema (padrão)", "RADV Xclipse (pasta driver)"};
    static final String DRIVER_DIR = GAME_DIR + "/driver";

    private TextView status;
    private TextView reportText;
    private Spinner fpsSpinner;
    private Spinner resSpinner;
    private Spinner frameGenSpinner;
    private Spinner memexportSpinner;
    private Spinner occlusionSpinner;
    private Spinner anisoSpinner;
    private Spinner submitSpinner;
    private Spinner skipIncompleteSpinner;
    private Spinner pipelineThreadsSpinner;
    private Spinner driverSpinner;
    private TextView driverStatus;
    private boolean driverExtracting;
    private PagerScrollView pager;
    private final List<View> pages = new ArrayList<>();
    private final List<TextView> tabViews = new ArrayList<>();
    private int currentPage = 0;

    /**
     * Horizontal pager: one full-width page per tab, snaps to the nearest
     * page on release and to the next/previous page on a fling.
     */
    private final class PagerScrollView extends HorizontalScrollView {
        private boolean flingHandled;

        PagerScrollView() {
            super(MainActivity.this);
            setHorizontalScrollBarEnabled(false);
            setOverScrollMode(View.OVER_SCROLL_NEVER);
            setFillViewport(true);
        }

        @Override
        public void fling(int velocityX) {
            int page = currentPage;
            if (velocityX > 700) {
                page++;
            } else if (velocityX < -700) {
                page--;
            }
            flingHandled = true;
            goToPage(page, true);
        }

        @Override
        public boolean onTouchEvent(MotionEvent event) {
            if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
                flingHandled = false;
            }
            boolean handled = super.onTouchEvent(event);
            int action = event.getActionMasked();
            if ((action == MotionEvent.ACTION_UP
                    || action == MotionEvent.ACTION_CANCEL) && !flingHandled) {
                int width = getWidth();
                if (width > 0) {
                    goToPage(Math.round((float) getScrollX() / width), true);
                }
            }
            return handled;
        }

        @Override
        protected void onScrollChanged(int l, int t, int oldl, int oldt) {
            super.onScrollChanged(l, t, oldl, oldt);
            int width = getWidth();
            if (width > 0) {
                updateTabIndicator(Math.round((float) l / width));
            }
        }
    }

    private void goToPage(int page, boolean smooth) {
        page = Math.max(0, Math.min(TAB_TITLES.length - 1, page));
        currentPage = page;
        updateTabIndicator(page);
        if (pager != null && pager.getWidth() > 0) {
            int x = page * pager.getWidth();
            if (smooth) {
                pager.smoothScrollTo(x, 0);
            } else {
                pager.scrollTo(x, 0);
            }
        }
        if (page == TAB_TITLES.length - 1) {
            refreshReports();
        }
    }

    private void updateTabIndicator(int active) {
        for (int i = 0; i < tabViews.size(); i++) {
            TextView tab = tabViews.get(i);
            boolean selected = i == active;
            tab.setTextColor(selected ? NEON_CYAN : TEXT_DIM);
            tab.setTypeface(selected ? Typeface.DEFAULT_BOLD : Typeface.DEFAULT);
            tab.setBackground(selected
                    ? roundedStroke(0x3322D3EE, NEON_CYAN, dp(10))
                    : roundedStroke(0x00000000, 0x00000000, dp(10)));
        }
    }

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
        // Migrate old prefs: resolution_scale>1 wins, else video_mode.
        int migratedHeight = prefs.getInt("resolution_height", 0);
        if (migratedHeight == 0) {
            int oldScale = prefs.getInt("resolution_scale", 1);
            migratedHeight = oldScale > 1 ? oldScale * 720
                    : prefs.getInt("video_mode", 720);
        }
        resSpinner = optionSpinner(RES_LABELS,
                indexOf(RES_HEIGHTS, migratedHeight));
        frameGenSpinner = optionSpinner(FRAME_GEN_LABELS,
                indexOf(FRAME_GENS, prefs.getInt("frame_gen", 1)));
        memexportSpinner = optionSpinner(MEMEXPORT_LABELS,
                indexOf(TOGGLES, prefs.getInt("memexport_readback", 0)));
        occlusionSpinner = optionSpinner(OCCLUSION_LABELS,
                indexOf(TOGGLES, prefs.getInt("occlusion_query", 0)));
        anisoSpinner = optionSpinner(ANISO_LABELS,
                indexOf(TOGGLES, prefs.getInt("anisotropic", 0)));
        submitSpinner = optionSpinner(
                new String[]{"Agrupado (menos CPU)", "A cada buffer"},
                indexOf(TOGGLES, prefs.getInt("submit_each_buffer", 0)));
        skipIncompleteSpinner = optionSpinner(SKIP_INCOMPLETE_LABELS,
                indexOf(TOGGLES, prefs.getInt("skip_incomplete_frames", 0)));
        pipelineThreadsSpinner = optionSpinner(PIPELINE_THREADS_LABELS,
                indexOf(PIPELINE_THREADS, prefs.getInt("pipeline_threads", 2)));
        driverSpinner = optionSpinner(DRIVER_LABELS,
                "radv".equals(prefs.getString("vulkan_driver", "system")) ? 1 : 0);

        // ---- Tab header (clickable titles, neon indicator) ----
        LinearLayout tabHeader = new LinearLayout(this);
        tabHeader.setOrientation(LinearLayout.HORIZONTAL);
        tabHeader.setPadding(dp(8), dp(8), dp(8), dp(4));
        for (int i = 0; i < TAB_TITLES.length; i++) {
            final int page = i;
            TextView tab = label(TAB_TITLES[i], 15);
            tab.setGravity(Gravity.CENTER);
            tab.setPadding(dp(10), dp(8), dp(10), dp(8));
            tab.setOnClickListener(v -> goToPage(page, true));
            tabViews.add(tab);
            LinearLayout.LayoutParams tabParams = new LinearLayout.LayoutParams(
                    0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
            tabParams.setMargins(dp(4), 0, dp(4), 0);
            tabHeader.addView(tab, tabParams);
        }

        // ---- Pages ----
        pages.add(playPage());
        pages.add(graphicsPage());
        pages.add(performancePage());
        pages.add(reportsPage());

        LinearLayout pageRow = new LinearLayout(this);
        pageRow.setOrientation(LinearLayout.HORIZONTAL);
        for (View page : pages) {
            pageRow.addView(page, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT));
        }

        pager = new PagerScrollView();
        pager.addView(pageRow, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        // Each page is exactly one viewport wide; resize on layout/rotation.
        pager.addOnLayoutChangeListener((v, left, top, right, bottom,
                oldLeft, oldTop, oldRight, oldBottom) -> {
            int width = right - left;
            if (width <= 0) {
                return;
            }
            boolean changed = false;
            for (View page : pages) {
                ViewGroup.LayoutParams params = page.getLayoutParams();
                if (params.width != width) {
                    params.width = width;
                    page.setLayoutParams(params);
                    changed = true;
                }
            }
            if (changed) {
                pager.post(() -> goToPage(currentPage, false));
            }
        });

        // ---- Bottom panel: tab header + pager ----
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable panelBg = new GradientDrawable(
                GradientDrawable.Orientation.LEFT_RIGHT,
                new int[] {0xE6121642, ARENA_PANEL, 0xE62A1450});
        panelBg.setCornerRadii(new float[] {
                dp(18), dp(18), dp(18), dp(18), 0, 0, 0, 0});
        panelBg.setStroke(dp(1), 0x8022D3EE);
        panel.setBackground(panelBg);
        panel.addView(tabHeader, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));
        panel.addView(pager, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(196)));

        FrameLayout.LayoutParams panelParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM);
        frame.addView(panel, panelParams);
        setContentView(frame);

        updateTabIndicator(0);
        refresh();
        refreshReports();
        Diag.log("MainActivity.onCreate done");
    }

    /** Jogar: game-file status, storage permission, big play button. */
    private View playPage() {
        status = label("", 12);
        status.setTextColor(TEXT_DIM);
        status.setLineSpacing(0f, 1.15f);
        ScrollView statusScroll = new ScrollView(this);
        statusScroll.addView(status);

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
        play.setTextSize(24);
        play.setTypeface(Typeface.DEFAULT_BOLD);
        play.setLetterSpacing(0.08f);
        GradientDrawable playBg = new GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                new int[] {DORITOS_RED, DORITOS_RED_DARK});
        playBg.setCornerRadius(dp(14));
        playBg.setStroke(dp(2), 0xFFFFD23F);
        play.setBackground(playBg);
        play.setPadding(dp(44), dp(16), dp(44), dp(16));
        play.setOnClickListener(v -> startGame());

        LinearLayout buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.VERTICAL);
        buttons.setGravity(Gravity.CENTER);
        buttons.addView(play);
        LinearLayout.LayoutParams permParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        permParams.topMargin = dp(10);
        buttons.addView(perm, permParams);

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.HORIZONTAL);
        page.setGravity(Gravity.CENTER_VERTICAL);
        page.setPadding(dp(20), dp(10), dp(20), dp(14));
        page.addView(statusScroll, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.MATCH_PARENT, 1.4f));
        LinearLayout.LayoutParams buttonsParams = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        buttonsParams.setMargins(dp(18), 0, 0, 0);
        page.addView(buttons, buttonsParams);
        return page;
    }

    /** Graficos: internal resolution and frame generation. */
    private View graphicsPage() {
        LinearLayout page = optionsPage();
        page.addView(optionRow("Resolução interna", resSpinner));
        page.addView(note("Abaixo de 720p o guest renderiza menor (mais leve, "
                + "menos calor, imagem mais macia); acima de 720p pesa muito na "
                + "GPU. 1280x720 é o ponto de equilíbrio; se o FPS cair com o "
                + "tempo, tente 960x540."));
        page.addView(optionRow("Gerador de quadros", frameGenSpinner));
        page.addView(note("Experimental: dobra a cadência de apresentação com quadro "
                + "duplicado; não cria fluidez nova se o FPS real estiver baixo."));
        return page;
    }

    /** Desempenho: FPS cap (the in-game monitor panel is always on). */
    private View performancePage() {
        LinearLayout page = optionsPage();
        // Driver first: it was below the fold after the toggles and the
        // professor could not find it (run #46 test).
        page.addView(optionRow("Driver Vulkan", driverSpinner));
        driverStatus = note("");
        page.addView(driverStatus);
        page.addView(note("RADV: coloque o zip do driver em " + DRIVER_DIR
                + " e selecione RADV Xclipse; se ele falhar, o jogo volta "
                + "sozinho pro driver do sistema."));
        page.addView(optionRow("Limite de FPS", fpsSpinner));
        page.addView(note("O cap segura o menu e a pista no mesmo ritmo e evita o "
                + "aquecimento que derruba o FPS (throttling térmico). 60 é o "
                + "recomendado; ilimitado cozinha o aparelho."));
        page.addView(optionRow("Readback memexport", memexportSpinner));
        page.addView(optionRow("Occlusion query", occlusionSpinner));
        page.addView(optionRow("Filtro anisotrópico", anisoSpinner));
        page.addView(optionRow("Submit Vulkan", submitSpinner));
        page.addView(optionRow("Frames incompletos", skipIncompleteSpinner));
        page.addView(optionRow("Threads de shader", pipelineThreadsSpinner));
        page.addView(note("Opções experimentais de desempenho: o caminho rápido "
                + "desliga sincronizações GPU/CPU caras. Se algo quebrar ou sumir "
                + "na pista, volte uma de cada vez pro modo preciso e teste de novo."));
        return page;
    }

    /** Relatorios: tail of nacho-log.txt with a refresh button. */
    private View reportsPage() {
        reportText = label("", 12);
        reportText.setTypeface(Typeface.MONOSPACE);
        reportText.setTextColor(TEXT_DIM);
        reportText.setLineSpacing(0f, 1.15f);
        ScrollView reportScroll = new ScrollView(this);
        reportScroll.addView(reportText);

        Button refreshButton = new Button(this);
        refreshButton.setText("Atualizar");
        refreshButton.setTextColor(NEON_CYAN);
        refreshButton.setTextSize(13);
        refreshButton.setAllCaps(false);
        refreshButton.setBackground(roundedStroke(0x3322D3EE, NEON_CYAN, dp(10)));
        refreshButton.setPadding(dp(16), dp(8), dp(16), dp(8));
        refreshButton.setOnClickListener(v -> refreshReports());

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.HORIZONTAL);
        page.setPadding(dp(20), dp(10), dp(20), dp(14));
        page.addView(reportScroll, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.MATCH_PARENT, 1f));
        LinearLayout.LayoutParams buttonParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        buttonParams.setMargins(dp(14), 0, 0, 0);
        page.addView(refreshButton, buttonParams);
        return page;
    }

    private LinearLayout optionsPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setGravity(Gravity.CENTER_VERTICAL);
        page.setPadding(dp(28), dp(10), dp(28), dp(14));
        return page;
    }

    private TextView note(String text) {
        TextView view = label(text, 12);
        view.setTextColor(TEXT_DIM);
        view.setPadding(0, dp(2), 0, dp(8));
        return view;
    }

    @Override
    protected void onResume() {
        super.onResume();
        refresh();
        refreshReports();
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

    /**
     * Driver folder status for the Desempenho tab. The user drops the
     * RADV zip (or the extracted .so) in /sdcard/Doritos/driver/; a zip
     * is extracted here once so native only ever sees the .so. Shows
     * name/version from meta.json when present.
     */
    private void refreshDriverStatus() {
        if (driverStatus == null) {
            return;
        }
        File dir = new File(DRIVER_DIR);
        //noinspection ResultOfMethodCallIgnored
        dir.mkdirs();
        File so = new File(dir, "vulkan.radeon.so");
        File zip = findDriverZip(dir);
        if (!so.isFile() && zip != null && !driverExtracting) {
            driverExtracting = true;
            driverStatus.setText("Driver: extraindo " + zip.getName() + "…");
            new Thread(() -> {
                boolean ok = extractDriverZip(zip, dir);
                runOnUiThread(() -> {
                    driverExtracting = false;
                    Diag.log("driver extract " + zip.getName() + " ok=" + ok);
                    refreshDriverStatus();
                });
            }).start();
            return;
        }
        if (so.isFile()) {
            String meta = readDriverMeta(new File(dir, "meta.json"));
            driverStatus.setText("Driver encontrado: " + so.getName()
                    + " (" + (so.length() / (1024 * 1024)) + " MB)"
                    + (meta.isEmpty() ? "" : " — " + meta));
        } else {
            driverStatus.setText("Driver não encontrado: coloque o zip do "
                    + "RADV Xclipse em " + DRIVER_DIR);
        }
    }

    private File findDriverZip(File dir) {
        File[] files = dir.listFiles((d, name) ->
                name.toLowerCase().endsWith(".zip"));
        return files != null && files.length > 0 ? files[0] : null;
    }

    private boolean extractDriverZip(File zip, File dir) {
        try (ZipInputStream in = new ZipInputStream(new FileInputStream(zip))) {
            ZipEntry entry;
            byte[] buffer = new byte[64 * 1024];
            while ((entry = in.getNextEntry()) != null) {
                String name = new File(entry.getName()).getName();
                if (!name.equals("vulkan.radeon.so")
                        && !name.equals("meta.json")
                        && !name.endsWith(".so")) {
                    continue;
                }
                File out = new File(dir, name);
                try (FileOutputStream fos = new FileOutputStream(out)) {
                    int read;
                    while ((read = in.read(buffer)) > 0) {
                        fos.write(buffer, 0, read);
                    }
                }
            }
            return new File(dir, "vulkan.radeon.so").isFile();
        } catch (IOException e) {
            Diag.logThrowable("extractDriverZip", e);
            return false;
        }
    }

    /** "name (driverVersion)" from the driver package meta.json. */
    private String readDriverMeta(File metaFile) {
        if (!metaFile.isFile()) {
            return "";
        }
        try {
            byte[] bytes = new byte[(int) Math.min(metaFile.length(), 8192)];
            try (FileInputStream in = new FileInputStream(metaFile)) {
                int read = in.read(bytes);
                if (read <= 0) {
                    return "";
                }
            }
            String json = new String(bytes, StandardCharsets.UTF_8);
            String name = jsonString(json, "name");
            String version = jsonString(json, "driverVersion");
            if (name.isEmpty()) {
                return "";
            }
            return version.isEmpty() ? name : name + " (" + version + ")";
        } catch (IOException e) {
            return "";
        }
    }

    private String jsonString(String json, String key) {
        String needle = "\"" + key + "\"";
        int at = json.indexOf(needle);
        if (at < 0) {
            return "";
        }
        int colon = json.indexOf(':', at + needle.length());
        int open = colon < 0 ? -1 : json.indexOf('"', colon);
        int close = open < 0 ? -1 : json.indexOf('"', open + 1);
        return close < 0 ? "" : json.substring(open + 1, close);
    }

    /** Persist options to SharedPreferences and to the file native reads. */
    private void saveOptions() {
        if (fpsSpinner == null) {
            return;
        }
        int fpsCap = FPS_CAPS[fpsSpinner.getSelectedItemPosition()];
        int resHeight = RES_HEIGHTS[resSpinner.getSelectedItemPosition()];
        int resScale = resHeight > 720 ? resHeight / 720 : 1;
        int frameGen = FRAME_GENS[frameGenSpinner.getSelectedItemPosition()];
        int memexport = TOGGLES[memexportSpinner.getSelectedItemPosition()];
        int occlusion = TOGGLES[occlusionSpinner.getSelectedItemPosition()];
        int aniso = TOGGLES[anisoSpinner.getSelectedItemPosition()];
        int videoMode = resHeight > 720 ? 720 : resHeight;
        int submit = TOGGLES[submitSpinner.getSelectedItemPosition()];
        int skipIncomplete =
                TOGGLES[skipIncompleteSpinner.getSelectedItemPosition()];
        int pipelineThreads =
                PIPELINE_THREADS[pipelineThreadsSpinner.getSelectedItemPosition()];
        String driver = DRIVER_VALUES[driverSpinner.getSelectedItemPosition()];
        getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                .putInt("fps_cap", fpsCap)
                .putInt("resolution_scale", resScale)
                .putInt("resolution_height", resHeight)
                .putInt("frame_gen", frameGen)
                .putInt("memexport_readback", memexport)
                .putInt("occlusion_query", occlusion)
                .putInt("anisotropic", aniso)
                .putInt("video_mode", videoMode)
                .putInt("submit_each_buffer", submit)
                .putInt("skip_incomplete_frames", skipIncomplete)
                .putInt("pipeline_threads", pipelineThreads)
                .putString("vulkan_driver", driver)
                .apply();
        try (FileWriter writer = new FileWriter(
                new File(GAME_DIR, "nacho-options.txt"))) {
            writer.write("fps_cap=" + fpsCap + "\n");
            writer.write("resolution_scale=" + resScale + "\n");
            writer.write("frame_gen=" + frameGen + "\n");
            writer.write("memexport_readback=" + memexport + "\n");
            writer.write("occlusion_query=" + occlusion + "\n");
            writer.write("anisotropic=" + aniso + "\n");
            writer.write("video_mode=" + videoMode + "\n");
            writer.write("submit_each_buffer=" + submit + "\n");
            writer.write("skip_incomplete_frames=" + skipIncomplete + "\n");
            writer.write("pipeline_threads=" + pipelineThreads + "\n");
            writer.write("vulkan_driver=" + driver + "\n");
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
        refreshDriverStatus();
        File xexFile = new File(GAME_DIR, "default.xex");
        File dataPak = new File(GAME_DIR, "data.pak");
        boolean xex = xexFile.isFile();
        boolean dataOk = dataPak.isFile() && dataPak.length() == EXPECTED_DATA_PAK_SIZE;
        String access = hasAllFiles() ? "sim" : "não";
        String files = xex ? "encontrado" : "NÃO ENCONTRADO";
        String pakStatus = !dataPak.isFile() ? "NÃO ENCONTRADO"
                : (dataPak.length() == EXPECTED_DATA_PAK_SIZE ? "ok (" + dataPak.length() + " bytes)"
                        : "tamanho errado (" + dataPak.length() + " bytes, esperado " + EXPECTED_DATA_PAK_SIZE + ")");

        StringBuilder warning = new StringBuilder();
        if (!xex) {
            warning.append("AVISO: default.xex não encontrado em ").append(GAME_DIR).append(".\n");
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

    /**
     * Reports tab: last "nacho perf" samples and recent errors from
     * /sdcard/Doritos/nacho-log.txt. Reads only the tail of the file so a
     * huge log never lands in the UI whole.
     */
    private void refreshReports() {
        if (reportText == null) {
            return;
        }
        File log = new File(GAME_DIR, "nacho-log.txt");
        if (!log.isFile()) {
            reportText.setText("Nenhum relatório ainda.\n\n"
                    + "Jogue uma partida e volte aqui: o FPS médio e os erros "
                    + "da última sessão aparecem nesta aba.\n\n"
                    + "Arquivo esperado: " + GAME_DIR + "/nacho-log.txt");
            return;
        }
        List<String> perf = new ArrayList<>();
        List<String> errors = new ArrayList<>();
        try {
            String tail = readTail(log, 384 * 1024);
            for (String line : tail.split("\n")) {
                int perfAt = line.indexOf("nacho perf");
                if (perfAt >= 0) {
                    perf.add(shorten(line, perfAt));
                    continue;
                }
                String lower = line.toLowerCase(java.util.Locale.ROOT);
                if (lower.contains("[error]") || lower.contains("[fatal]")) {
                    errors.add(shorten(line, line.indexOf("] [")));
                }
            }
        } catch (IOException e) {
            Diag.logThrowable("refreshReports", e);
            reportText.setText("Não consegui ler o log: " + e.getMessage());
            return;
        }

        StringBuilder text = new StringBuilder();
        text.append("Desempenho da última sessão (a cada 10 s):\n");
        if (perf.isEmpty()) {
            text.append("  sem amostras ainda — jogue um pouco e toque em Atualizar.\n");
        } else {
            for (String line : lastOf(perf, 10)) {
                text.append("  ").append(line).append("\n");
            }
        }
        text.append("\nErros recentes:\n");
        if (errors.isEmpty()) {
            text.append("  nenhum erro registrado. 🎉\n");
        } else {
            for (String line : lastOf(errors, 10)) {
                text.append("  ").append(line).append("\n");
            }
        }
        text.append("\nLog completo: ").append(GAME_DIR).append("/nacho-log.txt");
        reportText.setText(text.toString());
    }

    /** "HH:mm:ss nacho perf ..." / trimmed error line, capped for the UI. */
    private static String shorten(String line, int from) {
        String time = line.length() >= 20 && line.charAt(0) == '['
                ? line.substring(12, 20) + " " : "";
        String body = from >= 0 ? line.substring(from) : line;
        String result = time + body.trim();
        return result.length() > 140 ? result.substring(0, 140) + "…" : result;
    }

    private static List<String> lastOf(List<String> lines, int count) {
        return lines.subList(Math.max(0, lines.size() - count), lines.size());
    }

    private static String readTail(File file, int maxBytes) throws IOException {
        try (RandomAccessFile raf = new RandomAccessFile(file, "r")) {
            long length = raf.length();
            long start = Math.max(0, length - maxBytes);
            raf.seek(start);
            byte[] buffer = new byte[(int) (length - start)];
            raf.readFully(buffer);
            String text = new String(buffer, StandardCharsets.UTF_8);
            if (start > 0) {
                int firstNewline = text.indexOf('\n');
                if (firstNewline >= 0) {
                    text = text.substring(firstNewline + 1);
                }
            }
            return text;
        }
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
