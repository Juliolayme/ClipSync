package com.acme.clipcascade.controller;

import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.Principal;
import java.util.Map;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.service.P2SDeliveryService;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.messaging.handler.annotation.MessageMapping;
import org.springframework.messaging.simp.SimpMessageHeaderAccessor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/** Opaque encrypted routing. The relay never holds a clipboard encryption key. */
@RestController
@ConditionalOnProperty(prefix = "app.p2p", name = "enabled", havingValue = "false")
public class BinaryClipboardController {
    private static final int MAX_HEADER_BYTES = 65536;
    private static final int MAX_JSON_DEPTH = 64;
    private static final long MAX_SAFE_INTEGER = (1L << 53) - 1;
    // Exact CCB1 inner framing upper bound: 1B nonce_len + 32B max nonce + 16B GCM tag + 8B inner prefix + 65536B max inner header.
    private static final long MAX_ENCRYPTED_FRAMING_OVERHEAD = 1L + 32L + 16L + 8L + MAX_HEADER_BYTES;

    private final P2SDeliveryService delivery;
    private final ObjectMapper mapper;
    private final ClipCascadeProperties properties;

    public BinaryClipboardController(
            P2SDeliveryService delivery,
            ObjectMapper mapper,
            ClipCascadeProperties properties) {
        this.delivery = delivery;
        this.mapper = mapper;
        this.properties = properties;
    }

    @GetMapping("/clipbinary/recipients")
    public org.springframework.http.ResponseEntity<Map<String, Object>> recipients(Principal principal) {
        return org.springframework.http.ResponseEntity.ok()
                .cacheControl(org.springframework.http.CacheControl.noStore())
                .body(delivery.recipients(principal.getName()));
    }

    private static void checkNoUnpairedSurrogates(String text) {
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (Character.isHighSurrogate(c)) {
                if (i + 1 >= text.length() || !Character.isLowSurrogate(text.charAt(i + 1))) {
                    throw new IllegalArgumentException("Invalid Unicode surrogate in binary header");
                }
                i++;
            } else if (Character.isLowSurrogate(c)) {
                throw new IllegalArgumentException("Invalid Unicode surrogate in binary header");
            }
        }
    }

    static void rejectUnpairedSurrogatesInTree(JsonNode root) {
        java.util.Deque<JsonNode> stack = new java.util.ArrayDeque<>();
        stack.push(root);
        while (!stack.isEmpty()) {
            JsonNode current = stack.pop();
            if (current.isTextual()) {
                checkNoUnpairedSurrogates(current.textValue());
            } else if (current.isObject()) {
                var fields = current.fields();
                while (fields.hasNext()) {
                    var entry = fields.next();
                    checkNoUnpairedSurrogates(entry.getKey());
                    stack.push(entry.getValue());
                }
            } else if (current.isArray()) {
                for (JsonNode child : current) {
                    stack.push(child);
                }
            }
        }
    }

    static void validateJsonDepth(byte[] data, int offset, int length, int maxDepth) {
        int depth = 0;
        boolean inString = false;
        boolean escaped = false;
        int end = offset + length;
        for (int i = offset; i < end; i++) {
            byte b = data[i];
            if (inString) {
                if (escaped) {
                    escaped = false;
                } else if (b == '\\') {
                    escaped = true;
                } else if (b == '"') {
                    inString = false;
                }
            } else {
                if (b == '"') {
                    inString = true;
                } else if (b == '{' || b == '[') {
                    depth++;
                    if (depth > maxDepth) {
                        throw new IllegalArgumentException("JSON nesting depth exceeds limit");
                    }
                } else if (b == '}' || b == ']') {
                    depth--;
                }
            }
        }
    }

    static Long parseSafeIntegral(JsonNode node) {
        if (node == null || !node.isNumber() || node.isBoolean()) {
            return null;
        }
        if (node.isFloatingPointNumber()) {
            double d = node.doubleValue();
            if (!Double.isFinite(d)) {
                return null;
            }
        }
        BigDecimal bd = node.decimalValue();
        try {
            long val = bd.longValueExact();
            return (val >= 0 && val <= MAX_SAFE_INTEGER) ? val : null;
        } catch (ArithmeticException ex) {
            return null;
        }
    }

    @MessageMapping("/clipbinary")
    public void send(Principal principal, byte[] data, SimpMessageHeaderAccessor source) throws Exception {
        if (data == null || data.length < 8 || ByteBuffer.wrap(data).getInt() != 0x43434231)
            throw new IllegalArgumentException("Invalid binary clipboard frame");
        long maxAllowed = properties.getMaxMessageSizeInBytes();
        long maxWireFrame = maxAllowed >= 0
                ? Math.max(properties.getOverheadMaxMessageSizeInBytes(), maxAllowed + MAX_HEADER_BYTES + 8L + MAX_ENCRYPTED_FRAMING_OVERHEAD)
                : Long.MAX_VALUE;
        if (data.length > maxWireFrame)
            throw new IllegalArgumentException("Binary frame exceeds maximum wire size");

        int length = ByteBuffer.wrap(data, 4, 4).getInt();
        if (length < 0 || length > MAX_HEADER_BYTES || length > data.length - 8)
            throw new IllegalArgumentException("Invalid binary clipboard header");

        validateJsonDepth(data, 8, length, MAX_JSON_DEPTH);
        String headerStr = new String(data, 8, length, StandardCharsets.UTF_8);
        checkNoUnpairedSurrogates(headerStr);

        var header = mapper.readTree(headerStr);
        rejectUnpairedSurrogatesInTree(header);
        if (!header.isObject() || !header.path("encrypted").isBoolean()
                || !java.util.Set.of("text", "image", "files").contains(header.path("type").asText()))
            throw new IllegalArgumentException("Invalid binary clipboard envelope");
        boolean encrypted = header.path("encrypted").booleanValue();

        var metadata = header.path("metadata");
        if (!metadata.isObject())
            throw new IllegalArgumentException("Invalid binary metadata");
        if (metadata.has("isFragmented")) {
            JsonNode fragNode = metadata.get("isFragmented");
            if (!fragNode.isBoolean() || fragNode.booleanValue()) {
                throw new IllegalArgumentException("Fragmented or invalid relay frame");
            }
        }

        Long declaredSize = parseSafeIntegral(metadata.get("contentSizeBytes"));
        if (declaredSize == null || (maxAllowed >= 0 && declaredSize > maxAllowed))
            throw new IllegalArgumentException("Invalid binary clipboard size");

        int payloadOffset = 8 + length;
        long actualPayloadBytes = data.length - (long) payloadOffset;
        long effectiveContentSize;

        if (!encrypted) {
            if (actualPayloadBytes < 8 || ByteBuffer.wrap(data, payloadOffset, 4).getInt() != 0x43434231) {
                throw new IllegalArgumentException("Invalid inner binary clipboard payload");
            }
            int innerHeaderLen = ByteBuffer.wrap(data, payloadOffset + 4, 4).getInt();
            if (innerHeaderLen < 0 || innerHeaderLen > MAX_HEADER_BYTES || innerHeaderLen > actualPayloadBytes - 8) {
                throw new IllegalArgumentException("Invalid inner binary clipboard header");
            }
            long actualPlaintextBytes = actualPayloadBytes - 8L - innerHeaderLen;
            if (maxAllowed >= 0 && actualPlaintextBytes > maxAllowed) {
                throw new IllegalArgumentException("Actual binary payload exceeds maximum allowed size");
            }
            effectiveContentSize = Math.max(declaredSize, actualPlaintextBytes);
        } else {
            if (actualPayloadBytes < 1) {
                throw new IllegalArgumentException("Empty encrypted binary payload");
            }
            int nonceLen = data[payloadOffset] & 0xFF;
            if (nonceLen < 8 || nonceLen > 32 || actualPayloadBytes < 1L + nonceLen + 16L) {
                throw new IllegalArgumentException("Invalid encrypted binary payload framing");
            }
            long encryptedInnerBytes = actualPayloadBytes - 1L - nonceLen - 16L;
            long maxEncryptedInner = maxAllowed >= 0 ? maxAllowed + 8L + MAX_HEADER_BYTES : Long.MAX_VALUE;
            if (maxAllowed >= 0 && encryptedInnerBytes > maxEncryptedInner) {
                throw new IllegalArgumentException("Actual encrypted binary payload exceeds maximum allowed size");
            }
            // Subtract full 8B prefix + 65536B max inner header so valid long-filename frames at recipient limit are never dropped.
            long estimatedMinPlaintext = Math.max(0L, encryptedInnerBytes - 8L - MAX_HEADER_BYTES);
            effectiveContentSize = Math.max(declaredSize, estimatedMinPlaintext);
        }

        delivery.sendBinary(principal.getName(), data, effectiveContentSize, source);
    }
}
