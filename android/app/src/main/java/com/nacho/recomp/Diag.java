package com.nacho.recomp;

import android.util.Log;

import java.io.BufferedWriter;
import java.io.File;
import java.io.FileWriter;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Writes a small trace to the game folder so a phone-only test can be debugged. */
final class Diag {
    private static final Object LOCK = new Object();
    private static final String FILE_NAME = "nacho-java.txt";

    private Diag() {
    }

    static void log(String message) {
        Log.i("nacho", message);
        String line = new SimpleDateFormat("HH:mm:ss.SSS", Locale.US).format(new Date())
                + "  " + message + "\n";
        synchronized (LOCK) {
            append(new File(MainActivity.GAME_DIR, FILE_NAME), line);
        }
    }

    static void logThrowable(String where, Throwable error) {
        StringWriter text = new StringWriter();
        error.printStackTrace(new PrintWriter(text));
        log(where + "\n" + text);
    }

    private static void append(File file, String line) {
        try (BufferedWriter writer = new BufferedWriter(new FileWriter(file, true))) {
            writer.write(line);
        } catch (Throwable ignored) {
            // No permission to write there, or no such folder.
        }
    }
}
