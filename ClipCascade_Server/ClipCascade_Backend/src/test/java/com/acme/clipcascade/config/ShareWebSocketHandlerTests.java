package com.acme.clipcascade.config;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.*;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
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

import org.apache.tomcat.websocket.WsSession;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.socket.BinaryMessage;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.PingMessage;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.adapter.NativeWebSocketSession;

import com.acme.clipcascade.config.ShareGuard.Reason;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/** What visitors of the Share page can and cannot do. The rest is in ShareTests, on a running server. */
class ShareWebSocketHandlerTests {

    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final long PLENTY = 1L << 40;

    private final AtomicLong now = new AtomicLong(5);
    private ShareWebSocketHandler handler;
    private TrafficBudget budget;

    @AfterEach
    void stop() {
        handler.shutdown();
    }

    private void start(long guestRelay, long accountRelay) {
        start(guestRelay, accountRelay, 1_000, PLENTY);
    }

    private void start(long guestRelay, long accountRelay, int maxSockets, long maxHeldBytes) {
        start(guestRelay, accountRelay, maxSockets, maxHeldBytes, -1, 0);
    }

    private void start(long guestRelay, long accountRelay, int maxSockets, long maxHeldBytes, long dayLimit, long monthLimit) {
        ClipCascadeProperties properties = mock(ClipCascadeProperties.class);
        when(properties.getShareGuestRelayLimitInBytes()).thenReturn(guestRelay);
        when(properties.getFileRelayLimitInBytes()).thenReturn(accountRelay);
        budget = new TrafficBudget(dayLimit, monthLimit, new Clock() { // Goes with the other one.
            @Override
            public ZoneId getZone() {
                return ZoneOffset.UTC;
            }

            @Override
            public Clock withZone(ZoneId zone) {
                return this;
            }

            @Override
            public Instant instant() {
                return Instant.parse("2026-12-01T00:00:00Z").plusNanos(now.get());
            }
        }, null);
        handler = new ShareWebSocketHandler(new ShareLimits(properties, budget), budget, now::get, maxSockets, maxHeldBytes);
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
        private final NativeWebSocketSession session = mock(NativeWebSocketSession.class);
        private final WsSession socket = mock(WsSession.class);
        private final BlockingQueue<JsonNode> texts = new LinkedBlockingQueue<>();
        private final BlockingQueue<byte[]> records = new LinkedBlockingQueue<>();
        private volatile CountDownLatch stuck = new CountDownLatch(0);
        private volatile long pieceTakes; // milliseconds
        private final AtomicLong traffic = new AtomicLong(); // What Tomcat has seen.
        private final ShareLine line;
        private ByteArrayOutputStream record = new ByteArrayOutputStream();

        Visitor(String address, String username) throws Exception {
            ShareWebSocketHandler.Admission admission = handler.admit(address, username);
            assertNull(admission.refusal());
            line = admission.line();
            ShareUpgradeHandler upgrade = mock(ShareUpgradeHandler.class);
            when(upgrade.traffic()).thenAnswer(call -> traffic.get());
            line.goesThrough(upgrade);
            Map<String, Object> attributes = new HashMap<>(Map.of(ShareHandshake.LINE, line));
            when(session.getId()).thenReturn(UUID.randomUUID().toString());
            when(session.getAttributes()).thenReturn(attributes);
            when(session.isOpen()).thenReturn(true);
            when(session.getNativeSession()).thenReturn(socket);
            when(socket.getUserProperties()).thenReturn(new HashMap<>());
            doAnswer(call -> {
                stuck.await();
                WebSocketMessage<?> message = call.getArgument(0);
                if (message instanceof BinaryMessage binary) {
                    byte[] bytes = new byte[binary.getPayload().remaining()];
                    assertTrue(bytes.length <= ShareConnection.PIECE_BYTES);
                    Thread.sleep(pieceTakes);
                    binary.getPayload().get(bytes); // Emptied by sending it, as Tomcat does.
                    record.writeBytes(bytes);
                    traffic.addAndGet(bytes.length + ShareLine.FRAME_COST);
                    if (binary.isLast()) {
                        records.add(record.toByteArray());
                        record = new ByteArrayOutputStream();
                    }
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
            traffic.addAndGet(text.getBytes(StandardCharsets.UTF_8).length + ShareLine.FRAME_COST);
            handler.handleMessage(session, new TextMessage(text));
            return this;
        }

        Visitor signal(String body) throws Exception {
            return say("{\"type\":\"SIGNAL\",\"body\":" + body + "}");
        }

        JsonNode host() throws Exception {
            return say("{\"type\":\"HOST\",\"version\":1}").next("ROOM");
        }

        JsonNode hostAgain(JsonNode room) throws Exception {
            return say("{\"type\":\"HOST\",\"version\":1,\"resume\":\"" + room.get("resume").asText() + "\"}").next("ROOM");
        }

        Visitor join(String field, String value) throws Exception {
            return say("{\"type\":\"JOIN\",\"version\":1,\"" + field + "\":\"" + value + "\"}");
        }

        void relay(int bytes) throws Exception {
            traffic.addAndGet(bytes + ShareLine.FRAME_COST);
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

        /** Closed for everybody but Tomcat, which waits for an answer to the goodbye. */
        void closes() {
            handler.afterConnectionClosed(session, CloseStatus.NORMAL);
        }

        void hangUp() {
            closes();
            handler.isGone(line);
        }
    }

    private void isRefused(String address, String username, Reason reason) {
        assertEquals(reason, handler.admit(address, username).refusal().reason());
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
        pair.host.signal("1");
        pair.guest.next("SIGNAL");
        pair.host.hangUp();
        pair.guest.next("LEFT");
    }

    @Test
    void aCodeOutlivesTheLineOfItsHost() throws Exception {
        start(0, 0);
        Visitor host = new Visitor("a");
        JsonNode room = host.host();
        assertEquals(22, room.get("resume").asText().length());
        host.hangUp();
        pass(100);

        // The first guest waits for a minute, a second one is told that the code is in use.
        Visitor guest = new Visitor("b");
        assertEquals(60, guest.join("id", room.get("id").asText()).next("AWAY").get("seconds").asInt());
        new Visitor("c").join("code", room.get("code").asText()).next("NO_ROOM");
        pass(59);
        guest.nothing();
        pass(1);
        assertTrue(guest.next("NO_ROOM").get("away").asBoolean());

        // The code works again, and this time the host comes back.
        guest.join("code", room.get("code").asText()).next("AWAY");
        Visitor back = new Visitor("d");
        JsonNode same = back.hostAgain(room);
        assertEquals(room.get("code"), same.get("code"));
        assertEquals(room.get("id"), same.get("id"));
        assertEquals(440, same.get("expiresInSeconds").asInt());
        back.next("PEER");
        guest.next("PEER");
        guest.signal("1");
        back.next("SIGNAL");

        // Nobody else gets in with a wrong word, and nobody at all once the host has answered.
        JsonNode other = new Visitor("e").say("{\"type\":\"HOST\",\"version\":1,\"resume\":\"" + room.get("id").asText() + "\"}").next("ROOM");
        assertNotEquals(room.get("id"), other.get("id"));
        back.signal("2");
        guest.next("SIGNAL");
        assertNotEquals(room.get("id"), new Visitor("f").hostAgain(room).get("id"));
        back.hangUp();
        guest.next("LEFT");
    }

    @Test
    void aHostThatSleptThroughTheFirstWordsHearsThemOnItsNextLine() throws Exception {
        start(0, 0);
        Visitor asleep = new Visitor("a");
        JsonNode room = asleep.host();
        Visitor guest = new Visitor("b");
        guest.join("id", room.get("id").asText()).next("PEER");
        guest.signal("\"lost\"");
        Visitor awake = new Visitor("a");
        awake.hostAgain(room);
        asleep.closedWith(1001);
        awake.next("PEER");
        guest.next("PEER"); // So it says it once more.
        guest.signal("\"heard\"");
        assertEquals("heard", awake.next("SIGNAL").get("body").asText());
        asleep.hangUp();
        guest.nothing();

        // The server notices first.
        Visitor host = new Visitor("a");
        room = host.host();
        Visitor other = new Visitor("b");
        other.join("id", room.get("id").asText()).next("PEER");
        host.hangUp();
        other.next("AWAY");
        new Visitor("a").hostAgain(room);
        other.next("PEER");
    }

    @Test
    void aGoodbyeOfTheHostEndsItsCodeAndTimeDoesToo() throws Exception {
        start(0, 0);
        Visitor host = new Visitor("a");
        JsonNode room = host.host();
        host.say("{\"type\":\"LEAVE\"}");
        Visitor guest = new Visitor("b");
        guest.join("id", room.get("id").asText()).next("NO_ROOM");
        room = host.host();
        host.hangUp();
        pass(580);
        guest = new Visitor("b");
        guest.join("id", room.get("id").asText()).next("AWAY");
        pass(20);
        assertFalse(guest.next("NO_ROOM").has("away"));
        assertEquals(600, new Visitor("a").hostAgain(room).get("expiresInSeconds").asInt());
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
        for (int i = 0; i < 20; i++) {
            thief.join("code", i % 2 == 0 ? "no digits" : "0000" + i).next("NO_ROOM");
        }
        JsonNode refusal = thief.join("code", room.get("code").asText()).next("TOO_MANY");
        assertEquals("wrong", refusal.get("reason").asText());
        assertEquals(10, refusal.get("minutes").asInt());
        now.addAndGet(TimeUnit.MINUTES.toNanos(9));
        Visitor again = new Visitor("a");
        assertEquals(1, again.join("code", "111111").next("TOO_MANY").get("minutes").asInt());
        // The advice that comes with it is true.
        again.join("id", room.get("id").asText()).next("PEER");
    }

    @Test
    void joiningTooOftenIsRefusedForItsAddressAlone() throws Exception {
        start(0, 0);
        JsonNode room = new Visitor("host").host();
        Visitor busy = new Visitor("a");
        for (int i = 0; i < 30; i++) {
            busy.join("id", "A".repeat(22)).next("NO_ROOM");
        }
        JsonNode refusal = busy.join("id", room.get("id").asText()).next("TOO_MANY");
        assertEquals("joins", refusal.get("reason").asText());
        assertEquals(1, refusal.get("minutes").asInt());
        new Visitor("b").join("code", room.get("code").asText()).next("PEER");
    }

    @Test
    void whenSomebodyGuessesFromEverywhereDigitsPauseAndLinksGoOn() throws Exception {
        start(0, 0);
        JsonNode room = new Visitor("host").host();
        for (int i = 0; i < 300; i++) {
            Visitor thief = new Visitor("address " + i);
            thief.join("code", "nothing").next("NO_ROOM");
            thief.hangUp();
        }
        Visitor guest = new Visitor("b");
        assertEquals("paused", guest.join("code", room.get("code").asText()).next("TOO_MANY").get("reason").asText());
        guest.join("id", room.get("id").asText()).next("PEER");
    }

    @Test
    void anAddressThatHasSaidEnoughGetsNoNewPairsForMinutesAndKeepsThoseItHas() throws Exception {
        start(0, 0);
        String body = "\"" + "x".repeat(15_000) + "\"";
        Visitor waiting = new Visitor("a");
        JsonNode code = waiting.host();
        Pair early = pair(new Visitor("a"), new Visitor("other"), 0);
        // Somebody at the same address who uses it up as fast as possible.
        int pairs = 0;
        while (budget.maySay("a")) {
            assertTrue(++pairs < 200);
            if (pairs % 25 == 0) {
                now.addAndGet(TimeUnit.MINUTES.toNanos(1)); // Only so many joins a minute.
            }
            Pair pair = pair(new Visitor("host " + pairs), new Visitor("a"), 0);
            for (int i = 0; i < 4; i++) {
                pair.guest.signal(body);
                pair.host.next("SIGNAL");
            }
            pair.guest.hangUp();
            pair.host.hangUp();
        }
        assertTrue(pairs > 30, "only " + pairs);
        for (String first : List.of("{\"type\":\"HOST\",\"version\":1}", "{\"type\":\"JOIN\",\"version\":1,\"code\":\"123456\"}")) {
            JsonNode refusal = new Visitor("a").say(first).next("TOO_MANY");
            assertEquals("traffic", refusal.get("reason").asText());
            assertTrue(refusal.get("minutes").asInt() <= 2, refusal.toString());
        }
        new Visitor("b").host();
        early.host.signal("1");
        early.guest.next("SIGNAL");
        waiting.hangUp();
        assertEquals(code.get("id"), new Visitor("a").hostAgain(code).get("id"), "a code that is out there goes on working");
        now.addAndGet(TimeUnit.MINUTES.toNanos(2));
        new Visitor("a").host();
    }

    @Test
    void theServerHasRoomForOnlySoManySocketsAndRooms() throws Exception {
        start(0, 0, 72, PLENTY);
        List<Visitor> visitors = new ArrayList<>();
        for (int i = 0; i < 40; i++) {
            visitors.add(new Visitor("a"));
        }
        isRefused("a", null, Reason.CROWDED);
        for (int i = 40; i < 60; i++) {
            visitors.add(new Visitor("a", "lan"));
        }
        isRefused("a", "lan", Reason.CROWDED);
        // Closed is not gone: Tomcat still holds it.
        visitors.get(0).closes();
        isRefused("a", "lan", Reason.CROWDED);
        visitors.get(0).hangUp();
        visitors.get(0).hangUp();
        visitors.add(new Visitor("a", "lan"));
        isRefused("a", "lan", Reason.CROWDED);
        for (int i = 0; i < 12; i++) {
            visitors.add(new Visitor("b" + i));
        }
        isRefused("c", null, Reason.FULL);
        assertEquals(new ShareWebSocketHandler.Refused("full", 1), handler.whyRefused("d"));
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
    void pairsThatNeedNoRelayLeaveRoomForOthersAtTheirAddress() throws Exception {
        start(-1, -1);
        List<Pair> pairs = new ArrayList<>();
        for (int i = 0; i < 20; i++) {
            now.addAndGet(TimeUnit.MINUTES.toNanos(1));
            pairs.add(pair(new Visitor("a"), new Visitor("a"), -1));
        }
        for (int i = 0; i < 30; i++) {
            new Visitor("a").isOpen();
        }
        isRefused("a", null, Reason.CROWDED);
        // Whoever uses the server after all counts in full again, and is not thrown out for it.
        pairs.get(0).host.relay(10);
        pairs.get(0).guest.hangUp();
        pairs.get(0).host.next("LEFT");
        pairs.get(0).host.isOpen();
        isRefused("a", null, Reason.CROWDED);
        pairs.get(0).host.hangUp();
        for (int i = 1; i < 4; i++) {
            pairs.get(i).host.hangUp();
            pairs.get(i).guest.hangUp();
        }
        new Visitor("a").isOpen();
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
        // 128 KiB of traffic, which comes in and goes out: 64 KiB in both directions together.
        String body = "\"" + "x".repeat(10_000) + "\"";
        assertEquals(128 << 10, ShareRooms.MAX_SIGNAL_BYTES);
        for (int i = 0; i < 6; i++) {
            (i % 2 == 0 ? pair.host : pair.guest).signal(body);
            (i % 2 == 0 ? pair.guest : pair.host).next("SIGNAL");
        }
        // Sending the guest away does not begin anew.
        pair.host.say("{\"type\":\"REJECT\"}");
        pair.guest.next("REJECTED");
        Visitor next = new Visitor("c");
        next.join("id", pair.host.next("ROOM").get("id").asText()).next("PEER");
        pair.host.next("PEER");
        next.signal(body);
        next.closedWith(1008);
        pair.host.next("LEFT");
    }

    @Test
    void framesComeInPartsAndOnlyUpToTheirLimit() throws Exception {
        start(-1, -1);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), -1);
        String half = "x".repeat(7_500);
        handler.handleMessage(pair.host.session, new TextMessage("{\"type\":\"SIGNAL\",\"body\":\"" + half, false));
        handler.handleMessage(pair.host.session, new TextMessage(half, false));
        assertTrue(held() > 15_000);
        handler.handleMessage(pair.host.session, new TextMessage("\"}", true));
        assertEquals(15_000, pair.guest.next("SIGNAL").get("body").asText().length());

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
        handler.handleMessage(big.session, new TextMessage("ế".repeat(5_000), false));
        handler.handleMessage(big.session, new TextMessage("ế".repeat(500), false));
        big.closedWith(1009);
        allMemoryIsGivenBack();
    }

    @Test
    void twoGuestsGetNoRelayByDefaultAndThatIsSaidOnce() throws Exception {
        start(0, 5 << 20);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), 0);
        for (int i = 0; i < 3; i++) {
            pair.host.relay(10);
            pair.guest.relay(10);
        }
        for (Visitor visitor : List.of(pair.host, pair.guest)) { // Both hear it, whoever began.
            JsonNode refusal = visitor.next("RELAY_REFUSED");
            assertEquals(0, refusal.get("limitBytes").asLong());
            assertEquals("pair", refusal.get("usedUp").asText());
            visitor.nothing();
        }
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
        pair.guest.next("RELAY_REFUSED");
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
    void anAccountHasOneBudgetForTheDayAndEverybodyOneForTheMonth() throws Exception {
        // 2 MiB of traffic a day are 1 MiB of files, a little less with what surrounds them.
        start(0, 5 << 20, 1_000, PLENTY, 2 << 20, 0);
        long first = ((1 << 20) - (64 << 10)) / 1_001 * 1_000;
        Pair pair = pair(new Visitor("a", "lan"), new Visitor("b"), first);
        for (int i = 0; i < 4; i++) {
            pair.guest.relay(200 << 10);
        }
        Pair second = pair(new Visitor("c"), new Visitor("d", "lan"), ((224 << 10) - (64 << 10)) / 1_001 * 1_000);
        pair.host.relay(200 << 10);
        assertTrue(pair.host.texts.isEmpty());
        second.host.relay(100 << 10); // The first pair has used it up meanwhile.
        for (Visitor visitor : List.of(second.host, second.guest)) {
            assertEquals("day", visitor.next("RELAY_REFUSED").get("usedUp").asText());
        }

        Visitor late = new Visitor("e", "lan");
        Visitor guest = new Visitor("f");
        guest.join("id", late.host().get("id").asText());
        JsonNode peer = guest.next("PEER");
        assertEquals(0, peer.get("relayLimitBytes").asLong());
        assertEquals("day", peer.get("usedUp").asText());
        pair(new Visitor("g", "lan"), new Visitor("h", "minh"), first);
        assertFalse(guestsOnly().has("usedUp"), "nothing is used up for those who never get anything");
        handler.shutdown();

        start(0, 5 << 20, 1_000, PLENTY, -1, 2 << 20);
        pair = pair(new Visitor("a", "lan"), new Visitor("b"), first);
        second = pair(new Visitor("c", "minh"), new Visitor("d"), first);
        for (int i = 0; i < 5; i++) {
            pair.host.relay(200 << 10);
        }
        second.guest.relay(100 << 10);
        assertEquals("month", second.host.next("RELAY_REFUSED").get("usedUp").asText());
        guest = new Visitor("e");
        guest.join("id", new Visitor("f", "minh").host().get("id").asText());
        assertEquals("month", guest.next("PEER").get("usedUp").asText());
    }

    private JsonNode guestsOnly() throws Exception {
        Visitor guest = new Visitor("i");
        guest.join("id", new Visitor("j").host().get("id").asText());
        return guest.next("PEER");
    }

    @Test
    void whoeverSendsToASlowVisitorHasToWaitAndNobodyHasToGo() throws Exception {
        start(-1, -1);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), -1);
        pair.guest.stuck = new CountDownLatch(1);
        pair.host.relay(300 << 10);
        verify(pair.host.socket, never()).suspend();
        pair.host.relay(300 << 10);
        verify(pair.host.socket).suspend();
        pair.guest.signal("1"); // The other direction goes on.
        pair.host.next("SIGNAL");

        // Its answers to a ping are not read now, so they cannot be missed. Those of the slow one can.
        Map<?, ?> connections = (Map<?, ?>) ReflectionTestUtils.getField(handler, "connections");
        ReflectionTestUtils.setField(connections.get(pair.host.session.getId()), "lastSeen", System.nanoTime() - Duration.ofSeconds(121).toNanos());
        handler.sendAndCheckHeartbeats();
        pair.host.isOpen();

        verify(pair.host.socket, never()).resume();
        pair.guest.stuck.countDown();
        verify(pair.host.socket, timeout(10_000)).resume();
        handler.sendAndCheckHeartbeats();
        pair.host.isOpen();
        for (int i = 0; i < 2; i++) {
            assertEquals(300 << 10, pair.guest.records.poll(10, TimeUnit.SECONDS).length);
        }

        // It also goes on when the slow one leaves.
        pair.guest.stuck = new CountDownLatch(1);
        pair.host.relay(300 << 10);
        pair.host.relay(300 << 10);
        verify(pair.host.socket, times(2)).suspend();
        pair.guest.hangUp();
        verify(pair.host.socket, timeout(10_000).times(2)).resume();
        pair.host.next("LEFT");
        pair.guest.stuck.countDown();
    }

    @Test
    void manySlowVisitorsCostNobodyTheConnection() throws Exception {
        start(-1, -1, 1_000, 8 << 20);
        List<Pair> slow = new ArrayList<>();
        for (int i = 0; i < 20; i++) {
            Pair pair = pair(new Visitor("a" + i), new Visitor("b" + i), -1);
            pair.guest.stuck = new CountDownLatch(1);
            slow.add(pair);
        }
        // Each one sends in records of 60 KB, until the server stops reading.
        for (Pair pair : slow) {
            for (int i = 0; i < 100 && mockingDetails(pair.host.socket).getInvocations().stream()
                    .noneMatch(call -> call.getMethod().getName().equals("suspend")); i++) {
                pair.host.relay(61_461);
            }
            verify(pair.host.socket).suspend();
        }
        Pair other = pair(new Visitor("c"), new Visitor("d"), -1);
        other.host.relay(300 << 10);
        assertNotNull(other.guest.records.poll(10, TimeUnit.SECONDS));
        assertTrue(held() <= 8 << 20);
        for (Pair pair : slow) {
            pair.host.isOpen();
            pair.guest.isOpen();
            pair.guest.stuck.countDown();
        }
        allMemoryIsGivenBack();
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
        ReflectionTestUtils.setField(connections.get(pair.guest.session.getId()), "lastSeen", System.nanoTime() - Duration.ofSeconds(121).toNanos());
        handler.sendAndCheckHeartbeats();
        pair.guest.closedWith(1001);
        pair.host.next("LEFT");
        pair.host.isOpen();
    }

    @Test
    void nonsenseIsIgnoredAndAnotherVersionIsRefused() throws Exception {
        start(0, 0);
        Visitor visitor = new Visitor("a");
        for (String text : Arrays.asList("", "null", "7", "[]", "{\"type\":", "[".repeat(10_000), "{\"type\":\"SIGNAL\",\"body\":1}",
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

    /* ---- What costs traffic without being passed on ---- */

    @Test
    void whatIsOnlyThrownAwayEndsTheConnectionAndCountsForItsAddress() throws Exception {
        start(0, 5 << 20);
        double before = budget.month().usedBytes();
        Visitor alone = new Visitor("a");
        alone.host();
        for (int i = 0; i < 8; i++) {
            alone.isOpen();
            alone.relay(8 << 10);
        }
        verify(alone.session, timeout(10_000)).close(CloseStatus.POLICY_VIOLATION.withReason("Too much data"));
        verify(alone.socket, timeout(10_000)).suspend();
        assertTrue(budget.month().usedBytes() - before >= 64 << 10);

        // Also after the relay was refused, which is said first.
        Pair pair = pair(new Visitor("b"), new Visitor("c"), 0);
        for (int i = 0; i < 9; i++) {
            pair.host.relay(8 << 10);
        }
        pair.host.next("RELAY_REFUSED");
        pair.host.closedWith(1008);
        pair.guest.next("RELAY_REFUSED");
        pair.guest.next("LEFT");
        pair.guest.isOpen();

        // And text that nobody gets.
        Visitor talks = new Visitor("d");
        for (int i = 0; i < 5; i++) {
            talks.signal("\"" + "x".repeat(15_000) + "\"");
        }
        talks.closedWith(1008);
    }

    @Test
    void pingsAreCountedAlthoughTomcatAnswersThemByItself() throws Exception {
        start(-1, -1);
        Visitor alone = new Visitor("a");
        Pair pair = pair(new Visitor("b"), new Visitor("c"), -1);
        for (Visitor visitor : List.of(alone, pair.host)) {
            visitor.traffic.addAndGet(60 << 10);
        }
        handler.settleAll();
        alone.isOpen();
        alone.traffic.addAndGet(8 << 10);
        pair.host.traffic.addAndGet(500 << 10);
        handler.settleAll();
        alone.closedWith(1008);
        pair.host.closedWith(1008);
        pair.guest.next("LEFT");

        // What an app needs in a day: a ping of each side every 40 seconds, with their answers.
        Visitor quiet = new Visitor("d");
        quiet.host();
        for (int minute = 0; minute < 24 * 60; minute++) {
            if (minute % 9 == 0) {
                quiet.say("{\"type\":\"LEAVE\"}").host();
            }
            pass(60);
            quiet.traffic.addAndGet(6 * (ShareLine.FRAME_COST + 8));
            handler.settleAll();
        }
        quiet.isOpen();
    }

    @Test
    void whatIsPassedOnIsPaidByTheRelayAloneHoweverMuchItIs() throws Exception {
        start(-1, -1);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), -1);
        for (int i = 0; i < 40; i++) {
            pair.host.relay(300 << 10);
            assertNotNull(pair.guest.records.poll(10, TimeUnit.SECONDS));
            // Java and some browsers cut a long message into many frames.
            pair.host.traffic.addAndGet(18 * ShareLine.FRAME_COST);
            handler.settleAll();
        }
        // Half of the next one is here, and Tomcat has already counted all of it.
        pair.host.traffic.addAndGet(300 << 10);
        handler.handleMessage(pair.host.session, new BinaryMessage(new byte[150 << 10], false));
        handler.settleAll();
        pair.host.isOpen();
        pair.guest.isOpen();
        assertTrue(budget.maySay("a") && budget.maySay("b"));
    }

    @Test
    void anAddressCanOpenOnlySoManyConnectionsAMinuteAndLearnsWhy() throws Exception {
        start(0, 0);
        for (int i = 0; i < 120; i++) {
            assertNull(handler.whyRefused("a"));
            new Visitor("a").hangUp();
        }
        isRefused("a", null, Reason.OFTEN);
        isRefused("a", "lan", Reason.OFTEN);
        assertEquals(new ShareWebSocketHandler.Refused("often", 1), handler.whyRefused("a"));
        assertNull(handler.whyRefused("b"));
        new Visitor("b").isOpen();
        now.addAndGet(TimeUnit.SECONDS.toNanos(60));
        assertNull(handler.whyRefused("a"));
        new Visitor("a").isOpen();

        // The reason is still there for a moment when there is room again.
        List<Visitor> many = new ArrayList<>();
        for (int i = 0; i < 40; i++) {
            many.add(new Visitor("c"));
        }
        isRefused("c", null, Reason.CROWDED);
        many.forEach(Visitor::hangUp);
        assertEquals("crowded", handler.whyRefused("c").reason());
        now.addAndGet(TimeUnit.SECONDS.toNanos(31));
        assertNull(handler.whyRefused("c"));
    }

    @Test
    void anAddressFarBelowNothingIsRefusedBeforeThereIsAConnection() throws Exception {
        start(0, 0);
        budget.say("a", (5 << 20) + 1);
        isRefused("a", null, Reason.TRAFFIC);
        assertEquals("traffic", handler.whyRefused("a").reason());
        assertTrue(handler.whyRefused("a").minutes() <= 3);
        now.addAndGet(TimeUnit.MINUTES.toNanos(3));
        new Visitor("a").host();
    }

    @Test
    void aPlaceThatNeverBecameAConnectionIsFreeAgain() throws Exception {
        start(0, 0, 1, PLENTY);
        assertNotNull(handler.admit("a", null).line());
        isRefused("b", null, Reason.FULL);
        pass(29);
        handler.settleAll();
        isRefused("b", null, Reason.FULL);
        pass(1);
        handler.settleAll();
        new Visitor("b").isOpen();
    }

    @Test
    void onlyAFewThreadsOfTheServerReadHereAtOneMoment() throws Exception {
        start(0, 0);
        List<ShareLine> reading = new ArrayList<>();
        for (int address = 0; address < 12; address++) {
            for (int i = 0; i < 8; i++) {
                ShareLine line = handler.admit("a" + address, null).line();
                assertTrue(line.beginsReading());
                reading.add(line);
            }
            assertFalse(handler.admit("a" + address, null).line().beginsReading());
        }
        ShareLine other = handler.admit("b", null).line();
        assertFalse(other.beginsReading());
        reading.get(0).endsReading();
        assertTrue(other.beginsReading());
        other.endsReading();
        reading.forEach(line -> { if (line != reading.get(0)) line.endsReading(); });
        CountDownLatch again = new CountDownLatch(1);
        other.inAMoment(again::countDown);
        assertTrue(again.await(10, TimeUnit.SECONDS));
        for (int i = 0; i < 8; i++) {
            assertTrue(other.beginsReading());
        }
    }

    @Test
    void whoeverTakesFilesSlowlyIsThereAlthoughItsAnswerToAPingComesLate() throws Exception {
        start(-1, -1);
        Pair pair = pair(new Visitor("a"), new Visitor("b"), -1);
        Object slow = ((Map<?, ?>) ReflectionTestUtils.getField(handler, "connections")).get(pair.guest.session.getId());
        pair.guest.pieceTakes = 20;
        pair.host.relay(300 << 10);
        for (int i = 0; i < 100 && !pair.guest.records.isEmpty(); i++) {
            Thread.sleep(1);
        }
        ReflectionTestUtils.setField(slow, "lastSeen", System.nanoTime() - Duration.ofSeconds(121).toNanos());
        assertNotNull(pair.guest.records.poll(10, TimeUnit.SECONDS));
        handler.sendAndCheckHeartbeats();
        pair.guest.isOpen();
        // A ping of the server also gets out when nobody is there any more, so that alone is no sign of life.
        ReflectionTestUtils.setField(slow, "lastSeen", System.nanoTime() - Duration.ofSeconds(119).toNanos());
        handler.sendAndCheckHeartbeats();
        verify(pair.guest.session, timeout(10_000).atLeast(2)).sendMessage(any(PingMessage.class));
        ReflectionTestUtils.setField(slow, "lastSeen", System.nanoTime() - Duration.ofSeconds(121).toNanos());
        handler.sendAndCheckHeartbeats();
        pair.guest.closedWith(1001);
    }

    /* ---- Two who are kept together while one of them has no line ---- */

    private record Held(Visitor host, Visitor guest, JsonNode room, String hostResume, String guestResume) {
    }

    private Held heldPair() throws Exception {
        return heldPair(true, true);
    }

    private Held heldPair(boolean hostCan, boolean guestCan) throws Exception {
        Visitor host = new Visitor("a");
        Visitor guest = new Visitor("b");
        JsonNode room = host.say("{\"type\":\"HOST\",\"version\":1,\"holds\":" + hostCan + "}").next("ROOM");
        guest.say("{\"type\":\"JOIN\",\"version\":1,\"holds\":" + guestCan + ",\"id\":\"" + room.get("id").asText() + "\"}");
        JsonNode forHost = host.next("PEER");
        JsonNode forGuest = guest.next("PEER");
        assertEquals(hostCan && guestCan, forHost.has("resume"));
        assertEquals(hostCan && guestCan, forGuest.has("resume"));
        assertTrue(!forHost.has("resume") || !forHost.get("resume").equals(forGuest.get("resume")));
        return new Held(host, guest, room, forHost.path("resume").asText(), forGuest.path("resume").asText());
    }

    private Visitor hostReturns(String resume) throws Exception {
        return new Visitor("c").say("{\"type\":\"HOST\",\"version\":1,\"holds\":true,\"paired\":true,\"resume\":\"" + resume + "\"}");
    }

    private Visitor guestReturns(String resume) throws Exception {
        return new Visitor("d").say("{\"type\":\"JOIN\",\"version\":1,\"holds\":true,\"resume\":\"" + resume + "\"}");
    }

    @Test
    void eitherOneComesBackToTheOtherAfterItsLineBroke() throws Exception {
        start(0, 0);
        Held held = heldPair();
        held.guest.signal("\"hello\"");
        held.host.next("SIGNAL");
        held.host.signal("\"key\"");
        held.guest.next("SIGNAL");

        held.host.hangUp();
        assertEquals(60, held.guest.next("AWAY").get("seconds").asInt());
        held.guest.signal("\"lost\"").nothing();
        pass(59);
        Visitor host = hostReturns(held.hostResume);
        host.next("BACK");
        held.guest.next("BACK");
        held.guest.say("{\"type\":\"SIGNAL\",\"i\":2,\"body\":\"again\"}");
        JsonNode signal = host.next("SIGNAL");
        assertEquals("again", signal.get("body").asText());
        assertEquals(2, signal.get("i").asInt());

        // Before anybody has noticed that the old line is broken.
        Visitor guest = guestReturns(held.guestResume);
        held.guest.closedWith(1001);
        guest.next("BACK");
        host.next("BACK");
        held.guest.hangUp();
        host.nothing();

        // Both at once, in either order.
        guest.hangUp();
        host.next("AWAY");
        host.hangUp();
        guest = guestReturns(held.guestResume);
        guest.next("AWAY");
        host = hostReturns(held.hostResume);
        host.next("BACK");
        guest.next("BACK");
        guest.say("{\"type\":\"LEAVE\"}");
        host.next("LEFT");
        guestReturns(held.guestResume).next("NO_ROOM");
    }

    @Test
    void nobodyElseTakesThePlaceAndItIsKeptForAMinuteOnly() throws Exception {
        start(0, 0);
        Held held = heldPair();
        held.host.signal("1");
        held.guest.next("SIGNAL");
        held.guest.hangUp();
        held.host.next("AWAY");
        String code = held.room.get("code").asText();
        new Visitor("e").join("code", code).next("NO_ROOM");
        guestReturns(held.hostResume).next("NO_ROOM");
        assertNotEquals(held.room.get("id"), hostReturns(held.guestResume).next("ROOM").get("id"));
        pass(59);
        held.host.nothing();
        pass(1);
        held.host.next("LEFT");
        guestReturns(held.guestResume).next("NO_ROOM");
        held.host.host();

        held = heldPair();
        held.host.signal("1");
        held.guest.next("SIGNAL");
        held.host.hangUp();
        held.guest.next("AWAY");
        pass(60);
        held.guest.next("LEFT");
        assertNotEquals(held.room.get("id"), hostReturns(held.hostResume).next("ROOM").get("id"));

        // Longer than the code alone would have lasted.
        held = heldPair();
        held.host.signal("1");
        held.guest.next("SIGNAL");
        pass(599);
        held.guest.hangUp();
        held.host.next("AWAY");
        pass(30);
        held.host.nothing();
        guestReturns(held.guestResume).next("BACK");
    }

    @Test
    void aNoWhileTheGuestIsAwayMakesANewCodeAndACodeNobodyAnsweredGoesOn() throws Exception {
        start(0, 0);
        Held held = heldPair();
        held.guest.hangUp();
        held.host.next("AWAY");
        held.host.say("{\"type\":\"REJECT\"}");
        assertNotEquals(held.room.get("id"), held.host.next("ROOM").get("id"));
        guestReturns(held.guestResume).next("NO_ROOM");

        // The host slept through the guest, who begins again.
        held = heldPair();
        held.host.hangUp();
        held.guest.next("AWAY");
        Visitor host = new Visitor("a");
        assertEquals(held.room.get("id"), host.hostAgain(held.room).get("id"));
        host.next("PEER");
        held.guest.next("PEER");

        // Neither of them has said anything that counts, so the link works for the next one.
        held = heldPair();
        held.host.hangUp();
        held.guest.next("AWAY");
        pass(60);
        assertTrue(held.guest.next("NO_ROOM").get("away").asBoolean());
        new Visitor("e").join("id", held.room.get("id").asText()).next("AWAY");
        host = hostReturns(held.hostResume);
        assertEquals(held.room.get("id"), host.next("ROOM").get("id"));
        host.next("PEER");
    }

    @Test
    void olderAppsAndThoseWhoSendFilesHereAreToldAtOnce() throws Exception {
        start(-1, -1);
        for (boolean hostCan : List.of(true, false)) {
            Held held = heldPair(hostCan, !hostCan);
            held.host.signal("1");
            held.guest.next("SIGNAL");
            held.host.hangUp();
            held.guest.next("LEFT");
        }
        Held held = heldPair();
        held.host.relay(10);
        held.guest.hangUp();
        held.host.next("LEFT");
        // Whoever breaks the rules has no place that is kept.
        held = heldPair();
        for (int i = 0; i < 301; i++) {
            held.guest.say("{}");
        }
        held.guest.closedWith(1008);
        held.host.next("LEFT");
        guestReturns(held.guestResume).next("NO_ROOM");
    }

    /* ---- Two that go on after they are connected ---- */

    private Held stayingPair(String username) throws Exception {
        Visitor host = new Visitor("a", username);
        Visitor guest = new Visitor("b");
        JsonNode room = host.say("{\"type\":\"HOST\",\"version\":1,\"holds\":true,\"stays\":true}").next("ROOM");
        guest.say("{\"type\":\"JOIN\",\"version\":1,\"holds\":true,\"stays\":true,\"id\":\"" + room.get("id").asText() + "\"}");
        JsonNode forHost = host.next("PEER");
        JsonNode forGuest = guest.next("PEER");
        assertEquals(120, forHost.get("seconds").asInt());
        assertEquals(120, forGuest.get("seconds").asInt());
        host.signal("1");
        guest.next("SIGNAL");
        return new Held(host, guest, room, forHost.get("resume").asText(), forGuest.get("resume").asText());
    }

    private Visitor staysAndReturns(boolean isHost, String resume, String username) throws Exception {
        return new Visitor(isHost ? "a" : "b", username).say("{\"type\":\"" + (isHost ? "HOST" : "JOIN")
                + "\",\"version\":1,\"holds\":true,\"stays\":true,\"paired\":true,\"resume\":\"" + resume + "\"}");
    }

    @Test
    void inTheMiddleOfAFileAPlaceIsKeptForTwoMinutesWhenBothCanGoOn() throws Exception {
        start(-1, -1);
        Held held = stayingPair(null);
        held.host.relay(1_000);
        assertNotNull(held.guest.records.poll(10, TimeUnit.SECONDS));
        held.guest.hangUp();
        assertEquals(120, held.host.next("AWAY").get("seconds").asInt());
        pass(119);
        Visitor guest = staysAndReturns(false, held.guestResume, null);
        assertEquals(1_000, guest.next("BACK").get("relayedBytes").asLong());
        assertEquals(1_000, held.host.next("BACK").get("relayedBytes").asLong());
        guest.relay(500);
        assertNotNull(held.host.records.poll(10, TimeUnit.SECONDS));

        // Both at once, and the host first.
        guest.hangUp();
        held.host.hangUp();
        Visitor host = staysAndReturns(true, held.hostResume, null);
        host.next("AWAY");
        guest = staysAndReturns(false, held.guestResume, null);
        guest.next("BACK");
        host.next("BACK");
        host.hangUp();
        guest.next("AWAY");
        pass(120);
        guest.next("LEFT");
        assertNotEquals(held.room.get("id"), staysAndReturns(true, held.hostResume, null).next("ROOM").get("id"));
    }

    @Test
    void oneThatCannotGoOnInTheMiddleOfAFileIsTreatedAsBefore() throws Exception {
        start(-1, -1);
        Visitor host = new Visitor("a");
        Visitor guest = new Visitor("b");
        JsonNode room = host.say("{\"type\":\"HOST\",\"version\":1,\"holds\":true,\"stays\":true}").next("ROOM");
        guest.say("{\"type\":\"JOIN\",\"version\":1,\"holds\":true,\"id\":\"" + room.get("id").asText() + "\"}");
        assertFalse(host.next("PEER").has("seconds"));
        assertFalse(guest.next("PEER").has("seconds"));
        host.relay(10);
        assertNotNull(guest.records.poll(10, TimeUnit.SECONDS));
        guest.hangUp();
        host.next("LEFT");
    }

    @Test
    void whatIsOnItsWayToALineThatBrokeCostsTheRelayAndNotTheConnection() throws Exception {
        start(0, 20 << 20, 1_000, PLENTY, 100 << 20, 0);
        Held held = stayingPair("lan");
        held.host.relay(300 << 10);
        assertNotNull(held.guest.records.poll(10, TimeUnit.SECONDS));
        held.guest.hangUp();
        for (int i = 0; i < 20; i++) {
            held.host.relay(200 << 10);
        }
        handler.settleAll();
        held.host.isOpen();
        assertTrue(budget.maySay("a"));
        held.host.next("AWAY");
        long before = (300 + 20 * 200) << 10;
        assertEquals((100 << 20) / 2 - before, budget.relayLeft(TrafficBudget.account("lan")).bytes());
        Visitor guest = staysAndReturns(false, held.guestResume, null);
        assertEquals(before, guest.next("BACK").get("relayedBytes").asLong());
        held.host.next("BACK");

        // Nobody gets more by leaving again and again, and whoever sends on to nobody pays and then has to go.
        guest.hangUp();
        held.host.next("AWAY");
        for (int i = 0; i < 100; i++) {
            held.host.relay(300 << 10);
        }
        held.host.closedWith(1008);
        assertTrue((100 << 20) / 2 - budget.relayLeft(TrafficBudget.account("lan")).bytes() <= ShareLimits.withFrames(20 << 20));
        guestReturns(held.guestResume).next("NO_ROOM");
    }

    @Test
    void comingBackBringsNoNewLimits() throws Exception {
        start(0, 10 << 20, 1_000, PLENTY, 14 << 20, 0);
        Held held = stayingPair("lan");
        Visitor guest = held.guest;
        long passedOn = 0;
        boolean isRefused = false;
        for (int i = 0; i < 30 && !isRefused; i++) {
            held.host.relay(300 << 10);
            isRefused = guest.records.poll(200, TimeUnit.MILLISECONDS) == null;
            passedOn += isRefused ? 0 : 300 << 10;
            if (!isRefused) {
                guest.hangUp();
                held.host.next("AWAY");
                guest = staysAndReturns(false, held.guestResume, null);
                long limit = held.host.next("BACK").get("relayLimitBytes").asLong();
                assertTrue(limit <= 10 << 20 && limit <= 7 << 20, "half of the day, because everything counts twice");
                guest.next("BACK");
            }
        }
        assertTrue(isRefused);
        assertTrue(passedOn > 6 << 20 && passedOn <= 7 << 20, passedOn + " bytes");
        held.host.next("RELAY_REFUSED");

        // The words they need for it are counted on as well.
        held = stayingPair(null);
        String body = "\"" + "x".repeat(5_200) + "\"";
        for (int i = 0; i < 12; i++) {
            held.host.signal(body);
            held.guest.next("SIGNAL");
            held.guest.hangUp();
            held.host.next("AWAY");
            held = new Held(held.host, staysAndReturns(false, held.guestResume, null), held.room, held.hostResume, held.guestResume);
            held.guest.next("BACK");
            held.host.next("BACK");
        }
        held.host.signal(body).closedWith(1008);
        held.guest.next("LEFT");
    }

    @Test
    void aNewLimitCountsForBothAlsoForTheOneWhoseLineNeverBroke() throws Exception {
        start(0, 10 << 20);
        Held held = stayingPair(null);
        held.host.relay(1_000);
        held.host.next("RELAY_REFUSED");
        held.guest.next("RELAY_REFUSED");
        held.host.hangUp();
        held.guest.next("AWAY");
        Visitor host = staysAndReturns(true, held.hostResume, "lan"); // Signed in meanwhile. Or it is the next day.
        assertEquals(10 << 20, host.next("BACK").get("relayLimitBytes").asLong());
        held.guest.next("BACK");
        held.guest.relay(1_000);
        assertNotNull(host.records.poll(10, TimeUnit.SECONDS));
        host.relay(1_000);
        assertNotNull(held.guest.records.poll(10, TimeUnit.SECONDS));
    }
}
