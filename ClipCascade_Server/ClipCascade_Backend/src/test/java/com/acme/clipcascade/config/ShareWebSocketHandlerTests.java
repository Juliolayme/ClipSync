package com.acme.clipcascade.config;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.*;

import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.socket.BinaryMessage;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/** What visitors of the Share page can and cannot do. The rest is in ShareTests, on a running server. */
class ShareWebSocketHandlerTests {

    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final long PLENTY = 1L << 40;

    private final AtomicLong now = new AtomicLong(5);
    private ShareWebSocketHandler handler;

    @AfterEach
    void stop() {
        handler.shutdown();
    }

    private void start(long guestRelay, long accountRelay) {
        start(guestRelay, accountRelay, 1_000, PLENTY);
    }

    private void start(long guestRelay, long accountRelay, int maxSockets, long maxHeldBytes) {
        ClipCascadeProperties properties = mock(ClipCascadeProperties.class);
        when(properties.getShareGuestRelayLimitInBytes()).thenReturn(guestRelay);
        when(properties.getFileRelayLimitInBytes()).thenReturn(accountRelay);
        handler = new ShareWebSocketHandler(new ShareLimits(properties), now::get, maxSockets, maxHeldBytes);
    }

    private void pass(long seconds) {
        now.addAndGet(TimeUnit.SECONDS.toNanos(seconds));
        handler.endWhatTookTooLong();
    }

    private long held() {
        return ((AtomicLong) ReflectionTestUtils.getField(handler, "heldBytes")).get();
    }

    /** Also what is just being written. */
    private void allMemoryIsGivenBack() throws Exception {
        for (int i = 0; i < 100 && held() != 0; i++) {
            Thread.sleep(50);
        }
        assertEquals(0, held());
    }

    private class Visitor {
        private final WebSocketSession session = mock(WebSocketSession.class);
        private final BlockingQueue<JsonNode> texts = new LinkedBlockingQueue<>();
        private final BlockingQueue<byte[]> records = new LinkedBlockingQueue<>();
        private volatile CountDownLatch stuck = new CountDownLatch(0);

        Visitor(String address, String username) throws Exception {
            Map<String, Object> attributes = new HashMap<>(Map.of(ShareHandshake.ADDRESS, address));
            if (username != null) {
                attributes.put(ShareHandshake.USERNAME, username);
            }
            when(session.getId()).thenReturn(UUID.randomUUID().toString());
            when(session.getAttributes()).thenReturn(attributes);
            when(session.isOpen()).thenReturn(true);
            doAnswer(call -> {
                stuck.await();
                WebSocketMessage<?> message = call.getArgument(0);
                if (message instanceof BinaryMessage binary) {
                    byte[] bytes = new byte[binary.getPayload().remaining()];
                    binary.getPayload().get(bytes); // Emptied by sending it, as Tomcat does.
                    records.add(bytes);
                } else if (message instanceof TextMessage text) {
                    texts.add(MAPPER.readTree(text.getPayload()));
                }
                return null;
            }).when(session).sendMessage(any());
            handler.afterConnectionEstablished(session);
        }

        Visitor(String address) throws Exception {
            this(address, null);
        }

        Visitor say(String text) throws Exception {
            handler.handleMessage(session, new TextMessage(text));
            return this;
        }

        Visitor signal(String body) throws Exception {
            return say("{\"type\":\"SIGNAL\",\"body\":" + body + "}");
        }

        JsonNode host() throws Exception {
            return say("{\"type\":\"HOST\",\"version\":1}").next("ROOM");
        }

        Visitor join(String field, String value) throws Exception {
            return say("{\"type\":\"JOIN\",\"version\":1,\"" + field + "\":\"" + value + "\"}");
        }

        void relay(int bytes) throws Exception {
            handler.handleMessage(session, new BinaryMessage(new byte[bytes]));
        }

        /** Exactly the next text, so that nothing unexpected goes by unseen. */
        JsonNode next(String type) throws Exception {
            JsonNode frame = texts.poll(10, TimeUnit.SECONDS);
            assertNotNull(frame, "no " + type);
            assertEquals(type, frame.get("type").asText());
            return frame;
        }

        void nothing() throws Exception {
            Thread.sleep(50);
            assertTrue(texts.isEmpty(), texts.toString());
            assertTrue(records.isEmpty());
        }

        void closedWith(int code) throws Exception {
            verify(session, timeout(10_000)).close(argThat((CloseStatus status) -> status.getCode() == code));
        }

        void isOpen() throws Exception {
            verify(session, never()).close(any());
            verify(session, never()).close();
        }

        void hangUp() {
            handler.afterConnectionClosed(session, CloseStatus.NORMAL);
        }
    }

    private record Pair(Visitor host, Visitor guest) {
    }

    private Pair pair(Visitor host, Visitor guest, long relayLimit) throws Exception {
        guest.join("id", host.host().get("id").asText());
        for (Visitor visitor : List.of(host, guest)) {
            assertEquals(relayLimit, visitor.next("PEER").get("relayLimitBytes").asLong());
        }
        return new Pair(host, guest);
    }

    @Test
    void twoVisitorsPairWithDigitsOrIdAndReachEachOtherOnly() throws Exception {
        start(0, 0);
        for (String field : List.of("code", "id")) {
            Visitor host = new Visitor("a");
            Visitor guest = new Visitor("b");
            Visitor late = new Visitor("c");
            JsonNode room = host.host();
            assertEquals(600, room.get("expiresInSeconds").asInt());
            guest.join(field, room.get(field).asText());
            assertEquals("{\"type\":\"PEER\",\"relayLimitBytes\":0}".length(), host.next("PEER").toString().length());
            guest.next("PEER");
            late.join("code", room.get("code").asText()).next("NO_ROOM");
            late.join("id", room.get("id").asText()).next("NO_ROOM");

            guest.signal("{\"op\":\"hello\",\"name\":\"Máy 🙂\"}");
            assertEquals("Máy 🙂", host.next("SIGNAL").path("body").path("name").asText());
            host.signal("[1,null]");
            assertEquals("{\"type\":\"SIGNAL\",\"body\":[1,null]}".length(), guest.next("SIGNAL").toString().length());
            late.signal("1");
            host.say("{\"type\":\"HOST\",\"version\":1}").join("code", "123456");
            for (Visitor visitor : List.of(host, guest, late)) {
                visitor.nothing();
            }

            Visitor leaving = field.equals("id") ? host : guest;
            Visitor staying = field.equals("id") ? guest : host;
            leaving.say("{\"type\":\"LEAVE\"}");
            staying.next("LEFT");
            staying.signal("1");
            leaving.nothing();
            staying.host();
            staying.hangUp();
            leaving.nothing();
        }
    }

    @Test
    void closingTheSocketIsLeavingToo() throws Exception {
        start(0, 0);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), 0);
        pair.host.hangUp();
        pair.guest.next("LEFT");
    }

    @Test
    void aGuestWhoIsSentAwayIsOutAndTheNextOneNeedsTheNewCode() throws Exception {
        start(0, 0);
        Visitor host = new Visitor("a");
        Visitor guest = new Visitor("b");
        host.say("{\"type\":\"REJECT\"}").nothing();
        JsonNode room = host.host();
        host.say("{\"type\":\"REJECT\"}").nothing();
        guest.join("code", room.get("code").asText()).next("PEER");
        host.next("PEER");
        guest.say("{\"type\":\"REJECT\"}").nothing();
        host.say("{\"type\":\"REJECT\"}");
        guest.next("REJECTED");
        JsonNode next = host.next("ROOM");
        assertNotEquals(room.get("id"), next.get("id"));
        guest.signal("1").signal("2");
        host.nothing();
        guest.join("id", room.get("id").asText()).next("NO_ROOM");
        guest.join("id", next.get("id").asText()).next("PEER");
        host.next("PEER");
    }

    @Test
    void whoeverWaitsTooLongIsToldOrClosed() throws Exception {
        start(0, 0);
        Visitor silent = new Visitor("a");
        Visitor wrong = new Visitor("b");
        Visitor host = new Visitor("c");
        host.host();
        Pair pair = pair(new Visitor("d"), new Visitor("e"), 0);
        pass(29);
        wrong.join("code", "nothing").next("NO_ROOM");
        silent.isOpen();
        pass(1);
        silent.closedWith(1008);
        wrong.closedWith(1008);
        pass(569);
        host.nothing();
        pass(1);
        host.next("EXPIRED");
        host.isOpen();
        host.host();
        pass(599);
        host.isOpen();
        pass(1);
        host.next("EXPIRED");
        pass(30);
        host.closedWith(1008);
        pair.host.isOpen();
        pair.guest.isOpen();
        pair.host.nothing();
    }

    @Test
    void guessingStopsForItsAddress() throws Exception {
        start(0, 0);
        JsonNode room = new Visitor("host").host();
        Visitor thief = new Visitor("a");
        for (int i = 0; i < 9; i++) {
            thief.join("code", i % 2 == 0 ? "00000" + i : "no digits").next("NO_ROOM");
        }
        thief.join("id", "A".repeat(22)).next("NO_ROOM");
        assertEquals(10, thief.join("code", room.get("code").asText()).next("TOO_MANY").get("minutes").asInt());
        Visitor again = new Visitor("a");
        again.join("id", room.get("id").asText()).next("TOO_MANY");
        now.addAndGet(TimeUnit.MINUTES.toNanos(9));
        assertEquals(1, again.join("code", "111111").next("TOO_MANY").get("minutes").asInt());
        new Visitor("b").join("code", room.get("code").asText()).next("PEER");
    }

    @Test
    void theServerHasRoomForOnlySoManySocketsAndRooms() throws Exception {
        start(0, 0, 42, PLENTY);
        List<Visitor> visitors = new ArrayList<>();
        for (int i = 0; i < 10; i++) {
            visitors.add(new Visitor("a"));
        }
        new Visitor("a").closedWith(1008);
        for (int i = 10; i < 30; i++) {
            visitors.add(new Visitor("a", "lan"));
        }
        new Visitor("a", "lan").closedWith(1008);
        visitors.get(0).hangUp();
        visitors.get(0).hangUp();
        visitors.add(new Visitor("a", "lan"));
        new Visitor("a", "lan").closedWith(1008);
        for (int i = 0; i < 12; i++) {
            visitors.add(new Visitor("b" + i));
        }
        new Visitor("c").closedWith(1013);
        for (Visitor visitor : visitors) {
            visitor.isOpen();
        }
        handler.shutdown();

        start(0, 0, 10_000, PLENTY);
        for (int i = 0; i < ShareRooms.MAX_ROOMS; i++) {
            Visitor host = new Visitor("a" + i);
            host.say("{\"type\":\"HOST\",\"version\":1}");
            if (i == 0) {
                visitors.set(0, host);
            }
        }
        new Visitor("late").say("{\"type\":\"HOST\",\"version\":1}").closedWith(1013);
        visitors.get(0).say("{\"type\":\"LEAVE\"}");
        new Visitor("next").host();
    }

    @Test
    void tooManyTextFramesEndTheConnection() throws Exception {
        start(0, 0);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), 0);
        for (int minute = 0; minute < 2; minute++) {
            for (int i = 0; i < 299; i++) { // The guest has said JOIN already.
                pair.guest.say("{}");
            }
            pair.guest.isOpen();
            pass(60);
        }
        for (int i = 0; i < 301; i++) {
            pair.guest.say("nonsense");
        }
        pair.guest.closedWith(1008);
        pair.host.next("LEFT");
    }

    @Test
    void messagesForTheOtherSideAreNoFreeRelay() throws Exception {
        start(0, 0);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), 0);
        String body = "\"" + "x".repeat(60_000) + "\"";
        for (int i = 0; i < 17; i++) {
            (i % 2 == 0 ? pair.host : pair.guest).signal(body);
            (i % 2 == 0 ? pair.guest : pair.host).next("SIGNAL");
        }
        pair.guest.signal(body);
        pair.guest.closedWith(1008);
        pair.host.next("LEFT");
    }

    @Test
    void framesComeInPartsAndOnlyUpToTheirLimit() throws Exception {
        start(-1, -1);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), -1);
        String half = "x".repeat(30_000);
        handler.handleMessage(pair.host.session, new TextMessage("{\"type\":\"SIGNAL\",\"body\":\"" + half, false));
        handler.handleMessage(pair.host.session, new TextMessage(half, false));
        assertTrue(held() > 60_000);
        handler.handleMessage(pair.host.session, new TextMessage("\"}", true));
        assertEquals(60_000, pair.guest.next("SIGNAL").get("body").asText().length());

        ByteBuffer reused = ByteBuffer.wrap(new byte[] { 1, 2, 3 });
        handler.handleMessage(pair.host.session, new BinaryMessage(reused, false));
        reused.clear().put(new byte[] { 4, 5, 6 }).flip();
        handler.handleMessage(pair.host.session, new BinaryMessage(reused, true));
        assertArrayEquals(new byte[] { 1, 2, 3, 4, 5, 6 }, pair.guest.records.poll(10, TimeUnit.SECONDS));
        pair.host.relay(300 << 10);
        assertEquals(300 << 10, pair.guest.records.poll(10, TimeUnit.SECONDS).length);

        for (int i = 0; i < 2; i++) {
            handler.handleMessage(pair.host.session, new BinaryMessage(new byte[150 << 10], false));
        }
        assertTrue(held() >= 300 << 10);
        handler.handleMessage(pair.host.session, new BinaryMessage(new byte[1], false));
        pair.host.closedWith(1009);
        pair.guest.next("LEFT");

        Visitor big = new Visitor("c");
        handler.handleMessage(big.session, new TextMessage("ế".repeat(20_000), false));
        handler.handleMessage(big.session, new TextMessage("ế".repeat(2_000), false));
        big.closedWith(1009);
        allMemoryIsGivenBack();
    }

    @Test
    void twoGuestsGetNoRelayByDefaultAndThatIsSaidOnce() throws Exception {
        start(0, 5 << 20);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), 0);
        for (int i = 0; i < 3; i++) {
            pair.host.relay(10);
        }
        assertEquals(0, pair.host.next("RELAY_REFUSED").get("limitBytes").asLong());
        pair.host.nothing();
        pair.guest.nothing();
        pair.guest.relay(10);
        pair.guest.next("RELAY_REFUSED");
        handler.handleMessage(new Visitor("c").session, new BinaryMessage(new byte[200 << 10], false));
        allMemoryIsGivenBack();
    }

    @Test
    void thePairGetsTheLargerLimitAndBothSidesUseItUp() throws Exception {
        start(1 << 20, 3 << 20);
        pair(new Visitor("a"), new Visitor("b"), 1 << 20);
        pair(new Visitor("c", "lan"), new Visitor("d"), 3 << 20);
        Pair pair = pair(new Visitor("e"), new Visitor("f", "lan"), 3 << 20);
        for (int i = 0; i < 6; i++) {
            pair.host.relay(256 << 10);
            pair.guest.relay(256 << 10);
            assertEquals(256 << 10, pair.guest.records.poll(10, TimeUnit.SECONDS).length);
            assertEquals(256 << 10, pair.host.records.poll(10, TimeUnit.SECONDS).length);
        }
        pair.host.relay(256 << 10);
        assertEquals(3 << 20, pair.host.next("RELAY_REFUSED").get("limitBytes").asLong());
        pair.guest.nothing();

        // The next guest starts anew, and tiny frames are not free.
        pair.host.say("{\"type\":\"REJECT\"}");
        pair.guest.next("REJECTED");
        Visitor next = new Visitor("g", "lan");
        next.join("id", pair.host.next("ROOM").get("id").asText()).next("PEER");
        pair.host.next("PEER");
        for (int i = 0; i < 14_000; i++) {
            pair.host.relay(1);
        }
        pair.host.next("RELAY_REFUSED");
        int expected = ((3 << 20) + (3 << 20) / 1_000 + (64 << 10)) / 256;
        for (int i = 0; i < 100 && next.records.size() < expected; i++) {
            Thread.sleep(50);
        }
        assertEquals(expected, next.records.size());
        handler.shutdown();

        start(-1, 1 << 20);
        pair(new Visitor("a"), new Visitor("b", "lan"), -1);
    }

    @Test
    void aStuckVisitorHoldsUpNobodyAndGoesWhenItsBufferIsFull() throws Exception {
        start(-1, -1);
        Pair slow = pair(new Visitor("a"), new Visitor("b"), -1);
        Pair other = pair(new Visitor("c"), new Visitor("d"), -1);
        slow.guest.stuck = new CountDownLatch(1);
        for (int i = 0; i < 27; i++) {
            slow.host.relay(300 << 10);
            other.host.relay(300 << 10);
            assertNotNull(other.guest.records.poll(10, TimeUnit.SECONDS));
        }
        slow.guest.isOpen();
        slow.host.relay(300 << 10);
        slow.host.relay(300 << 10);
        slow.guest.closedWith(1013);
        slow.host.next("LEFT");
        slow.guest.stuck.countDown();
        other.host.isOpen();
    }

    @Test
    void whenMemoryRunsShortWhoeverTakesUpMostGoes() throws Exception {
        start(-1, -1, 1_000, 5 << 20);
        List<Pair> slow = new ArrayList<>();
        for (int i = 0; i < 4; i++) {
            Pair pair = pair(new Visitor("a" + i), new Visitor("b" + i), -1);
            pair.guest.stuck = new CountDownLatch(1);
            slow.add(pair);
        }
        for (int i = 0; i < 4; i++) {
            for (int n = 0; n < (i == 2 ? 9 : 3); n++) {
                slow.get(i).host.relay(300 << 10);
            }
        }
        slow.get(2).guest.closedWith(1013);
        for (int i : new int[] { 0, 1, 3 }) {
            slow.get(i).guest.isOpen();
        }
        assertTrue(held() <= 5 << 20);
        slow.forEach(pair -> pair.guest.stuck.countDown());
    }

    @Test
    void onlyVisitorsThatStillAnswerAreKept() throws Exception {
        start(0, 0);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), 0);
        Map<?, ?> connections = (Map<?, ?>) ReflectionTestUtils.getField(handler, "connections");
        ReflectionTestUtils.setField(connections.get(pair.guest.session.getId()), "lastSeen", System.currentTimeMillis() - 121_000);
        handler.sendAndCheckHeartbeats();
        pair.guest.closedWith(1001);
        pair.host.next("LEFT");
        pair.host.isOpen();
    }

    @Test
    void nonsenseIsIgnoredAndAnotherVersionIsRefused() throws Exception {
        start(0, 0);
        Visitor visitor = new Visitor("a");
        for (String text : Arrays.asList("", "null", "7", "[]", "{\"type\":", "[".repeat(40_000), "{\"type\":\"SIGNAL\",\"body\":1}",
                "{\"type\":{}}", "{\"type\":\"REJECT\"}", "{\"type\":\"LEAVE\"}", "{\"type\":\"host\",\"version\":1}")) {
            visitor.say(text);
        }
        visitor.relay(10);
        visitor.nothing();
        visitor.isOpen();
        visitor.host();
        for (String text : List.of("{\"type\":\"HOST\"}", "{\"type\":\"HOST\",\"version\":2}", "{\"type\":\"JOIN\",\"code\":\"123456\"}")) {
            new Visitor("b").say(text).closedWith(1008);
        }
    }
}
