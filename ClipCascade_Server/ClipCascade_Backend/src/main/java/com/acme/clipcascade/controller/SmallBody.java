package com.acme.clipcascade.controller;

import java.io.IOException;
import java.io.InputStream;
import java.time.Duration;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import jakarta.servlet.http.HttpServletRequest;

/** Reads JSON of at most 8 KiB with a secret in it. Spring's own reader could quote it in an error or in the log. */
final class SmallBody {

    static final int MAX_BYTES = 8 << 10;
    private static final long MAX_NANOSECONDS = Duration.ofSeconds(30).toNanos();

    // Not the server's own mapper, whose string limit follows the clipboard size setting.
    static final ObjectMapper JSON = new ObjectMapper();

    static final class TooLarge extends IOException {
    }

    private SmallBody() {
    }

    static JsonNode read(HttpServletRequest request) throws IOException {
        if (request.getContentLengthLong() > MAX_BYTES) {
            throw new TooLarge();
        }
        byte[] body = new byte[MAX_BYTES + 1];
        InputStream input = request.getInputStream();
        long began = System.nanoTime();
        int length = 0;
        for (int got; (got = input.read(body, length, body.length - length)) > 0;) {
            length += got;
            // A thread waits for the rest. Whoever sends one letter after the other must not keep it for days.
            if (System.nanoTime() - began > MAX_NANOSECONDS) {
                throw new IOException("Too slow");
            }
        }
        if (length > MAX_BYTES) {
            throw new TooLarge();
        }
        return JSON.readTree(body, 0, length);
    }
}
