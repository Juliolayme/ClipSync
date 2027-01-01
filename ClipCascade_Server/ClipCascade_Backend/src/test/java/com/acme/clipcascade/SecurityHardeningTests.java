package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import java.net.CookieManager;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.Principal;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.messaging.converter.MappingJackson2MessageConverter;
import org.springframework.messaging.simp.SimpMessageHeaderAccessor;
import org.springframework.messaging.simp.stomp.StompFrameHandler;
import org.springframework.messaging.simp.stomp.StompHeaders;
import org.springframework.messaging.simp.stomp.StompSession;
import org.springframework.messaging.simp.stomp.StompSessionHandlerAdapter;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.test.context.TestPropertySource;
import org.springframework.web.socket.BinaryMessage;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketHttpHeaders;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.client.standard.StandardWebSocketClient;
import org.springframework.web.socket.messaging.WebSocketStompClient;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.P2PWebSocketHandler;
import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.controller.BinaryClipboardController;
import com.acme.clipcascade.controller.ClipCascadeController;
import com.acme.clipcascade.model.ClipboardData;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.model.Users;
import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import org.slf4j.LoggerFactory;
import com.acme.clipcascade.service.AccountKeyService;
import com.acme.clipcascade.service.AccountKeys;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.P2SDeliveryService;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

class SecurityHardeningTests {

    private static final ObjectMapper MAPPER = new ObjectMapper();

    private static byte[] buildCcb1Frame(String headerJson, byte[] payload) {
        byte[] hdr = headerJson.getBytes(StandardCharsets.UTF_8);
        ByteBuffer buf = ByteBuffer.allocate(8 + hdr.length + payload.length);
        buf.putInt(0x43434231);
        buf.putInt(hdr.length);
        buf.put(hdr);
        buf.put(payload);
        return buf.array();
    }

    private static byte[] buildEncryptedInnerPayload(int nonceLen, int ciphertextLen) {
        byte[] out = new byte[1 + nonceLen + 16 + ciphertextLen];
        out[0] = (byte) nonceLen;
        return out;
    }

    // ==================== G1-06: Logging Redaction ====================

    @Test
    void clipboardDataToStringRedactsSecretMarkers() {
        String marker = "CLIPCASCADE_SECRET_MARKER_12345";
        String sessMarker = "SESSION_SECRET_MARKER_67890";
        ClipboardData data = new ClipboardData(marker + ":" + sessMarker, "text", Map.of("contentSizeBytes", 60));
        String rendered = data.toString();
        assertFalse(rendered.contains(marker));
        assertFalse(rendered.contains(sessMarker));
        assertTrue(rendered.contains("REDACTED"));
    }

    // ==================== G1-01: Actual Payload Size Enforcement ====================

    @Test
    void binaryControllerRejectsDeclared1ByteWith1_5MiBActualPayloadBeforeDelivery() {
        P2SDeliveryService delivery = mock(P2SDeliveryService.class);
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.getMaxMessageSizeInBytes()).thenReturn(1048576L); // 1 MiB
        when(props.getOverheadMaxMessageSizeInBytes()).thenReturn(2097152L);

        BinaryClipboardController controller = new BinaryClipboardController(delivery, MAPPER, props, mock(AccountKeys.class));
        Principal principal = () -> "alice";
        SimpMessageHeaderAccessor headers = SimpMessageHeaderAccessor.create();

        // Declares 1 byte, actually sends 1.5 MiB encrypted payload
        byte[] oversized = buildCcb1Frame(
                "{\"type\":\"text\",\"encrypted\":true,\"metadata\":{\"contentSizeBytes\":1}}",
                buildEncryptedInnerPayload(12, 1572864));
        assertThrows(IllegalArgumentException.class, () -> controller.send(principal, oversized, headers));
        verifyNoInteractions(delivery);
    }

    @Test
    void binaryControllerEnforcesExactUnencryptedLimitBoundary() throws Exception {
        P2SDeliveryService delivery = mock(P2SDeliveryService.class);
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.getMaxMessageSizeInBytes()).thenReturn(100L);
        when(props.getOverheadMaxMessageSizeInBytes()).thenReturn(200L);

        BinaryClipboardController controller = new BinaryClipboardController(delivery, MAPPER, props, mock(AccountKeys.class));
        Principal principal = () -> "alice";
        SimpMessageHeaderAccessor headers = SimpMessageHeaderAccessor.create();

        byte[] innerOk = buildCcb1Frame("{\"type\":\"text\",\"files\":null}", new byte[100]);
        byte[] frameOk = buildCcb1Frame("{\"type\":\"text\",\"encrypted\":false,\"metadata\":{\"contentSizeBytes\":100}}", innerOk);
        controller.send(principal, frameOk, headers);
        verify(delivery, times(1)).sendBinary(eq("alice"), eq(frameOk), eq(100L), eq(headers));

        byte[] innerTooBig = buildCcb1Frame("{\"type\":\"text\",\"files\":null}", new byte[101]);
        byte[] frameTooBig = buildCcb1Frame("{\"type\":\"text\",\"encrypted\":false,\"metadata\":{\"contentSizeBytes\":1}}", innerTooBig);
        assertThrows(IllegalArgumentException.class, () -> controller.send(principal, frameTooBig, headers));
    }

    @Test
    void legacyCliptextRouteRejectsOversizedPayloadWithFalsifiedOrMissingMetadata() {
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.isP2pEnabled()).thenReturn(false);
        when(props.getMaxMessageSizeInBytes()).thenReturn(64L);
        when(props.getOverheadMaxMessageSizeInBytes()).thenReturn(256L);
        P2SDeliveryService delivery = mock(P2SDeliveryService.class);

        ClipCascadeController controller = new ClipCascadeController(
                props, null, null, delivery, null, null, null, null, null, null, null, null, null,
                mock(AccountKeys.class), null, null, null, null, false);
        UserPrincipal up = new UserPrincipal(new Users("alice", "hash", "USER", true), null);
        Principal principal = new UsernamePasswordAuthenticationToken(up, null, up.getAuthorities());
        SimpMessageHeaderAccessor headers = SimpMessageHeaderAccessor.create();

        // Declares 5 bytes, sends 100 bytes Base64 image
        String b64Over = Base64.getEncoder().encodeToString(new byte[100]);
        ClipboardData spoofed = new ClipboardData(b64Over, "image", Map.of("contentSizeBytes", 5));
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(principal, spoofed, headers));

        // Missing metadata, sends 100 bytes plain text
        ClipboardData noMeta = new ClipboardData("x".repeat(100), "text", null);
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(principal, noMeta, headers));

        // G1-01: 1.5 MiB stuffed into extra key of legacy encrypted envelope MUST be rejected
        when(props.getMaxMessageSizeInBytes()).thenReturn(1048576L);
        when(props.getOverheadMaxMessageSizeInBytes()).thenReturn(4194304L); // 4 MiB wire cap so estimateLegacyPayloadBytes is exercised
        String validNonce = Base64.getEncoder().encodeToString(new byte[12]);
        String validTag = Base64.getEncoder().encodeToString(new byte[16]);
        String extraKeyEnvelope = "{\"nonce\":\"" + validNonce + "\",\"tag\":\"" + validTag
                + "\",\"ciphertext\":\"YWJj\",\"extra\":\"" + "A".repeat(1572864) + "\"}";
        ClipboardData extraKeyData = new ClipboardData(extraKeyEnvelope, "text", Map.of("contentSizeBytes", 3));
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(principal, extraKeyData, headers));

        // G1-01: 1.5 MiB stuffed into nonce of legacy encrypted envelope MUST be rejected
        String hugeNonceEnvelope = "{\"nonce\":\"" + "A".repeat(1572864) + "\",\"tag\":\"" + validTag
                + "\",\"ciphertext\":\"YWJj\"}";
        ClipboardData hugeNonceData = new ClipboardData(hugeNonceEnvelope, "text", Map.of("contentSizeBytes", 3));
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(principal, hugeNonceData, headers));

        // G1-01: 1.5 MiB trailing garbage after legacy envelope MUST be rejected (FAIL_ON_TRAILING_TOKENS)
        String trailingGarbage = "{\"nonce\":\"" + validNonce + "\",\"tag\":\"" + validTag
                + "\",\"ciphertext\":\"YWJj\"} " + "x".repeat(1572864);
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(trailingGarbage, "text", Map.of("contentSizeBytes", 3)), headers));

        // G1-01: 1.5 MiB duplicate key in legacy envelope MUST be rejected (STRICT_DUPLICATE_DETECTION)
        String dupKeyEnvelope = "{\"nonce\":\"" + validNonce + "\",\"tag\":\"" + validTag
                + "\",\"ciphertext\":\"" + "A".repeat(1572864) + "\",\"ciphertext\":\"YWJj\"}";
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(dupKeyEnvelope, "text", Map.of("contentSizeBytes", 3)), headers));

        // G1-01: 1.5 MiB whitespace inside JSON envelope MUST be counted & rejected
        String jsonWsEnvelope = "{\"nonce\":\"" + validNonce + "\",\"tag\":\"" + validTag
                + "\"," + " ".repeat(1572864) + "\"ciphertext\":\"YWJj\"}";
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(jsonWsEnvelope, "text", Map.of("contentSizeBytes", 3)), headers));

        // G1-01: 1.5 MiB whitespace inside Base64 (both envelope ciphertext and raw image) MUST be counted & rejected
        String b64WsEnvelope = "{\"nonce\":\"" + validNonce + "\",\"tag\":\"" + validTag
                + "\",\"ciphertext\":\"YW" + " ".repeat(1572864) + "Jj\"}";
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(b64WsEnvelope, "text", Map.of("contentSizeBytes", 3)), headers));
        String b64WsImage = "YW" + " ".repeat(1572864) + "Jj";
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(b64WsImage, "image", Map.of("contentSizeBytes", 3)), headers));

        // G1-01: 1.5 MiB duplicate filename in legacy files JSON MUST be rejected (STRICT_DUPLICATE_DETECTION)
        String dupFileJson = "{\"a.txt\":\"" + "A".repeat(1572864) + "\",\"a.txt\":\"YWJj\"}";
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(dupFileJson, "files", Map.of("contentSizeBytes", 3)), headers));

        // G1-01: 1.5 MiB Unicode hex escape expansion inside JSON string MUST be counted & rejected
        // 262144 repetitions of escaped 'A' (6 wire bytes each) = 1,572,864 wire bytes decoding to ~196 KiB < 1 MiB
        String escapedB64 = "\\u0041".repeat(262144);
        String unicodeEscapeEnvelope = "{\"nonce\":\"" + validNonce + "\",\"tag\":\"" + validTag
                + "\",\"ciphertext\":\"" + escapedB64 + "\"}";
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(unicodeEscapeEnvelope, "text", Map.of("contentSizeBytes", 3)), headers));

        // G1-01: 1.5 MiB whitespace inside legacy files map MUST be counted & rejected
        // (Fails immediately if "+ extraBytes" is removed from the files branch)
        String filesWsJson = "{\"a.txt\":" + " ".repeat(1572864) + "\"YWJj\"}";
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(filesWsJson, "files", Map.of("contentSizeBytes", 3)), headers));

        // G1-01: Oversized files map framing (32 names x 49000 chars and 7000 names x 200 chars, empty contents)
        StringBuilder huge32 = new StringBuilder("{");
        for (int i = 0; i < 32; i++) {
            if (i > 0) huge32.append(',');
            huge32.append('"').append("f").append(i).append("_").append("a".repeat(48996)).append("\":\"\"");
        }
        huge32.append('}');
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(huge32.toString(), "files", Map.of("contentSizeBytes", 0)), headers));

        StringBuilder huge7000 = new StringBuilder("{");
        for (int i = 0; i < 7000; i++) {
            if (i > 0) huge7000.append(',');
            huge7000.append('"').append(String.format("f%04d_", i)).append("b".repeat(194)).append("\":\"\"");
        }
        huge7000.append('}');
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(huge7000.toString(), "files", Map.of("contentSizeBytes", 0)), headers));

        verifyNoInteractions(delivery);

        // Positive control: valid legacy content EXACTLY at the 1 MiB limit MUST be delivered,
        // including Desktop json.dumps default formatting (5 extra spaces) and Vietnamese filename with Unicode escapes.
        String exact1MiBBase64 = Base64.getEncoder().encodeToString(new byte[1048576]);
        String desktopJsonDumpsEnvelope = "{\"nonce\": \"" + validNonce + "\", \"tag\": \"" + validTag
                + "\", \"ciphertext\": \"" + exact1MiBBase64 + "\"}";
        controller.sendPrivateMessage(
                principal, new ClipboardData(desktopJsonDumpsEnvelope, "text", Map.of("contentSizeBytes", 1048576)), headers);
        controller.sendPrivateMessage(
                principal, new ClipboardData(exact1MiBBase64, "image", Map.of("contentSizeBytes", 1048576)), headers);
        String vietnameseEscapedFilesJson = "{\"b\\u00e1o c\\u00e1o ti\\u1ebfng Vi\\u1ec7t.bin\": \"" + exact1MiBBase64 + "\"}";
        controller.sendPrivateMessage(
                principal, new ClipboardData(vietnameseEscapedFilesJson, "files", Map.of("contentSizeBytes", 1048576)), headers);
        verify(delivery, times(3)).send(eq("alice"), any(ClipboardData.class), eq(headers));

        // G1-01 metadata sanitization: 1.5 MiB in unknown key or string contentSizeBytes MUST NOT be forwarded
        clearInvocations(delivery);
        ArgumentCaptor<ClipboardData> metaCaptor = ArgumentCaptor.forClass(ClipboardData.class);
        controller.sendPrivateMessage(
                principal,
                new ClipboardData("abc", "text", Map.of("contentSizeBytes", 3, "evil", "A".repeat(1572864))),
                headers);
        controller.sendPrivateMessage(
                principal,
                new ClipboardData("abc", "text", Map.of("contentSizeBytes", "A".repeat(1572864))),
                headers);
        verify(delivery, times(2)).send(eq("alice"), metaCaptor.capture(), eq(headers));
        Map<String, Object> forwarded1 = metaCaptor.getAllValues().get(0).getMetadata();
        assertEquals(Map.of("contentSizeBytes", 3L), forwarded1);
        assertFalse(forwarded1.containsKey("evil"));
        Map<String, Object> forwarded2 = metaCaptor.getAllValues().get(1).getMetadata();
        assertTrue(forwarded2.isEmpty(), "Non-integral string contentSizeBytes must not be forwarded");
    }

    private static String encryptDesktopLegacyEnvelope(String plaintext) throws Exception {
        byte[] key = new byte[32];
        byte[] nonce = new byte[12];
        javax.crypto.Cipher cipher = javax.crypto.Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(javax.crypto.Cipher.ENCRYPT_MODE,
                new javax.crypto.spec.SecretKeySpec(key, "AES"),
                new javax.crypto.spec.GCMParameterSpec(128, nonce));
        byte[] out = cipher.doFinal(plaintext.getBytes(StandardCharsets.UTF_8));
        byte[] ct = java.util.Arrays.copyOfRange(out, 0, out.length - 16);
        byte[] tag = java.util.Arrays.copyOfRange(out, out.length - 16, out.length);
        // Exact Python Desktop json.dumps({"nonce": ..., "tag": ..., "ciphertext": ...}) format (5 spaces)
        return "{\"nonce\": \"" + Base64.getEncoder().encodeToString(nonce)
                + "\", \"tag\": \"" + Base64.getEncoder().encodeToString(tag)
                + "\", \"ciphertext\": \"" + Base64.getEncoder().encodeToString(ct) + "\"}";
    }

    @Test
    void legacyEncryptedEnvelopesDeliverExact1MiBAndReject1_5MiBForAllTypes() throws Exception {
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.isP2pEnabled()).thenReturn(false);
        when(props.getMaxMessageSizeInBytes()).thenReturn(1048576L); // 1 MiB
        when(props.getOverheadMaxMessageSizeInBytes()).thenReturn(4194304L); // 4 MiB wire cap
        P2SDeliveryService delivery = mock(P2SDeliveryService.class);

        ClipCascadeController controller = new ClipCascadeController(
                props, null, null, delivery, null, null, null, null, null, null, null, null, null,
                mock(AccountKeys.class), null, null, null, null, false);
        UserPrincipal up = new UserPrincipal(new Users("alice", "hash", "USER", true), null);
        Principal principal = new UsernamePasswordAuthenticationToken(up, null, up.getAuthorities());
        SimpMessageHeaderAccessor headers = SimpMessageHeaderAccessor.create();

        // 1. Exact 1 MiB image (Base64 has 2 '=' padding chars), encrypted via AES-GCM + Desktop json.dumps -> MUST deliver
        String img1MiB = Base64.getEncoder().encodeToString(new byte[1048576]);
        String encImg1MiB = encryptDesktopLegacyEnvelope(img1MiB);
        controller.sendPrivateMessage(
                principal, new ClipboardData(encImg1MiB, "image", Map.of("contentSizeBytes", 1048576)), headers);

        // 2. Exact 1 MiB single file with 200-char filename, encrypted -> MUST deliver
        String longName = "report_" + "x".repeat(189) + ".bin";
        String oneLongFileJson = "{\"" + longName + "\": \"" + img1MiB + "\"}";
        String encLongFile1MiB = encryptDesktopLegacyEnvelope(oneLongFileJson);
        controller.sendPrivateMessage(
                principal, new ClipboardData(encLongFile1MiB, "files", Map.of("contentSizeBytes", 1048576)), headers);

        // 3. Exact 1 MiB across 50 files with Vietnamese filenames (Python json.dumps Unicode escapes), encrypted -> MUST deliver
        StringBuilder vnFiles = new StringBuilder("{");
        int perFile = 1048576 / 50; // 20971 bytes each, remainder 26 bytes on last file
        for (int i = 0; i < 50; i++) {
            if (i > 0) vnFiles.append(", ");
            int sz = (i == 49) ? (1048576 - perFile * 49) : perFile;
            vnFiles.append("\"b\\u00e1o_c\\u00e1o_ti\\u1ebfng_Vi\\u1ec7t_").append(i).append(".bin\": \"")
                    .append(Base64.getEncoder().encodeToString(new byte[sz])).append('"');
        }
        vnFiles.append('}');
        String encVnFiles1MiB = encryptDesktopLegacyEnvelope(vnFiles.toString());
        controller.sendPrivateMessage(
                principal, new ClipboardData(encVnFiles1MiB, "files", Map.of("contentSizeBytes", 1048576)), headers);

        // 3b. Exact 1 MiB encrypted files with ~60 KB JSON framing (300 files x ~195-byte names) -> MUST deliver
        // (Fails immediately if subtracting MAX_LEGACY_FILES_FRAME_BYTES = 65536 is removed)
        StringBuilder largeFrameFiles = new StringBuilder("{");
        int files300Count = 300;
        int each300 = 1048576 / files300Count;
        for (int i = 0; i < files300Count; i++) {
            if (i > 0) largeFrameFiles.append(", ");
            int sz = (i == files300Count - 1) ? (1048576 - each300 * (files300Count - 1)) : each300;
            String fname = String.format("doc_%03d_%s.bin", i, "k".repeat(183));
            largeFrameFiles.append('"').append(fname).append("\": \"")
                    .append(Base64.getEncoder().encodeToString(new byte[sz])).append('"');
        }
        largeFrameFiles.append('}');
        String enc60KBFrame1MiB = encryptDesktopLegacyEnvelope(largeFrameFiles.toString());
        controller.sendPrivateMessage(
                principal, new ClipboardData(enc60KBFrame1MiB, "files", Map.of("contentSizeBytes", 1048576)), headers);

        verify(delivery, times(4)).send(eq("alice"), any(ClipboardData.class), eq(headers));
        clearInvocations(delivery);

        // 4. 1.5 MiB encrypted envelopes for ALL THREE types (text, image, files) MUST be rejected
        String encText1_5MiB = encryptDesktopLegacyEnvelope("t".repeat(1572864));
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(encText1_5MiB, "text", Map.of("contentSizeBytes", 1)), headers));

        String img1_5MiB = Base64.getEncoder().encodeToString(new byte[1572864]);
        String encImg1_5MiB = encryptDesktopLegacyEnvelope(img1_5MiB);
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(encImg1_5MiB, "image", Map.of("contentSizeBytes", 1)), headers));

        String files1_5MiB = "{\"big.bin\": \"" + img1_5MiB + "\"}";
        String encFiles1_5MiB = encryptDesktopLegacyEnvelope(files1_5MiB);
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(
                principal, new ClipboardData(encFiles1_5MiB, "files", Map.of("contentSizeBytes", 1)), headers));

        verifyNoInteractions(delivery);
    }

    @Test
    void encryptedFrameAtExactRecipientLimitWithLongFilenamesHeaderIsDelivered() throws Exception {
        P2SDeliveryService delivery = mock(P2SDeliveryService.class);
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.getMaxMessageSizeInBytes()).thenReturn(1048576L);
        when(props.getOverheadMaxMessageSizeInBytes()).thenReturn(2097152L);

        BinaryClipboardController controller = new BinaryClipboardController(delivery, MAPPER, props, mock(AccountKeys.class));
        Principal principal = () -> "alice";
        SimpMessageHeaderAccessor headers = SimpMessageHeaderAccessor.create();

        // Actual content = 1000 bytes (exact recipient limit), inner header = 4000 bytes of long filenames
        byte[] encryptedPayload = buildEncryptedInnerPayload(12, 8 + 4000 + 1000);
        byte[] frame = buildCcb1Frame(
                "{\"type\":\"files\",\"encrypted\":true,\"metadata\":{\"contentSizeBytes\":1000}}",
                encryptedPayload);
        controller.send(principal, frame, headers);
        // effectiveContentSize must remain 1000 (not inflated to 4973) so recipient with 1000B limit receives it
        verify(delivery, times(1)).sendBinary(eq("alice"), eq(frame), eq(1000L), eq(headers));
    }

    @Test
    void debugLoggingDoesNotLeakClipboardOrPasswordMarkers() {
        Logger pkgLogger = (Logger) LoggerFactory.getLogger("com.acme.clipcascade");
        Level prevLevel = pkgLogger.getLevel();
        ListAppender<ILoggingEvent> appender = new ListAppender<>();
        appender.start();
        pkgLogger.addAppender(appender);
        pkgLogger.setLevel(Level.DEBUG);
        try {
            ClipCascadeProperties props = mock(ClipCascadeProperties.class);
            when(props.isP2pEnabled()).thenReturn(false);
            when(props.getMaxMessageSizeInBytes()).thenReturn(1048576L);
            when(props.getOverheadMaxMessageSizeInBytes()).thenReturn(2097152L);
            P2SDeliveryService delivery = mock(P2SDeliveryService.class);
            FacadeUserService facade = mock(FacadeUserService.class);
            com.acme.clipcascade.service.UserService mockUserService = mock(com.acme.clipcascade.service.UserService.class);
            when(mockUserService.verifyPassword(eq("alice"), anyString())).thenReturn(true);
            when(facade.updatePassword(eq("alice"), anyString(), any())).thenReturn(new Users("alice", "h", "USER", true));

            ClipCascadeController controller = new ClipCascadeController(
                    props, facade, mockUserService, delivery, null, null, null, null, null, null, null,
                    new com.acme.clipcascade.service.PasswordChangeRateLimiter(), null,
                    mock(AccountKeys.class), mock(AccountKeyService.class), null, null, null, false);
            UserPrincipal up = new UserPrincipal(new Users("alice", "hash", "USER", true), null);
            Principal principal = new UsernamePasswordAuthenticationToken(up, null, up.getAuthorities());

            String clipMarker = "CLIPCASCADE_SECRET_MARKER_12345";
            String passMarker = "SESSION_SECRET_MARKER_67890";
            controller.sendPrivateMessage(principal, new ClipboardData(clipMarker, "text", Map.of("contentSizeBytes", clipMarker.length())), SimpMessageHeaderAccessor.create());
            controller.updatePassword(up, new MockHttpSession(),
                    MAPPER.valueToTree(Map.of("currentPassword", "CURRENT_SECRET_MARKER", "newPassword", passMarker)));

            for (ILoggingEvent ev : appender.list) {
                String msg = ev.getFormattedMessage();
                assertFalse(msg.contains(clipMarker), "Clipboard marker leaked to DEBUG log");
                assertFalse(msg.contains(passMarker), "Password marker leaked to DEBUG log");
            }
        } finally {
            pkgLogger.detachAppender(appender);
            pkgLogger.setLevel(prevLevel);
        }
    }

    // ==================== G1-07: Real P2P Spoofing Regression Test ====================

    private static String extractAssignedPeerId(WebSocketSession session) throws Exception {
        ArgumentCaptor<WebSocketMessage<?>> captor = ArgumentCaptor.forClass(WebSocketMessage.class);
        verify(session, atLeastOnce()).sendMessage(captor.capture());
        for (WebSocketMessage<?> msg : captor.getAllValues()) {
            if (msg instanceof TextMessage tm) {
                JsonNode node = MAPPER.readTree(tm.getPayload());
                if ("ASSIGNED_ID".equals(node.path("type").asText())) {
                    return node.path("peerId").asText();
                }
            }
        }
        fail("ASSIGNED_ID was not sent to session " + session.getId());
        return null;
    }

    @Test
    void p2pSignalingDeliversValidOfferAndBlocksSpoofedFromPeerId() throws Exception {
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.getMaxWsGlobalConnections()).thenReturn(-1L);
        when(props.getMaxWsConnectionsPerUser()).thenReturn(-1L);
        when(props.getP2pSignalingRateLimitPerSec()).thenReturn(-1);

        P2PWebSocketHandler handler = new P2PWebSocketHandler(MAPPER, props);
        Principal principal = () -> "alice";

        WebSocketSession s1 = mock(WebSocketSession.class);
        WebSocketSession s2 = mock(WebSocketSession.class);
        WebSocketSession s3 = mock(WebSocketSession.class);
        for (var entry : List.of(Map.entry(s1, "s1"), Map.entry(s2, "s2"), Map.entry(s3, "s3"))) {
            when(entry.getKey().getId()).thenReturn(entry.getValue());
            when(entry.getKey().getPrincipal()).thenReturn(principal);
            when(entry.getKey().isOpen()).thenReturn(true);
        }

        handler.afterConnectionEstablished(s1);
        String peer1 = extractAssignedPeerId(s1);
        handler.afterConnectionEstablished(s2);
        String peer2 = extractAssignedPeerId(s2);
        handler.afterConnectionEstablished(s3);
        String peer3 = extractAssignedPeerId(s3);

        reset(s1, s2, s3);
        for (var entry : List.of(Map.entry(s1, "s1"), Map.entry(s2, "s2"), Map.entry(s3, "s3"))) {
            when(entry.getKey().getId()).thenReturn(entry.getValue());
            when(entry.getKey().getPrincipal()).thenReturn(principal);
            when(entry.getKey().isOpen()).thenReturn(true);
        }

        // 1. Positive control: valid OFFER from s1 (peer1) -> s2 (peer2) MUST be delivered
        String validOffer = "{\"type\":\"OFFER\",\"fromPeerId\":\"" + peer1 + "\",\"toPeerId\":\"" + peer2 + "\",\"offer\":{}}";
        handler.handleMessage(s1, new TextMessage(validOffer));
        verify(s2, times(1)).sendMessage(any(TextMessage.class));
        clearInvocations(s2);

        // 2. Spoofed OFFER: s3 (peer3) impersonates peer1 targeting real peer2 MUST be dropped
        // (Removing fromPeerId validation causes this assertion to FAIL)
        String spoofedText = "{\"type\":\"OFFER\",\"fromPeerId\":\"" + peer1 + "\",\"toPeerId\":\"" + peer2 + "\",\"offer\":{}}";
        handler.handleMessage(s3, new TextMessage(spoofedText));
        handler.handleMessage(s3, new BinaryMessage(spoofedText.getBytes(StandardCharsets.UTF_8)));

        // 3. Self-targeting, null, missing, number, boolean, array, object fromPeerId MUST be dropped
        for (String bad : List.of(
                "{\"type\":\"OFFER\",\"fromPeerId\":\"" + peer1 + "\",\"toPeerId\":\"" + peer1 + "\"}",
                "{\"type\":\"OFFER\",\"fromPeerId\":null,\"toPeerId\":\"" + peer2 + "\"}",
                "{\"type\":\"OFFER\",\"toPeerId\":\"" + peer2 + "\"}",
                "{\"type\":\"OFFER\",\"fromPeerId\":123,\"toPeerId\":\"" + peer2 + "\"}",
                "{\"type\":\"OFFER\",\"fromPeerId\":true,\"toPeerId\":\"" + peer2 + "\"}",
                "{\"type\":\"OFFER\",\"fromPeerId\":[],\"toPeerId\":\"" + peer2 + "\"}",
                "{\"type\":\"OFFER\",\"fromPeerId\":{},\"toPeerId\":\"" + peer2 + "\"}"
        )) {
            handler.handleMessage(s1, new TextMessage(bad));
        }
        verify(s1, never()).sendMessage(any());
        verify(s2, never()).sendMessage(any());
        assertNotEquals(peer1, peer3);
    }

    // ==================== G1-08: Shared Cross-Language Fixtures ====================

    @Test
    void sharedCrossLanguageProtocolFixturesMatchExpectedResults() throws Exception {
        Path fixtures = Path.of("..", "..", "ClipCascade_Desktop", "src", "tests", "shared_protocol_fixtures.json");
        JsonNode root = MAPPER.readTree(Files.readString(fixtures, StandardCharsets.UTF_8));

        P2SDeliveryService delivery = mock(P2SDeliveryService.class);
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.getMaxMessageSizeInBytes()).thenReturn(1048576L);
        when(props.getOverheadMaxMessageSizeInBytes()).thenReturn(2097152L);
        BinaryClipboardController controller = new BinaryClipboardController(delivery, MAPPER, props, mock(AccountKeys.class));
        Principal principal = () -> "alice";
        SimpMessageHeaderAccessor headers = SimpMessageHeaderAccessor.create();

        for (JsonNode item : root.get("frame_header_cases")) {
            String id = item.get("id").asText();
            String hdrJson = item.get("header_json").asText();
            boolean expectedValid = item.get("expected_valid").asBoolean();
            byte[] frame = buildCcb1Frame(hdrJson, buildEncryptedInnerPayload(12, 3));
            if (expectedValid) {
                assertDoesNotThrow(() -> controller.send(principal, frame, headers), "Case must pass: " + id);
            } else {
                assertThrows(IllegalArgumentException.class, () -> controller.send(principal, frame, headers), "Case must fail: " + id);
            }
        }
    }
}

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@TestPropertySource(properties = {
        "spring.datasource.url=jdbc:h2:mem:clipcascade_p2p_test;DB_CLOSE_DELAY=-1;MODE=PostgreSQL",
        "app.p2p.enabled=true",
        "CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026"
})
class ClipCascadeP2PContextTests {
    @Test
    void contextLoadsInP2PMode() {
    }
}

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@TestPropertySource(properties = {
        "CC_SERVER_LOGGING_LEVEL=DEBUG",
        "spring.datasource.url=jdbc:h2:mem:clipcascade_g106_debug_test;DB_CLOSE_DELAY=-1;MODE=PostgreSQL",
        "app.p2p.enabled=false",
        "CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026"
})
class SpringDebugLoggingLeakageTests {

    @LocalServerPort
    private int port;

    @Autowired
    private MessageDigest shaPasswordEncoder;

    @Autowired
    private ObjectMapper objectMapper;

    @Test
    void realSpringWithDebugLoggingDoesNotLeakStompOrUpdatePasswordMarkersToRootLogger() throws Exception {
        Logger rootLogger = (Logger) LoggerFactory.getLogger(org.slf4j.Logger.ROOT_LOGGER_NAME);
        ListAppender<ILoggingEvent> rootAppender = new ListAppender<>();
        rootAppender.start();
        rootLogger.addAppender(rootAppender);

        String clipMarker = "G106_CLIPBOARD_SECRET_MARKER_12345";
        String passMarker = "G106_PASSWORD_SECRET_MARKER_67890";

        try {
            // Confirm CC_SERVER_LOGGING_LEVEL=DEBUG actually took effect on org.springframework
            Logger springLogger = (Logger) LoggerFactory.getLogger("org.springframework");
            assertEquals(Level.DEBUG, springLogger.getEffectiveLevel(),
                    "CC_SERVER_LOGGING_LEVEL=DEBUG must activate DEBUG on org.springframework");

            CookieManager cookies = new CookieManager();
            HttpClient client = HttpClient.newBuilder()
                    .cookieHandler(cookies)
                    .followRedirects(HttpClient.Redirect.NEVER)
                    .build();

            String baseUrl = "http://localhost:" + port;

            // 1. Fetch login page & CSRF token
            HttpResponse<String> loginPage = client.send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/login")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, loginPage.statusCode());
            Matcher csrfMatcher = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"").matcher(loginPage.body());
            assertTrue(csrfMatcher.find(), "CSRF token must be present in /login HTML");
            String loginCsrf = csrfMatcher.group(1);

            // 2. Authenticate via real POST /login
            String preHashedDefault = HashingUtility.preHashPassword(
                    "TestAdminInitPass#2026", shaPasswordEncoder);
            String form = "username=admin&password="
                    + URLEncoder.encode(preHashedDefault, StandardCharsets.UTF_8)
                    + "&_csrf=" + URLEncoder.encode(loginCsrf, StandardCharsets.UTF_8);
            HttpResponse<String> loginResp = client.send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/login"))
                            .header("Content-Type", "application/x-www-form-urlencoded")
                            .POST(HttpRequest.BodyPublishers.ofString(form))
                            .build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(302, loginResp.statusCode());
            String location = loginResp.headers().firstValue("Location").orElse("");
            assertFalse(location.contains("error"), "Login failed, redirected to: " + location);

            // 3. Extract JSESSIONID cookie & authenticated CSRF token
            HttpResponse<String> csrfResp = client.send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/csrf-token")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, csrfResp.statusCode());
            JsonNode csrfJson = objectMapper.readTree(csrfResp.body());
            String csrfHeader = csrfJson.get("headerName").asText();
            String csrfToken = csrfJson.get("token").asText();

            String cookieHeader = cookies.getCookieStore().getCookies().stream()
                    .map(c -> c.getName() + "=" + c.getValue())
                    .reduce((a, b) -> a + "; " + b)
                    .orElse("");
            assertTrue(cookieHeader.contains("JSESSIONID="), "Authenticated JSESSIONID cookie required");

            // 4. Send clipMarker over real STOMP /clipsocket -> /app/cliptext
            WebSocketStompClient stompClient = new WebSocketStompClient(new StandardWebSocketClient());
            stompClient.setMessageConverter(new MappingJackson2MessageConverter());
            WebSocketHttpHeaders wsHeaders = new WebSocketHttpHeaders();
            wsHeaders.add("Cookie", cookieHeader);
            StompSession stompSession = stompClient
                    .connectAsync("ws://localhost:" + port + "/clipsocket", wsHeaders, new StompSessionHandlerAdapter() {})
                    .get(10, TimeUnit.SECONDS);
            try {
                CountDownLatch receivedLatch = new CountDownLatch(1);
                stompSession.subscribe("/user/queue/cliptext", new StompFrameHandler() {
                    @Override
                    public java.lang.reflect.Type getPayloadType(StompHeaders headers) {
                        return Map.class;
                    }

                    @Override
                    public void handleFrame(StompHeaders headers, Object payload) {
                        receivedLatch.countDown();
                    }
                });
                ClipboardData clipData = new ClipboardData(
                        clipMarker, "text", Map.of("contentSizeBytes", clipMarker.length()));
                stompSession.send("/app/cliptext", clipData);
                assertTrue(receivedLatch.await(10, TimeUnit.SECONDS),
                        "STOMP /app/cliptext message must be processed by real broker & controller");
            } finally {
                stompSession.disconnect();
                stompClient.stop();
            }

            // 5. Send passMarker over real HTTP PUT /update-password
            // (If logging.level.org.springframework.web=INFO is removed, RequestResponseBodyMethodProcessor
            // logs 'Read "application/json" to [{currentPassword=..., newPassword=G106_PASSWORD_SECRET_MARKER_67890}]' to ROOT logger!)
            String updateBody = objectMapper.writeValueAsString(Map.of(
                    "currentPassword", preHashedDefault,
                    "newPassword", passMarker));
            HttpResponse<String> pwResp = client.send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/update-password"))
                            .header("Content-Type", "application/json")
                            .header(csrfHeader, csrfToken)
                            .PUT(HttpRequest.BodyPublishers.ofString(updateBody))
                            .build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, pwResp.statusCode(), "PUT /update-password must succeed");

            // 6. Detach appender and snapshot captured events safely before iterating
            rootLogger.detachAppender(rootAppender);
            List<ILoggingEvent> capturedEvents;
            synchronized (rootAppender) {
                capturedEvents = new java.util.ArrayList<>(rootAppender.list);
            }
            for (ILoggingEvent ev : capturedEvents) {
                String msg = ev.getFormattedMessage();
                assertFalse(msg.contains(clipMarker),
                        "Clipboard marker leaked to ROOT logger via " + ev.getLoggerName() + ": " + msg);
                assertFalse(msg.contains(passMarker),
                        "Password marker leaked to ROOT logger via " + ev.getLoggerName() + ": " + msg);
                assertFalse(msg.contains(preHashedDefault),
                        "Current password hash leaked to ROOT logger via " + ev.getLoggerName() + ": " + msg);
            }
        } finally {
            rootLogger.detachAppender(rootAppender);
            rootAppender.stop();
        }
    }
}
