package com.clipcascade.trial;

import android.os.SystemClock;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;

/**
 * Reads the pictures of docs/v1/ocr_trial on a phone, with the code of the installed app beside it in the class
 * path. Started by walk.py with app_process. Never shipped.
 */
public final class ReadPictures {
    public static void main(String[] args) throws Exception {
        File folder = new File(args[0]);
        System.load(new File(folder, "libreading.so").getPath());
        byte[] language = Files.readAllBytes(new File(folder, "vie.traineddata").toPath());
        Class<?> pictures = Class.forName("com.clipcascade.reading.AndroidPictures");
        Object instance = pictures.getField("INSTANCE").get(null);
        java.lang.reflect.Method read = pictures.getMethod("textOn", byte[].class, byte[].class);
        File[] files = new File(folder, "pictures").listFiles();
        Arrays.sort(files);
        StringBuilder times = new StringBuilder();
        for (File file : files) {
            String name = file.getName().substring(0, file.getName().length() - 4);
            long started = SystemClock.elapsedRealtime();
            String text = (String) read.invoke(instance, Files.readAllBytes(file.toPath()), language);
            times.append(name).append('\t').append(SystemClock.elapsedRealtime() - started).append('\n');
            Files.write(new File(folder, "texts/" + name + ".txt").toPath(), text.getBytes(StandardCharsets.UTF_8));
        }
        Files.write(new File(folder, "texts/milliseconds").toPath(), times.toString().getBytes(StandardCharsets.UTF_8));
        System.out.println(files.length + " pictures read");
        System.exit(0);
    }
}
