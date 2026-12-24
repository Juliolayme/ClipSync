package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.Principal;
import java.util.Base64;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.messaging.simp.SimpMessageHeaderAccessor;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.test.context.TestPropertySource;
import org.springframework.web.socket.BinaryMessage;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.P2PWebSocketHandler;
import com.acme.clipcascade.controller.BinaryClipboardController;
import com.acme.clipcascade.controller.ClipCascadeController;
import com.acme.clipcascade.model.ClipboardData;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.P2SDeliveryService;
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

        BinaryClipboardController controller = new BinaryClipboardController(delivery, MAPPER, props);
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

        BinaryClipboardController controller = new BinaryClipboardController(delivery, MAPPER, props);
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
                props, null, null, delivery, null, null, null, null, null, null, null);
        UserPrincipal up = new UserPrincipal(new Users("alice", "hash", "USER", true));
        Principal principal = new UsernamePasswordAuthenticationToken(up, null, up.getAuthorities());
        SimpMessageHeaderAccessor headers = SimpMessageHeaderAccessor.create();

        // Declares 5 bytes, sends 100 bytes Base64 image
        String b64Over = Base64.getEncoder().encodeToString(new byte[100]);
        ClipboardData spoofed = new ClipboardData(b64Over, "image", Map.of("contentSizeBytes", 5));
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(principal, spoofed, headers));

        // Missing metadata, sends 100 bytes plain text
        ClipboardData noMeta = new ClipboardData("x".repeat(100), "text", null);
        assertThrows(IllegalArgumentException.class, () -> controller.sendPrivateMessage(principal, noMeta, headers));

        verifyNoInteractions(delivery);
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
        BinaryClipboardController controller = new BinaryClipboardController(delivery, MAPPER, props);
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
        "app.p2p.enabled=true"
})
class ClipCascadeP2PContextTests {
    @Test
    void contextLoadsInP2PMode() {
    }
}
