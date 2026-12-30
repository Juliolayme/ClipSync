package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.isA;
import static org.mockito.Mockito.*;

import java.nio.ByteBuffer;
import java.time.Clock;
import java.time.Duration;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.socket.BinaryMessage;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.PingMessage;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.config.TrafficBudget;
import com.acme.clipcascade.service.SignedInDevices;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/** What cannot be timed on a running server. The rest is in FileSharingTests. */
class FileShareWebSocketHandlerTests {

    private static final ObjectMapper MAPPER = new ObjectMapper();

    private FileShareWebSocketHandler handler;

    @AfterEach
    void stop() {
        handler.shutdown();
    }

    private void start(long relayLimitBytes) {
        ClipCascadeProperties properties = mock(ClipCascadeProperties.class);
        when(properties.getMaxWsGlobalConnections()).thenReturn(-1L);
        when(properties.getMaxWsConnectionsPerUser()).thenReturn(-1L);
        when(properties.getFileRelayLimitInBytes()).thenReturn(relayLimitBytes);
        handler = new FileShareWebSocketHandler(properties, new TrafficBudget(-1, 0, Clock.systemUTC(), null),
                mock(SignedInDevices.class));
    }

    private class Device {
        private final WebSocketSession session = mock(WebSocketSession.class);
        private final BlockingQueue<WebSocketMessage<?>> received = new LinkedBlockingQueue<>();
        private volatile CountDownLatch stuck = new CountDownLatch(0);
        private final String id;

        Device() throws Exception {
            when(session.getId()).thenReturn(UUID.randomUUID().toString());
            when(session.getPrincipal()).thenReturn(() -> "lan");
            when(session.isOpen()).thenReturn(true);
            doAnswer(call -> {
                stuck.await();
                WebSocketMessage<?> message = call.getArgument(0);
                if (message instanceof BinaryMessage binary) { // Emptied by sending it, as Tomcat does.
                    binary.getPayload().position(binary.getPayload().limit());
                }
                return received.add(message);
            }).when(session).sendMessage(any());
            handler.afterConnectionEstablished(session);
            handler.handleMessage(session, new TextMessage("{\"type\":\"HELLO\",\"version\":1,\"kind\":\"linux\"}"));
            id = next("WELCOME").get("id").asText();
        }

        JsonNode next(String type) throws Exception {
            for (WebSocketMessage<?> message; (message = received.poll(10, TimeUnit.SECONDS)) != null;) {
                if (message instanceof TextMessage text) {
                    JsonNode frame = MAPPER.readTree(text.getPayload());
                    if (type.equals(frame.get("type").asText())) {
                        return frame;
                    }
                }
            }
            return fail("no " + type);
        }

        void relay(Device to, int bytes) throws Exception {
            UUID target = UUID.fromString(to.id);
            handler.handleMessage(session, new BinaryMessage(ByteBuffer.allocate(32 + bytes)
                    .putLong(target.getMostSignificantBits()).putLong(target.getLeastSignificantBits())
                    .rewind()));
        }

        long records() {
            return received.stream().filter(BinaryMessage.class::isInstance).count();
        }
    }

    @Test
    void aStuckDeviceHoldsUpNobodyAndIsClosedWhenItsBufferIsFull() throws Exception {
        start(-1);
        Device sender = new Device();
        Device stuck = new Device();
        Device other = new Device();
        while (sender.next("DEVICES").get("devices").size() != 3) {
            // Until everybody is there.
        }
        stuck.stuck = new CountDownLatch(1);

        assertTimeoutPreemptively(Duration.ofSeconds(10), () -> {
            for (int i = 0; i < 7; i++) {
                sender.relay(stuck, 1 << 20);
                sender.relay(other, 1 << 20);
            }
            verify(stuck.session, never()).close(any());
            sender.relay(stuck, 1 << 20);
            sender.relay(stuck, 1 << 20);
        });
        verify(stuck.session, timeout(10_000)).close(argThat((CloseStatus status) -> status.getCode() == 1013));
        assertFalse(sender.next("DEVICES").toString().contains(stuck.id));
        stuck.stuck.countDown();

        // What was written no longer counts: a device that reads never fills its buffer.
        for (int i = 7; i < 30; i++) {
            sender.relay(other, 1 << 20);
            for (int wait = 0; wait < 100 && other.records() <= i; wait++) {
                Thread.sleep(50);
            }
            assertEquals(i + 1, other.records());
        }
        verify(other.session, never()).close(any());
        assertTrue(stuck.records() <= 1, "the rest was thrown away");
    }

    @Test
    void nothingIsRelayedWhenTheLimitIsZero() throws Exception {
        start(0);
        Device sender = new Device();
        Device receiver = new Device();
        sender.relay(receiver, 1);
        assertEquals(0, sender.next("RELAY_REFUSED").get("limitBytes").asLong());
        assertEquals(0, receiver.records());
    }

    @Test
    void onlyDevicesThatStillAnswerAreKept() throws Exception {
        start(0);
        Device silent = new Device();
        Device alive = new Device();
        Map<?, ?> connections = (Map<?, ?>) ReflectionTestUtils.getField(handler, "connections");
        Object connection = connections.get(silent.session.getId());
        ReflectionTestUtils.setField(connection, "lastSeen", System.nanoTime() - Duration.ofSeconds(121).toNanos());

        handler.sendAndCheckHeartbeats();
        verify(silent.session, timeout(10_000)).close(CloseStatus.GOING_AWAY);
        verify(alive.session, timeout(10_000)).sendMessage(isA(PingMessage.class));
        verify(alive.session, never()).close(any());
    }
}
