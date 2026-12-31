package com.acme.clipcascade.controller;

import java.io.IOException;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import jakarta.servlet.http.HttpServletRequest;

/** Reads JSON of at most 8 KiB with a secret in it. Spring's own reader could quote it in an error or in the log. */
final class SmallBody {

    static final int MAX_BYTES = 8 << 10;

    // Not the server's own mapper, whose string limit follows the clipboard size setting.
    static final ObjectMapper JSON = new ObjectMapper();

    static final class TooLarge extends IOException {
    }

    private SmallBody() {
    }

    static JsonNode read(HttpServletRequest request) throws IOException {
        byte[] body = request.getContentLengthLong() > MAX_BYTES ? null
                : request.getInputStream().readNBytes(MAX_BYTES + 1);
        if (body == null || body.length > MAX_BYTES) {
            throw new TooLarge();
        }
        return JSON.readTree(body);
    }
}
