package com.nacho.recomp;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.File;

/** Launcher: shows where the game files must go and starts the game. */
public final class MainActivity extends Activity {
    /** This is where the game files go. */
    static final String GAME_DIR = "/sdcard/Doritos";
    /** Expected size of data.pak in bytes. */
    static final long EXPECTED_DATA_PAK_SIZE = 55672832L;

    private TextView status;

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

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setPadding(48, 48, 48, 48);

        TextView title = new TextView(this);
        title.setText("Doritos Crash Course");
        title.setTextSize(24);
        title.setGravity(Gravity.CENTER);

        status = new TextView(this);
        status.setTextSize(14);
        status.setPadding(0, 24, 0, 24);

        Button perm = new Button(this);
        perm.setText("Dar acesso aos arquivos");
        perm.setOnClickListener(v -> askAllFiles());

        Button play = new Button(this);
        play.setText("Jogar");
        play.setOnClickListener(v -> startGame());

        root.addView(title);
        root.addView(status);
        root.addView(perm);
        root.addView(play);

        ScrollView scroll = new ScrollView(this);
        scroll.addView(root);
        setContentView(scroll);

        refresh();
        Diag.log("MainActivity.onCreate done");
    }

    @Override
    protected void onResume() {
        super.onResume();
        refresh();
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
