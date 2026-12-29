package com.acme.clipcascade.config;

import java.nio.ByteBuffer;
import java.time.Duration;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongSupplier;

import org.apache.tomcat.websocket.Constants;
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

import com.acme.clipcascade.config.ShareRooms.Room;
import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.utils.TimeUtility;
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
public class ShareWebSocketHandler extends AbstractWebSocketHandler {

    public static final int VERSION = 1;

    static final int MAX_TEXT_BYTES = 64 << 10;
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
    private static final long SEND_STALL_TIMEOUT_MS = 30_000L;

    private static final Logger logger = LoggerFactory.getLogger(ShareWebSocketHandler.class);

    // Not the server's own mapper, whose string limit follows the clipboard size setting.
    private final ObjectMapper objectMapper = new ObjectMapper();
    private final ShareLimits limits;
    private final LongSupplier nanoTime;
    private final int maxSockets;
    private final long maxHeldBytes;

    private final Map<String, ShareConnection> connections = new ConcurrentHashMap<>(); // By session id.
    // What waits for slow visitors and the frames that are only half here, of everybody together.
    private final AtomicLong heldBytes = new AtomicLong();

    // One lock guards all of these and the room of each connection. Sending never waits, so every step is short.
    private final Object lock = new Object();
    private final ShareRooms<ShareConnection> rooms;
    private final ShareGuard guard;
    private long opened;
    private long paired;
    private long refused;

    // One thread for each connection that is being written to or closed, none for an idle one.
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(0, Integer.MAX_VALUE, 30, TimeUnit.SECONDS,
            new SynchronousQueue<>(), workerThreads(), new ThreadPoolExecutor.DiscardPolicy());

    @Autowired
    public ShareWebSocketHandler(ShareLimits limits) {
        // At most a quarter of the memory for sockets and an eighth for what waits, so that the
        // clipboard keeps working on a small server whatever visitors do here.
        this(limits, System::nanoTime, (int) Math.min(MAX_SOCKETS, Runtime.getRuntime().maxMemory() / 4 / SOCKET_COST),
                Math.max(4L * QueuedConnection.MAX_WAITING_BYTES, Runtime.getRuntime().maxMemory() / 8));
    }

    /** For tests, with a clock and limits of their own. */
    public ShareWebSocketHandler(ShareLimits limits, LongSupplier nanoTime, int maxSockets, long maxHeldBytes) {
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

    @Override
    public void afterConnectionEstablished(@NonNull WebSocketSession session) throws Exception {
        session.setTextMessageSizeLimit(PART_BYTES);
        session.setBinaryMessageSizeLimit(PART_BYTES);
        if (session instanceof NativeWebSocketSession nativeSession
                && nativeSession.getNativeSession() instanceof Session jakartaSession) {
            jakartaSession.getUserProperties().put(Constants.BLOCKING_SEND_TIMEOUT_PROPERTY, SEND_STALL_TIMEOUT_MS);
        }

        String address = (String) session.getAttributes().getOrDefault(ShareHandshake.ADDRESS, "unknown");
        String username = ShareHandshake.username(session);
        ShareConnection connection = new ShareConnection(session, address, username, nanoTime.getAsLong(), heldBytes,
                workers, this::leave);
        CloseStatus refusal = null;
        synchronized (lock) {
            if (connections.size() >= maxSockets) {
                refusal = CloseStatus.SERVICE_OVERLOAD.withReason("Full");
            } else if (!guard.enter(address, limits.socketsPerAddress(username))) {
                refusal = CloseStatus.POLICY_VIOLATION.withReason("Too many connections");
            } else {
                connections.put(session.getId(), connection);
            }
        }
        if (refusal != null) {
            session.close(refusal);
        } else if (!session.isOpen()) { // Closed meanwhile, so nobody will tell again.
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

    private void leave(ShareConnection connection) {
        synchronized (lock) {
            if (connections.remove(connection.sessionId(), connection)) {
                guard.leave(connection.address());
                leaveRoom(connection);
            }
        }
    }

    private void leaveRoom(ShareConnection connection) {
        Room<ShareConnection> room = connection.room();
        if (room == null) {
            return;
        }
        rooms.close(room);
        connection.leaveRoom(nanoTime.getAsLong());
        ShareConnection other = room.other(connection);
        if (other != null) {
            other.leaveRoom(nanoTime.getAsLong());
            other.send(json(Map.of("type", "LEFT")));
        }
    }

    /* ---- Text frames ---- */

    @Override
    protected void handleTextMessage(@NonNull WebSocketSession session, @NonNull TextMessage message) {
        ShareConnection connection = reading(session);
        if (connection == null) {
            return;
        }
        if (!connection.add(ByteBuffer.wrap(message.asBytes()), MAX_TEXT_BYTES, true)) {
            connection.close(CloseStatus.TOO_BIG_TO_PROCESS);
            return;
        }
        keepMemoryFree();
        if (!message.isLast()) {
            return;
        }
        byte[] text = connection.take();
        if (!connection.countFrame(nanoTime.getAsLong(), MINUTE, MAX_FRAMES_PER_MINUTE)) {
            connection.close(CloseStatus.POLICY_VIOLATION.withReason("Too many messages"));
            return;
        }
        if (text == null) {
            return;
        }
        JsonNode frame = parse(text);
        switch (frame.path("type").asText()) {
            case "HOST" -> host(connection, frame);
            case "JOIN" -> join(connection, frame);
            case "SIGNAL" -> signal(connection, frame.path("body"));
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
            Room<ShareConnection> room = rooms.open(connection);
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

    private void sendRoom(Room<ShareConnection> room) {
        room.host().send(json(Map.of("type", "ROOM", "code", room.code(), "id", room.id(),
                "expiresInSeconds", ShareRooms.EXPIRES_SECONDS)));
    }

    private void join(ShareConnection connection, JsonNode frame) {
        if (!understands(connection, frame)) {
            return;
        }
        boolean withDigits = !frame.has("id");
        synchronized (lock) {
            if (connection.room() != null || connection.isClosed()) {
                return;
            }
            int minutes = guard.minutesToWait(connection.address(), withDigits);
            if (minutes > 0) { // Even with the right code, or guessing could go on.
                refused++;
                connection.send(json(Map.of("type", "TOO_MANY", "minutes", minutes)));
                return;
            }
            Room<ShareConnection> room = withDigits ? rooms.findByCode(frame.path("code").asText())
                    : rooms.findById(frame.path("id").asText());
            if (room == null) {
                guard.wrong(connection.address());
                connection.send(json(Map.of("type", "NO_ROOM")));
                return;
            }
            paired++;
            rooms.join(room, connection, limits.relayLimitBytes(room.host().username(), connection.username()));
            connection.enter(room);
            TextMessage peer = json(Map.of("type", "PEER", "relayLimitBytes", room.relayLimitBytes()));
            room.host().send(peer);
            connection.send(peer);
        }
    }

    private void reject(ShareConnection connection) {
        synchronized (lock) {
            Room<ShareConnection> room = connection.room();
            if (room == null || room.host() != connection || room.guest() == null) {
                return;
            }
            ShareConnection guest = room.guest();
            guest.leaveRoom(nanoTime.getAsLong());
            guest.send(json(Map.of("type", "REJECTED")));
            rooms.removeGuest(room);
            connection.enter(room);
            sendRoom(room);
        }
    }

    private void signal(ShareConnection connection, JsonNode body) {
        if (body.isMissingNode()) {
            return;
        }
        TextMessage signal = json(Map.of("type", "SIGNAL", "body", body));
        synchronized (lock) {
            ShareConnection other = partner(connection);
            if (other == null) {
                return;
            }
            if (!connection.room().signal(signal.getPayloadLength())) {
                refused++;
                connection.close(CloseStatus.POLICY_VIOLATION.withReason("Too many messages"));
                return;
            }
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
        boolean wanted;
        synchronized (lock) {
            // Kept only when it will be passed on. The first one that is not allowed still gets its answer.
            wanted = partner(connection) != null && !connection.relayRefused();
        }
        if (!connection.add(message.getPayload(), MAX_RELAY_FRAME_BYTES, wanted)) {
            connection.close(CloseStatus.TOO_BIG_TO_PROCESS);
            return;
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
            if (connection.room().relay(Math.max(frame.length, SMALLEST_RELAY_COST))) {
                other.send(new BinaryMessage(frame));
            } else if (connection.refuseRelay()) {
                refused++;
                connection.send(json(Map.of("type", "RELAY_REFUSED",
                        "limitBytes", connection.room().relayLimitBytes())));
            }
        }
        keepMemoryFree();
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
        long now = TimeUtility.getCurrentTimeInMilliseconds();
        for (ShareConnection connection : connections.values()) {
            if (now - connection.lastSeen() > ServerConstants.HEARTBEAT_RECEIVE_INTERVAL_P2P) {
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
                room.host().leaveRoom(now);
                room.host().send(json(Map.of("type", "EXPIRED")));
            }
            for (ShareConnection connection : List.copyOf(connections.values())) {
                if (connection.room() == null && now - connection.withoutRoomSince() >= WITHOUT_ROOM) {
                    connection.close(CloseStatus.POLICY_VIOLATION.withReason("HOST or JOIN expected"));
                }
            }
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
        if (connection == null || connection.isClosed()) {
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
