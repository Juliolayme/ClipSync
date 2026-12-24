package com.acme.ClipCascade;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.Principal;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.springframework.messaging.simp.SimpMessageHeaderAccessor;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.P2PWebSocketHandler;
import com.acme.clipcascade.controller.BinaryClipboardController;
import com.acme.clipcascade.model.ClipboardData;
import com.acme.clipcascade.service.P2SDeliveryService;
import com.fasterxml.jackson.databind.ObjectMapper;

class SecurityHardeningTests {

    @Test
    void clipboardDataToStringRedactsPayload() {
        ClipboardData data = new ClipboardData("SUPER_SECRET_PASSWORD_123", "text", Map.of("contentSizeBytes", 25));
        String rendered = data.toString();
        assertFalse(rendered.contains("SUPER_SECRET_PASSWORD_123"), "Clipboard payload must not appear in toString()");
        assertTrue(rendered.contains("REDACTED"));
        assertTrue(rendered.contains("len=25"));
    }

    @Test
    void binaryClipboardControllerRejectsOversizedAndMalformedFrames() throws Exception {
        P2SDeliveryService delivery = mock(P2SDeliveryService.class);
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.getMaxMessageSizeInBytes()).thenReturn(1024L);

        BinaryClipboardController controller = new BinaryClipboardController(delivery, new ObjectMapper(), props);
        Principal principal = () -> "alice";
        SimpMessageHeaderAccessor headers = SimpMessageHeaderAccessor.create();

        // Bad magic
        assertThrows(IllegalArgumentException.class,
                () -> controller.send(principal, "BAD!1234".getBytes(StandardCharsets.UTF_8), headers));

        // Oversized contentSizeBytes (> 1024)
        byte[] headerJson = "{\"type\":\"text\",\"encrypted\":true,\"metadata\":{\"contentSizeBytes\":2048}}"
                .getBytes(StandardCharsets.UTF_8);
        ByteBuffer buf = ByteBuffer.allocate(8 + headerJson.length);
        buf.putInt(0x43434231);
        buf.putInt(headerJson.length);
        buf.put(headerJson);

        assertThrows(IllegalArgumentException.class,
                () -> controller.send(principal, buf.array(), headers));
        verifyNoInteractions(delivery);
    }

    @Test
    void p2pWebSocketHandlerDropsSpoofedFromPeerId() throws Exception {
        ObjectMapper mapper = new ObjectMapper();
        ClipCascadeProperties props = mock(ClipCascadeProperties.class);
        when(props.getMaxWsGlobalConnections()).thenReturn(-1L);
        when(props.getMaxWsConnectionsPerUser()).thenReturn(-1L);
        when(props.getP2pSignalingRateLimitPerSec()).thenReturn(-1);

        P2PWebSocketHandler handler = new P2PWebSocketHandler(mapper, props);

        WebSocketSession alice1 = mock(WebSocketSession.class);
        WebSocketSession alice2 = mock(WebSocketSession.class);
        Principal principal = () -> "alice";
        when(alice1.getId()).thenReturn("s1");
        when(alice2.getId()).thenReturn("s2");
        when(alice1.getPrincipal()).thenReturn(principal);
        when(alice2.getPrincipal()).thenReturn(principal);
        when(alice1.isOpen()).thenReturn(true);
        when(alice2.isOpen()).thenReturn(true);

        handler.afterConnectionEstablished(alice1);
        handler.afterConnectionEstablished(alice2);
        reset(alice1, alice2);
        when(alice1.getId()).thenReturn("s1");
        when(alice2.getId()).thenReturn("s2");
        when(alice1.getPrincipal()).thenReturn(principal);
        when(alice2.getPrincipal()).thenReturn(principal);
        when(alice1.isOpen()).thenReturn(true);
        when(alice2.isOpen()).thenReturn(true);

        // Send OFFER with spoofed fromPeerId; must be dropped and not forwarded to s2
        String spoofed = "{\"type\":\"OFFER\",\"fromPeerId\":\"spoofed-peer-id\",\"toPeerId\":\"any\",\"offer\":{}}";
        handler.handleMessage(alice1, new TextMessage(spoofed));
        verify(alice2, never()).sendMessage(any());
    }
}
