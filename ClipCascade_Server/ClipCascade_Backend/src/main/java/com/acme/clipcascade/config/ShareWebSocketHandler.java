package com.acme.clipcascade.config;

import java.nio.ByteBuffer;
import java.time.Duration;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongSupplier;

import org.apache.tomcat.websocket.Constants;
import org.apache.tomcat.websocket.WsWebSocketContainer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.lang.NonNull;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.scheduling.concurrent.CustomizableThreadFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.BinaryMessage;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.PingMessage;
import org.springframework.web.socket.PongMessage;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.adapter.NativeWebSocketSession;
import org.springframework.web.socket.handler.AbstractWebSocketHandler;

import com.acme.clipcascade.config.ShareGuard.Reason;
import com.acme.clipcascade.config.ShareGuard.Refusal;
import com.acme.clipcascade.config.ShareRooms.Room;
import com.acme.clipcascade.constants.ServerConstants;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.MissingNode;

import jakarta.annotation.PreDestroy;
import jakarta.websocket.Session;

/**
 * Brings two people on the Share page together and passes on what they say to each other, see
 * docs/v1/SHARE.md. Anybody may connect, so every step has a limit. Frames that make no sense are
 * ignored. The log never gets a code, an id, an address, a name or a body.
 */
@Component
public class ShareWebSocketHandler extends AbstractWebSocketHandler implements ShareLine.Owner {

    public static final int VERSION = 1;

    // Several times what two devices need to describe their networks to each other.
    static final int MAX_TEXT_BYTES = 16 << 10;
    static final int MAX_RELAY_FRAME_BYTES = 300 << 10;
    static final int MAX_FRAMES_PER_MINUTE = 300;
    // Tomcat reserves two buffers of this size for each socket.
    private static final int PART_BYTES = 8 << 10;
    // Counted for a relayed frame at least, so that nobody gets millions of tiny ones for free.
    private static final int SMALLEST_RELAY_COST = 256;

    // Two for each room, and some who come and go.
    private static final int MAX_SOCKETS = 2 * ShareRooms.MAX_ROOMS + 500;
    private static final int SOCKET_COST = 64 << 10;

    private static final long MINUTE = Duration.ofMinutes(1).toNanos();
    private static final long WITHOUT_ROOM = Duration.ofSeconds(30).toNanos();
    // How long a guest waits for a host that is away, perhaps still in the app that passed the link on.
    static final Duration WAIT_FOR_HOST = ShareRooms.HOLD;
    // How long one piece may take to get out, see ShareConnection.PIECE_BYTES.
    private static final long SEND_STALL_TIMEOUT_MS = 15_000L;
    // How long Tomcat waits for somebody who does not answer a goodbye.
    private static final long CLOSE_TIMEOUT_MS = 5_000L;
    private static final long REMEMBER_REFUSALS = Duration.ofSeconds(30).toNanos();
    // A part of the frame that is just being read or written can be counted already and not be paid yet.
    private static final long RELAY_ON_ITS_WAY = MAX_RELAY_FRAME_BYTES + (32 << 10);

    /**
     * How many of the 400 threads that answer every request of this server may be busy here at one moment,
     * and for one address. See ShareUpgradeHandler.
     */
    static final int READERS = 96;
    static final int READERS_PER_ADDRESS = 8;
    private static final int TRY_AGAIN_MS = 100;

    private static final Logger logger = LoggerFactory.getLogger(ShareWebSocketHandler.class);

    // Not the server's own mapper, whose string limit follows the clipboard size setting.
    private final ObjectMapper objectMapper = new ObjectMapper();
    private final ShareLimits limits;
    private final TrafficBudget budget;
    private final LongSupplier nanoTime;
    private final int maxSockets;
    private final long maxHeldBytes;

    /** A place for one more connection, or why there is none. */
    record Admission(ShareLine line, Refusal refusal) {
    }

    private record RefusedAt(Refusal refusal, long at) {
    }

    /** For those who ask why they could not connect. */
    public record Refused(String reason, int minutes) {
    }

    private final Map<String, ShareConnection> connections = new ConcurrentHashMap<>(); // By session id.
    // Also those that are closed for everybody but Tomcat.
    private final Set<ShareLine> lines = ConcurrentHashMap.newKeySet();
    // What waits for slow visitors and the frames that are only half here, of everybody together.
    private final AtomicLong heldBytes = new AtomicLong();

    // One lock guards all of these and the room of each connection. Sending never waits, so every step is short.
    private final Object lock = new Object();
    private final ShareRooms<ShareConnection> rooms;
    private final ShareGuard guard;
    // By address, the oldest first.
    private final Map<String, RefusedAt> refusedLately = new LinkedHashMap<>() {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, RefusedAt> eldest) {
            return size() > 1_000;
        }
    };
    private long opened;
    private long paired;
    private long refused;

    // Guarded by itself.
    private final Map<String, Integer> readers = new HashMap<>();
    private int allReaders;

    // One thread for each connection that is being written to or closed, none for an idle one.
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(0, Integer.MAX_VALUE, 30, TimeUnit.SECONDS,
            new SynchronousQueue<>(), workerThreads(), new ThreadPoolExecutor.DiscardPolicy());

    @Autowired
    public ShareWebSocketHandler(ShareLimits limits, TrafficBudget budget) {
        // At most a quarter of the memory for sockets and an eighth for what waits, so that the
        // clipboard keeps working on a small server whatever visitors do here.
        this(limits, budget, System::nanoTime, (int) Math.min(MAX_SOCKETS, Runtime.getRuntime().maxMemory() / 4 / SOCKET_COST),
                Math.max(4L * QueuedConnection.MAX_WAITING_BYTES, Runtime.getRuntime().maxMemory() / 8));
    }

    /** For tests, with a clock and limits of their own. */
    public ShareWebSocketHandler(ShareLimits limits, TrafficBudget budget, LongSupplier nanoTime, int maxSockets,
            long maxHeldBytes) {
        this.budget = budget;
        this.limits = limits;
        this.nanoTime = nanoTime;
        this.maxSockets = maxSockets;
        this.maxHeldBytes = maxHeldBytes;
        this.rooms = new ShareRooms<>(nanoTime);
        this.guard = new ShareGuard(nanoTime);
    }

    private static CustomizableThreadFactory workerThreads() {
        CustomizableThreadFactory threads = new CustomizableThreadFactory("Share-");
        threads.setDaemon(true);
        return threads;
    }

    @Override
    public boolean supportsPartialMessages() {
        return true;
    }

    /* ---- Who gets a connection ---- */

    /** Asked before the request becomes a WebSocket, so that a refusal costs next to nothing. */
    Admission admit(String address, String username) {
        synchronized (lock) {
            boolean isTooOften = !guard.knocks(address);
            Refusal refusal = isTooOften ? tooOften(address) : refusal(address, username);
            if (refusal != null) {
                refused++;
                refusedLately.remove(address);
                refusedLately.put(address, new RefusedAt(refusal, nanoTime.getAsLong()));
                return new Admission(null, refusal);
            }
            guard.enter(address, limits.socketsPerAddress(username));
            ShareLine line = new ShareLine(this, address, username, nanoTime.getAsLong());
            lines.add(line);
            return new Admission(line, null);
        }
    }

    private Refusal refusal(String address, String username) {
        if (lines.size() >= maxSockets) {
            return new Refusal(Reason.FULL, 1);
        }
        if (budget.hasSaidFarTooMuch(address)) {
            return new Refusal(Reason.TRAFFIC, budget.minutesUntilItMaySay(address));
        }
        return guard.hasRoom(address, limits.socketsPerAddress(username)) ? null : new Refusal(Reason.CROWDED, 1);
    }

    private Refusal tooOften(String address) {
        return new Refusal(Reason.OFTEN, guard.minutesUntilItMayKnock(address));
    }

    /**
     * Why somebody at this address could not connect right now or a moment ago, or null. A web page only
     * learns that it did not work, so it asks for this afterwards.
     */
    public Refused whyRefused(String address) {
        synchronized (lock) {
            RefusedAt lately = refusedLately.get(address);
            Refusal refusal = lately != null && nanoTime.getAsLong() - lately.at < REMEMBER_REFUSALS ? lately.refusal
                    : guard.isKnockingTooOften(address) ? tooOften(address) : refusal(address, null);
            return refusal == null ? null : new Refused(refusal.reason().word(), refusal.minutes());
        }
    }

    @Override
    public void isGone(ShareLine line) {
        ShareConnection connection = line.connection();
        if (connection != null) { // Almost always it has said so before.
            connection.stop();
            leave(connection);
        }
        synchronized (lock) {
            if (lines.remove(line)) {
                settle(line, 0);
                guard.change(line.address(), -line.places());
            }
        }
    }

    @Override
    public boolean beginsReading(ShareLine line) {
        synchronized (readers) {
            int here = readers.getOrDefault(line.address(), 0);
            if (here >= READERS_PER_ADDRESS || allReaders >= READERS) {
                return false;
            }
            readers.put(line.address(), here + 1);
            allReaders++;
            return true;
        }
    }

    @Override
    public void endsReading(ShareLine line) {
        synchronized (readers) {
            readers.merge(line.address(), -1, (before, one) -> before > 1 ? before - 1 : null);
            allReaders--;
        }
    }

    @Override
    public void inAMoment(Runnable task) {
        // On the thread that measures the time, because it only tells Tomcat to look again.
        CompletableFuture.delayedExecutor(TRY_AGAIN_MS, TimeUnit.MILLISECONDS, Runnable::run).execute(task);
    }

    @Override
    public void afterConnectionEstablished(@NonNull WebSocketSession session) throws Exception {
        if (!(session.getAttributes().get(ShareHandshake.LINE) instanceof ShareLine line)) {
            session.close(CloseStatus.SERVER_ERROR);
            return;
        }
        session.setTextMessageSizeLimit(PART_BYTES);
        session.setBinaryMessageSizeLimit(PART_BYTES);
        if (session instanceof NativeWebSocketSession nativeSession
                && nativeSession.getNativeSession() instanceof Session jakartaSession) {
            jakartaSession.getUserProperties().put(Constants.BLOCKING_SEND_TIMEOUT_PROPERTY, SEND_STALL_TIMEOUT_MS);
            jakartaSession.getUserProperties().put(Constants.SESSION_CLOSE_TIMEOUT_PROPERTY, CLOSE_TIMEOUT_MS);
            if (jakartaSession.getContainer() instanceof WsWebSocketContainer container) {
                container.setProcessPeriod(1); // Seconds between two looks at who has not answered a goodbye. Usually 10.
            }
        }
        ShareConnection connection = new ShareConnection(session, line, nanoTime.getAsLong(), heldBytes, workers, this::leave);
        line.isOpen(connection);
        connections.put(session.getId(), connection);
        if (!session.isOpen()) { // Closed meanwhile, so nobody will tell again.
            connection.stop();
            leave(connection);
        }
    }

    @Override
    public void afterConnectionClosed(@NonNull WebSocketSession session, @NonNull CloseStatus status) {
        ShareConnection connection = connections.get(session.getId());
        if (connection != null) {
            connection.stop();
            leave(connection);
        }
    }

    /** Ends a connection without waiting for it, for example when its login ends. */
    public void close(WebSocketSession session, CloseStatus status) {
        ShareConnection connection = connections.get(session.getId());
        if (connection != null) {
            connection.close(status);
            return;
        }
        try {
            session.close(status);
        } catch (Exception e) {
            logger.debug("Could not close a connection of the Share page");
        }
    }

    /**
     * Someone has signed this device out on another one. Unlike after signing out by oneself, it does not
     * come back to its partner as a guest, neither from a line that is open nor to a place that is kept.
     */
    public void endLogin(String loginId, CloseStatus status) {
        synchronized (lock) {
            for (ShareConnection connection : connections.values()) {
                if (loginId.equals(connection.loginId())) {
                    expel(connection, status);
                }
            }
            for (Room<ShareConnection> room : rooms.keptFor(loginId)) {
                ShareConnection other = room.host() != null ? room.host() : room.guest();
                rooms.close(room);
                if (other != null) {
                    exit(other);
                    other.send(json(Map.of("type", "LEFT")));
                }
            }
        }
    }

    /** Its line has broken. The place it takes up is free only when Tomcat has let go of it, see isGone(). */
    private void leave(ShareConnection connection) {
        synchronized (lock) {
            if (connections.remove(connection.sessionId(), connection)) {
                Room<ShareConnection> room = connection.room();
                if (room != null && room.holds()) {
                    keepPlace(room, connection);
                } else if (room != null && room.host() == connection && !room.hostSpoke()) {
                    hostIsAway(room);
                } else {
                    leaveRoom(connection);
                }
            }
        }
    }

    /** Whoever breaks the rules does not come back to its partner, and nothing more of it is read. */
    private void expel(ShareConnection connection, CloseStatus status) {
        synchronized (lock) {
            leaveRoom(connection);
        }
        connection.stopReading();
        connection.closeAfterwards(status);
    }

    private void leaveRoom(ShareConnection connection) {
        Room<ShareConnection> room = connection.room();
        if (room == null) {
            return;
        }
        exit(connection);
        if (room.host() == null && !room.hostSpoke()) { // A guest who does not wait any longer. The code still works.
            rooms.stopWaiting(room);
            return;
        }
        rooms.close(room);
        ShareConnection other = room.other(connection);
        if (other != null) {
            exit(other);
            other.send(json(Map.of("type", "LEFT")));
        }
    }

    private void exit(ShareConnection connection) {
        connection.letSenderGoOn();
        connection.leaveRoom(nanoTime.getAsLong());
        setPlaces(connection, ShareGuard.FULL);
    }

    private void setPlaces(ShareConnection connection, int places) {
        ShareLine line = connection.line();
        if (places != line.places() && lines.contains(line)) {
            guard.change(line.address(), places - line.places());
            line.setPlaces(places);
        }
    }

    /**
     * One of two whose apps can both go on after that. Perhaps the person is just comparing the number in
     * another app, or walks out of the Wi-Fi. The other one waits, and what they have agreed on so far stays.
     */
    private void keepPlace(Room<ShareConnection> room, ShareConnection connection) {
        ShareConnection other = room.other(connection);
        boolean isHost = room.host() == connection;
        exit(connection);
        if (isHost) {
            rooms.hostLeaves(room, connection.address());
        } else {
            rooms.guestLeaves(room, connection.address());
        }
        room.isKeptFor(isHost, connection.loginId());
        if (other != null) {
            other.letSenderGoOn();
            tellToWait(other, room.holdTime());
        }
    }

    /** One of the two is back on another line, before or after anybody has noticed that the old one is broken. */
    private void comeBack(Room<ShareConnection> room, ShareConnection connection, boolean isHost) {
        ShareConnection before = isHost ? room.host() : room.guest();
        if (before != null) {
            exit(before);
            before.close(CloseStatus.GOING_AWAY.withReason("Replaced"));
        }
        if (isHost) {
            rooms.hostReturns(room, connection);
        } else {
            rooms.guestReturns(room, connection);
        }
        connection.enter(room);
        setPlaces(connection, ShareGuard.LITTLE);
        ShareConnection other = room.other(connection);
        if (other != null) {
            other.letSenderGoOn(); // That was the old line. The new one waits when it has to.
        }
        if (other == null) {
            tellToWait(connection, room.holdTime());
        } else if (!room.isIntroduced()) {
            introduce(room); // The host slept through all of it.
        } else {
            ShareLimits.Relay relay = limits.relay(room.host(), room.guest(), room.relayedBytes()); // Perhaps a login has ended meanwhile.
            room.allow(relay);
            other.mayRelayAgain(); // Or everything it sends would be dropped without a word, although there is a limit again.
            Map<String, Object> back = withLimit("BACK", relay);
            if (room.stays()) { // What was on its way when a line broke counts, and the apps cannot know how much that was.
                back.put("relayedBytes", room.relayedBytes());
                back.put("signalsLeft", room.signalsLeft());
            }
            TextMessage message = json(back);
            connection.send(message);
            other.send(message);
        }
    }

    /**
     * The line of the host broke before it had said anything to a guest: its phone changed networks,
     * or it shows another app now, perhaps the one that sends the link. The code goes on working.
     */
    private void hostIsAway(Room<ShareConnection> room) {
        ShareConnection host = room.host();
        exit(host);
        rooms.hostLeaves(room, host.address());
        room.isKeptFor(true, host.loginId());
        if (room.guest() != null) {
            setPlaces(room.guest(), ShareGuard.FULL);
            tellToWait(room.guest(), WAIT_FOR_HOST);
        }
    }

    private void tellToWait(ShareConnection who, Duration time) {
        who.send(json(Map.of("type", "AWAY", "seconds", time.toSeconds())));
    }

    /* ---- Text frames ---- */

    @Override
    protected void handleTextMessage(@NonNull WebSocketSession session, @NonNull TextMessage message) {
        ShareConnection connection = reading(session);
        if (connection == null) {
            return;
        }
        if (!connection.add(ByteBuffer.wrap(message.asBytes()), MAX_TEXT_BYTES, true)) {
            expel(connection, CloseStatus.TOO_BIG_TO_PROCESS);
            return;
        }
        keepMemoryFree();
        if (!message.isLast()) {
            return;
        }
        byte[] text = connection.take();
        if (!connection.countFrame(nanoTime.getAsLong(), MINUTE, MAX_FRAMES_PER_MINUTE)) {
            expel(connection, CloseStatus.POLICY_VIOLATION.withReason("Too many messages"));
            return;
        }
        if (text == null) {
            return;
        }
        JsonNode frame = parse(text);
        switch (frame.path("type").asText()) {
            case "HOST" -> host(connection, frame);
            case "JOIN" -> join(connection, frame);
            case "SIGNAL" -> signal(connection, frame, text.length);
            case "REJECT" -> reject(connection);
            case "LEAVE" -> {
                synchronized (lock) {
                    leaveRoom(connection);
                }
            }
            default -> {
                // Not for this version.
            }
        }
    }

    private boolean understands(ShareConnection connection, JsonNode frame) {
        if (frame.path("version").asInt() == VERSION) {
            return true;
        }
        connection.close(CloseStatus.POLICY_VIOLATION.withReason("Another version"));
        return false;
    }

    private void host(ShareConnection connection, JsonNode frame) {
        if (!understands(connection, frame)) {
            return;
        }
        synchronized (lock) {
            if (connection.room() != null || connection.isClosed()) {
                return;
            }
            connection.setComesBack(frame.path("holds").asBoolean(), frame.path("stays").asBoolean());
            // Whoever comes back needs nothing new, so that works also when nobody new can come.
            String resume = frame.path("resume").asText();
            Room<ShareConnection> held = frame.path("paired").asBoolean() ? rooms.findHeld(resume, true) : null;
            if (held != null) {
                comeBack(held, connection, true);
                return;
            }
            Room<ShareConnection> room = rooms.findByResume(resume);
            if (room != null) {
                goOn(room, connection);
                return;
            }
            if (!maySay(connection)) {
                return;
            }
            room = rooms.open(connection);
            if (room == null) {
                refused++;
                connection.close(CloseStatus.SERVICE_OVERLOAD.withReason("Full"));
                return;
            }
            opened++;
            connection.enter(room);
            sendRoom(room);
        }
    }

    /** The host is back on another line, with the code that people have already. */
    private void goOn(Room<ShareConnection> room, ShareConnection connection) {
        ShareConnection before = room.host();
        if (before != null) { // Nobody had noticed yet that it is broken.
            exit(before);
            before.close(CloseStatus.GOING_AWAY.withReason("Replaced"));
        }
        rooms.hostBeginsAgain(room, connection);
        connection.enter(room);
        sendRoom(room);
        if (room.guest() != null) {
            introduce(room); // Once more for the guest, whose first words got lost.
        }
    }

    private void sendRoom(Room<ShareConnection> room) {
        room.host().send(json(Map.of("type", "ROOM", "code", room.code(), "id", room.id(), "resume", room.resume(),
                "expiresInSeconds", rooms.secondsLeft(room))));
    }

    /** False when the devices of this address have used up what they may say for now. Then that has been said. */
    private boolean maySay(ShareConnection connection) {
        if (budget.maySay(connection.address())) {
            return true;
        }
        refuse(connection, new Refusal(Reason.TRAFFIC, budget.minutesUntilItMaySay(connection.address())));
        return false;
    }

    private void refuse(ShareConnection connection, Refusal refusal) {
        refused++;
        connection.send(json(Map.of("type", "TOO_MANY", "minutes", refusal.minutes(), "reason", refusal.reason().word())));
    }

    private void join(ShareConnection connection, JsonNode frame) {
        if (!understands(connection, frame)) {
            return;
        }
        boolean withDigits = !frame.has("id") && !frame.has("resume");
        synchronized (lock) {
            if (connection.room() != null || connection.isClosed()) {
                return;
            }
            connection.setComesBack(frame.path("holds").asBoolean(), frame.path("stays").asBoolean());
            boolean isBack = frame.has("resume");
            Room<ShareConnection> held = isBack ? rooms.findHeld(frame.path("resume").asText(), false) : null;
            if (held != null) {
                comeBack(held, connection, false);
                return;
            }
            if (!isBack && !maySay(connection)) {
                return;
            }
            Refusal refusal = guard.refusal(connection.address(), withDigits);
            if (refusal != null) { // Even with the right code, or guessing could go on.
                refuse(connection, refusal);
                return;
            }
            guard.joins(connection.address());
            Room<ShareConnection> room = isBack ? null : withDigits ? rooms.findByCode(frame.path("code").asText())
                    : rooms.findById(frame.path("id").asText());
            if (room == null) {
                if (withDigits) {
                    guard.wrong(connection.address());
                }
                connection.send(json(Map.of("type", "NO_ROOM")));
                return;
            }
            rooms.join(room, connection);
            connection.enter(room);
            if (room.host() == null) {
                tellToWait(connection, WAIT_FOR_HOST);
            } else {
                introduce(room);
            }
        }
    }

    private void introduce(Room<ShareConnection> room) {
        paired++;
        ShareLimits.Relay relay = limits.relay(room.host(), room.guest(), room.relayedBytes());
        room.allow(relay);
        rooms.introduce(room, room.host().comesBack() && room.guest().comesBack(), room.host().stays() && room.guest().stays());
        for (ShareConnection one : List.of(room.host(), room.guest())) {
            Map<String, Object> peer = withLimit("PEER", relay);
            if (room.holds()) { // Each one its own, so that nobody can take the place of the other.
                peer.put("resume", one == room.host() ? room.resume() : room.guestResume());
            }
            if (room.stays()) {
                peer.put("seconds", room.holdTime().toSeconds());
            }
            setPlaces(one, ShareGuard.LITTLE);
            one.send(json(peer));
        }
    }

    private static Map<String, Object> withLimit(String type, ShareLimits.Relay relay) {
        Map<String, Object> message = new HashMap<>(Map.of("type", type, "relayLimitBytes", relay.bytes()));
        if (relay.usedUp() != null) {
            message.put("usedUp", relay.usedUp().word());
        }
        return message;
    }

    private void reject(ShareConnection connection) {
        synchronized (lock) {
            Room<ShareConnection> room = connection.room();
            if (room == null || room.host() != connection || room.guest() == null && !room.waitsForGuest()) {
                return;
            }
            ShareConnection guest = room.guest();
            if (guest != null) {
                exit(guest);
                guest.send(json(Map.of("type", "REJECTED")));
            }
            rooms.removeGuest(room);
            exit(connection);
            connection.enter(room);
            sendRoom(room);
        }
    }

    /** The number of a message comes along, so that the two can find out what got lost with a line. */
    private void signal(ShareConnection connection, JsonNode frame, int length) {
        JsonNode body = frame.path("body");
        if (body.isMissingNode()) {
            return;
        }
        TextMessage signal = json(frame.path("i").canConvertToInt() && frame.path("i").isIntegralNumber()
                ? Map.of("type", "SIGNAL", "i", frame.path("i").intValue(), "body", body)
                : Map.of("type", "SIGNAL", "body", body));
        synchronized (lock) {
            ShareConnection other = partner(connection);
            if (other == null) {
                settle(connection.line(), 0);
                return;
            }
            int traffic = length + signal.getPayloadLength();
            if (!connection.room().signal(connection, traffic, nanoTime.getAsLong(), budget.maySay(connection.address()))) {
                refused++;
                expel(connection, CloseStatus.POLICY_VIOLATION.withReason("Too many messages"));
                return;
            }
            // Nobody who is already with somebody is stopped because the others at this address talk a lot.
            budget.say(connection.address(), traffic);
            connection.line().isPaid(length);
            other.line().isPaid(signal.getPayloadLength());
            other.send(signal);
        }
        keepMemoryFree();
    }

    /** Null while nobody is on the other side. */
    private static ShareConnection partner(ShareConnection connection) {
        Room<ShareConnection> room = connection.room();
        return room == null ? null : room.other(connection);
    }

    /* ---- Binary frames, passed on as they are ---- */

    @Override
    protected void handleBinaryMessage(@NonNull WebSocketSession session, @NonNull BinaryMessage message) {
        ShareConnection connection = reading(session);
        if (connection == null) {
            return;
        }
        int length = message.getPayloadLength();
        boolean wanted;
        boolean isPaid;
        synchronized (lock) {
            // Kept only when it will be passed on. The first one that is not allowed still gets its answer.
            wanted = partner(connection) != null && !connection.relayRefused();
            isPaid = !wanted && paysForNobody(connection, length);
        }
        if (!connection.add(message.getPayload(), MAX_RELAY_FRAME_BYTES, wanted)) {
            expel(connection, CloseStatus.TOO_BIG_TO_PROCESS);
            return;
        }
        if (!wanted && !isPaid) {
            settle(connection.line(), 0);
        }
        keepMemoryFree();
        if (!message.isLast()) {
            return;
        }
        byte[] frame = connection.take();
        if (frame == null) {
            return;
        }
        synchronized (lock) {
            ShareConnection other = partner(connection);
            if (other == null || connection.relayRefused()) {
                return;
            }
            passOn(connection, other, frame);
        }
        keepMemoryFree();
    }

    /**
     * The line of the receiver has just broken, and megabytes for it are still on their way here. The sender
     * did nothing wrong, so they count like what is passed on, for the pair and for the one who pays.
     */
    private boolean paysForNobody(ShareConnection connection, int length) {
        Room<ShareConnection> room = connection.room();
        if (room == null || !room.isInterrupted() || connection.relayRefused()) {
            return false;
        }
        int cost = Math.max(length, SMALLEST_RELAY_COST);
        if (!room.relay(cost) || budget.relay(room.relay().payer(), cost) != null) {
            return false;
        }
        connection.line().isPaid(length);
        return true;
    }

    private void passOn(ShareConnection connection, ShareConnection other, byte[] frame) {
        Room<ShareConnection> room = connection.room();
        int cost = Math.max(frame.length, SMALLEST_RELAY_COST);
        String usedUp = "pair";
        if (room.relay(cost)) {
            TrafficBudget.UsedUp budgetUsedUp = budget.relay(room.relay().payer(), cost);
            if (budgetUsedUp == null) {
                setPlaces(connection, ShareGuard.FULL);
                setPlaces(other, ShareGuard.FULL);
                connection.line().isPaid(frame.length);
                other.line().isPaid(frame.length);
                other.send(new BinaryMessage(frame));
                // Less when many are slow at the same time, so that nobody has to go because of others.
                other.slowDown(connection, heldBytes.get() > maxHeldBytes / 2 ? ShareConnection.ENOUGH_WAITING / 8
                        : ShareConnection.ENOUGH_WAITING);
                return;
            }
            usedUp = budgetUsedUp.word();
        }
        refused++;
        // Both, or the other one would only hear that this one has left.
        for (ShareConnection one : List.of(connection, other)) {
            if (one.refuseRelay()) {
                one.send(json(Map.of("type", "RELAY_REFUSED", "limitBytes", room.relay().bytes(), "usedUp", usedUp)));
            }
        }
    }

    /* ---- What nobody else pays for ---- */

    /**
     * Counts what went over a line and was not passed on: its first words, pings and the answers to them, and
     * anything that is only thrown away. Whoever needs far more of it than an app does has to go.
     */
    private void settle(ShareLine line, long onItsWay) {
        long bytes = line.unpaid(onItsWay);
        if (bytes == 0) {
            return;
        }
        budget.say(line.address(), bytes);
        if (line.uses(bytes, nanoTime.getAsLong())) {
            return;
        }
        ShareConnection connection = line.connection();
        if (connection != null && connection.isClosed()) {
            connection.stopReading();
        } else if (connection != null) {
            expel(connection, CloseStatus.POLICY_VIOLATION.withReason("Too much data"));
        }
    }

    /** Often, because Tomcat answers pings without asking. */
    @Scheduled(fixedRate = 1_000)
    public void settleAll() {
        for (ShareLine line : lines) {
            ShareConnection connection = line.connection();
            if (line.isClosed() || connection == null && nanoTime.getAsLong() - line.since() >= WITHOUT_ROOM) {
                isGone(line); // Tomcat did not say so, or it never became a connection.
                continue;
            }
            if (connection == null) {
                continue;
            }
            boolean isWithSomebody;
            synchronized (lock) {
                isWithSomebody = connection.room() != null && !connection.relayRefused();
            }
            settle(line, isWithSomebody ? RELAY_ON_ITS_WAY : 0);
        }
    }

    /** When everybody together takes up too much, whoever takes up most has to go. */
    private void keepMemoryFree() {
        while (heldBytes.get() > maxHeldBytes) {
            ShareConnection largest = connections.values().stream()
                    .max(Comparator.comparingInt(ShareConnection::held)).orElse(null);
            if (largest == null || largest.held() == 0) {
                return;
            }
            largest.closeTooSlow();
        }
    }

    /* ---- What happens by itself ---- */

    @Override
    protected void handlePongMessage(@NonNull WebSocketSession session, @NonNull PongMessage message) {
        reading(session);
    }

    @Scheduled(fixedRate = ServerConstants.HEARTBEAT_SEND_INTERVAL_P2P)
    public void sendAndCheckHeartbeats() {
        for (ShareConnection connection : connections.values()) {
            // While it waits for a slow receiver its answers are not read. The slow one still has to answer.
            if (!connection.isPaused() && connection.isSilentFor(ServerConstants.HEARTBEAT_RECEIVE_INTERVAL_P2P)) {
                connection.close(CloseStatus.GOING_AWAY);
            } else {
                connection.send(new PingMessage());
            }
        }
    }

    @Scheduled(fixedRate = 5_000)
    public void endWhatTookTooLong() {
        if (connections.isEmpty()) {
            return;
        }
        long now = nanoTime.getAsLong();
        synchronized (lock) {
            for (Room<ShareConnection> room : rooms.removeExpired()) {
                if (room.host() != null) {
                    exit(room.host());
                    room.host().send(json(Map.of("type", "EXPIRED")));
                } else if (room.guest() != null) {
                    exit(room.guest());
                    room.guest().send(json(Map.of("type", "NO_ROOM")));
                }
            }
            for (Room<ShareConnection> room : rooms.waitingFor(WAIT_FOR_HOST)) {
                ShareConnection guest = room.guest();
                leaveRoom(guest);
                guest.send(json(Map.of("type", "NO_ROOM", "away", true)));
            }
            for (Room<ShareConnection> room : rooms.waitedForHost()) {
                tellThatItIsOver(room, room.guest());
            }
            for (Room<ShareConnection> room : rooms.waitedForGuest()) {
                if (room.host() == null && !room.hostSpoke()) {
                    rooms.stopWaiting(room); // Perhaps somebody else comes with the code.
                } else {
                    tellThatItIsOver(room, room.host());
                }
            }
            for (ShareConnection connection : List.copyOf(connections.values())) {
                if (connection.room() == null && now - connection.withoutRoomSince() >= WITHOUT_ROOM) {
                    connection.close(CloseStatus.POLICY_VIOLATION.withReason("HOST or JOIN expected"));
                }
            }
        }
    }

    private void tellThatItIsOver(Room<ShareConnection> room, ShareConnection whoWaited) {
        rooms.close(room);
        if (whoWaited != null) {
            exit(whoWaited);
            whoWaited.send(json(Map.of("type", "LEFT", "away", true))); // It did not come back, nobody ended it.
        }
    }

    @Scheduled(fixedRate = 600_000)
    public void logCounts() {
        synchronized (lock) {
            if (opened + paired + refused > 0) {
                logger.info("Share page in the last 10 minutes: {} codes, {} pairs, {} refusals; open now: {} rooms, {} connections",
                        opened, paired, refused, rooms.size(), connections.size());
            }
            opened = paired = refused = 0;
        }
    }

    @PreDestroy
    public void shutdown() {
        workers.shutdown();
    }

    /** The connection a frame came from, or null when it is closing and its frames no longer count. */
    private ShareConnection reading(WebSocketSession session) {
        ShareConnection connection = connections.get(session.getId());
        if (connection == null || connection.isEnding()) {
            return null;
        }
        connection.seen();
        return connection;
    }

    private JsonNode parse(byte[] json) {
        try {
            JsonNode frame = objectMapper.readTree(json);
            return frame == null ? MissingNode.getInstance() : frame;
        } catch (java.io.IOException e) {
            return MissingNode.getInstance();
        }
    }

    private TextMessage json(Map<String, ?> message) {
        try {
            // Bytes, because a string could keep half a surrogate pair, which cannot be sent.
            return new TextMessage(objectMapper.writeValueAsBytes(message));
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("Could not write a frame", e);
        }
    }
}
