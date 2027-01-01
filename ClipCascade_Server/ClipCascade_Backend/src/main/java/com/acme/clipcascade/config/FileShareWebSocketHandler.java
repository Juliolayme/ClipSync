package com.acme.clipcascade.config;

import static org.springframework.web.socket.server.support.HttpSessionHandshakeInterceptor.HTTP_SESSION_ID_ATTR_NAME;

import java.nio.ByteBuffer;
import java.security.Principal;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

import org.apache.tomcat.websocket.Constants;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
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

import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.service.SignedInDevices;
import com.acme.clipcascade.utils.KeyForms;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.MissingNode;

import jakarta.annotation.PreDestroy;
import jakarta.websocket.Session;

/**
 * Lets the devices of one user agree on sending files, and passes the files on when the devices
 * cannot reach each other. See docs/v1/FILE_SHARE.md. Frames that make no sense are ignored.
 */
@Component
public class FileShareWebSocketHandler extends AbstractWebSocketHandler {

    public static final int VERSION = 1;

    static final int MAX_TEXT_BYTES = 64 << 10;
    static final int MAX_RELAY_FRAME_BYTES = 300 << 10;

    private static final int RELAY_HEADER_BYTES = 32; // Two ids.
    private static final int RECORD_OVERHEAD_BYTES = 17; // Record type and tag.
    // For the start and end records of up to 500 files, so that files of exactly the limit still pass.
    private static final int FILE_FRAMING_BYTES = 64 << 10;
    private static final long REFUSED = -1;

    private static final int MAX_NAME_LENGTH = 64;
    public static final Set<String> KINDS = Set.of("windows", "mac", "linux", "android");
    // Words for what an app can do beyond version 1. The server passes them on, whether it knows them or not.
    private static final Pattern FEATURES = Pattern.compile("[a-z0-9]{1,20}( [a-z0-9]{1,20}){0,9}");
    private static final String HELD = "held"; // The one that it does know, see HeldFiles.
    private static final long HELLO_TIMEOUT_SECONDS = 10;
    private static final long SEND_STALL_TIMEOUT_MS = 30_000L;

    private static final Logger logger = LoggerFactory.getLogger(FileShareWebSocketHandler.class);

    // Not the server's own mapper, whose string limit follows the clipboard size setting.
    private final ObjectMapper objectMapper = new ObjectMapper();
    private final long maxGlobalConnections;
    private final long maxConnectionsPerUser;
    private final long relayLimitBytes;
    private final TrafficBudget budget;
    private final SignedInDevices signedInDevices;

    private final Map<String, FileShareConnection> connections = new ConcurrentHashMap<>(); // By session id.
    private final Map<String, Map<UUID, FileShareConnection>> rooms = new ConcurrentHashMap<>(); // By username.

    // One thread for each connection that is being written to or closed, none for an idle one.
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(0, Integer.MAX_VALUE, 30, TimeUnit.SECONDS,
            new SynchronousQueue<>(), workerThreads(), new ThreadPoolExecutor.DiscardPolicy());

    public FileShareWebSocketHandler(ClipCascadeProperties clipCascadeProperties, TrafficBudget budget,
            SignedInDevices signedInDevices) {
        this.budget = budget;
        this.signedInDevices = signedInDevices;
        this.maxGlobalConnections = clipCascadeProperties.getMaxWsGlobalConnections();
        this.maxConnectionsPerUser = clipCascadeProperties.getMaxWsConnectionsPerUser();
        this.relayLimitBytes = clipCascadeProperties.getFileRelayLimitInBytes();
    }

    private static CustomizableThreadFactory workerThreads() {
        CustomizableThreadFactory threads = new CustomizableThreadFactory("FileShare-");
        threads.setDaemon(true);
        return threads;
    }

    @Override
    public void afterConnectionEstablished(@NonNull WebSocketSession session) throws Exception {
        Principal principal = session.getPrincipal();
        if (principal == null) {
            session.close(CloseStatus.POLICY_VIOLATION);
            return;
        }
        session.setTextMessageSizeLimit(MAX_TEXT_BYTES);
        session.setBinaryMessageSizeLimit(MAX_RELAY_FRAME_BYTES);
        if (session instanceof NativeWebSocketSession nativeSession
                && nativeSession.getNativeSession() instanceof Session jakartaSession) {
            jakartaSession.getUserProperties().put(Constants.BLOCKING_SEND_TIMEOUT_PROPERTY, SEND_STALL_TIMEOUT_MS);
        }

        FileShareConnection connection = new FileShareConnection(session, principal.getName(),
                (String) session.getAttributes().get(HTTP_SESSION_ID_ATTR_NAME), workers, this::leave);
        connections.put(session.getId(), connection);
        if (!join(connection)) {
            logger.warn("Too many file sharing connections, closing {}", session.getId());
            connection.close(CloseStatus.POLICY_VIOLATION.withReason("Too many connections"));
            return;
        }
        if (!session.isOpen()) { // Closed meanwhile, so nobody will tell again.
            connection.stop();
            leave(connection);
            return;
        }
        CompletableFuture.delayedExecutor(HELLO_TIMEOUT_SECONDS, TimeUnit.SECONDS, workers).execute(() -> {
            if (connection.device() == null) {
                refuse(connection);
            }
        });
    }

    @Override
    public void afterConnectionClosed(@NonNull WebSocketSession session, @NonNull CloseStatus status) {
        FileShareConnection connection = connections.get(session.getId());
        if (connection != null) {
            connection.stop();
            leave(connection);
        }
    }

    /** Ends a connection without waiting for it, for example when its login ends. */
    public void close(WebSocketSession session, CloseStatus status) {
        FileShareConnection connection = connections.get(session.getId());
        if (connection != null) {
            connection.close(status);
            return;
        }
        try {
            session.close(status);
        } catch (Exception e) {
            logger.debug("Could not close file sharing connection {}", session.getId());
        }
    }

    /**
     * Someone has signed this device out on another one. The others are told, because a file can be on its
     * way between two of them without the server, and otherwise they would wait for the device to come back.
     */
    public void endLogin(String loginId, CloseStatus status) {
        for (FileShareConnection connection : connections.values()) {
            if (!loginId.equals(connection.loginId())) {
                continue;
            }
            rooms.computeIfPresent(connection.username(), (username, room) -> {
                if (room.containsKey(connection.id()) && connection.device() != null) {
                    TextMessage message = json(Map.of("type", "SIGNED_OUT", "id", connection.id()));
                    room.values().stream().filter(other -> other.device() != null && !loginId.equals(other.loginId()))
                            .forEach(other -> other.send(message));
                }
                return room;
            });
            connection.close(status);
        }
    }

    private boolean join(FileShareConnection connection) {
        if (maxGlobalConnections != -1 && connections.size() > maxGlobalConnections) {
            return false;
        }
        Map<UUID, FileShareConnection> joined = rooms.compute(connection.username(), (username, existing) -> {
            Map<UUID, FileShareConnection> room = existing == null ? new ConcurrentHashMap<>() : existing;
            if (maxConnectionsPerUser == -1 || room.size() < maxConnectionsPerUser) {
                room.put(connection.id(), connection);
            }
            return room.isEmpty() ? null : room;
        });
        return joined != null && joined.containsKey(connection.id());
    }

    private void leave(FileShareConnection connection) {
        connections.remove(connection.sessionId(), connection);
        rooms.computeIfPresent(connection.username(), (username, room) -> {
            if (room.remove(connection.id()) != null && connection.device() != null) {
                sendDevices(room);
            }
            return room.isEmpty() ? null : room;
        });
    }

    @Override
    protected void handleTextMessage(@NonNull WebSocketSession session, @NonNull TextMessage message) {
        FileShareConnection connection = reading(session);
        if (connection == null) {
            return;
        }
        if (message.getPayloadLength() > MAX_TEXT_BYTES) { // The size limit of the session counts characters.
            connection.close(CloseStatus.TOO_BIG_TO_PROCESS);
            return;
        }
        JsonNode frame = parse(message.getPayload());
        String type = frame.path("type").asText();
        if (connection.device() == null) {
            handleHello(connection, type, frame);
        } else if ("MESSAGE".equals(type)) {
            passOn(connection, frame.path("to"), frame.path("body"));
        }
    }

    private void handleHello(FileShareConnection connection, String type, JsonNode hello) {
        String kind = hello.path("kind").asText();
        if (!"HELLO".equals(type) || hello.path("version").asInt() != VERSION || !KINDS.contains(kind)) {
            refuse(connection);
            return;
        }
        String name = cleanName(hello.path("name").asText());
        String features = FEATURES.matcher(hello.path("features").asText()).matches() ? hello.path("features").asText() : "";
        String session = KeyForms.isConnectionName(hello.path("session").asText()) ? hello.path("session").asText() : "";
        // Inside the room's turn, so that all its devices get the lists in the same order.
        rooms.computeIfPresent(connection.username(), (username, room) -> {
            if (room.containsKey(connection.id())) {
                connection.introduce(name.isEmpty() ? kind : name, kind, features, session);
                connection.send(json(Map.of("type", "WELCOME", "id", connection.id())));
                sendDevices(room);
            }
            return room;
        });
        if (connection.device() != null && connection.loginId() != null) {
            signedInDevices.introduced(connection.loginId(), name, kind, List.of(features.split(" ")).contains(HELD));
        }
    }

    /** Without control characters and not too long. Can be empty. */
    public static String cleanName(String name) {
        String clean = name.replaceAll("\\p{Cc}", "").strip();
        return clean.codePointCount(0, clean.length()) <= MAX_NAME_LENGTH ? clean
                : clean.substring(0, clean.offsetByCodePoints(0, MAX_NAME_LENGTH)).strip();
    }

    private void sendDevices(Map<UUID, FileShareConnection> room) {
        List<Map<String, String>> devices = room.values().stream()
                .map(FileShareConnection::device).filter(Objects::nonNull).toList();
        TextMessage message = json(Map.of("type", "DEVICES", "devices", devices));
        room.values().stream().filter(connection -> connection.device() != null)
                .forEach(connection -> connection.send(message));
    }

    /** Something has changed about files that are kept for the device with this id, or that it has sent. */
    public void tellHeld(String username, String deviceId) {
        rooms.getOrDefault(username, Map.of()).values().stream()
                .filter(connection -> connection.device() != null && connection.loginId() != null
                        && deviceId.equals(SignedInDevices.idOf(connection.loginId())))
                .forEach(connection -> connection.send(json(Map.of("type", "HELD"))));
    }

    private void passOn(FileShareConnection sender, JsonNode to, JsonNode body) {
        if (!to.isTextual() || body.isMissingNode()) {
            return;
        }
        FileShareConnection target = null;
        try {
            target = device(sender.username(), UUID.fromString(to.asText()));
        } catch (IllegalArgumentException e) {
            // Not an id, so not a device either.
        }
        if (target == null) {
            sender.send(json(Map.of("type", "GONE", "id", to.asText())));
            return;
        }
        target.send(json(Map.of("type", "MESSAGE", "from", sender.id(), "body", body)));
    }

    @Override
    protected void handleBinaryMessage(@NonNull WebSocketSession session, @NonNull BinaryMessage message) {
        FileShareConnection sender = reading(session);
        if (sender == null) {
            return;
        }
        if (sender.device() == null) {
            refuse(sender);
            return;
        }
        ByteBuffer frame = message.getPayload();
        if (frame.remaining() <= RELAY_HEADER_BYTES) {
            return;
        }
        UUID targetId = new UUID(frame.getLong(), frame.getLong());
        UUID transfer = new UUID(frame.getLong(), frame.getLong());
        if (!withinRelayLimit(sender, transfer, frame.remaining())) {
            return;
        }
        FileShareConnection target = device(sender.username(), targetId);
        if (target == null) {
            sender.send(json(Map.of("type", "GONE", "id", targetId)));
            return;
        }
        // A copy, because the container uses its buffer again for the next frame.
        ByteBuffer relayed = ByteBuffer.allocate(RELAY_HEADER_BYTES + frame.remaining())
                .putLong(sender.id().getMostSignificantBits()).putLong(sender.id().getLeastSignificantBits())
                .putLong(transfer.getMostSignificantBits()).putLong(transfer.getLeastSignificantBits())
                .put(frame).flip();
        target.send(new BinaryMessage(relayed));
    }

    private boolean withinRelayLimit(FileShareConnection sender, UUID transfer, int recordBytes) {
        long before = sender.relayedBytes().getOrDefault(transfer, 0L);
        if (before == REFUSED) {
            return false;
        }
        long total = before + Math.max(0, recordBytes - RECORD_OVERHEAD_BYTES);
        String usedUp = "transfer";
        if (relayLimitBytes == -1 || relayLimitBytes > 0 && total <= relayLimitBytes + FILE_FRAMING_BYTES) {
            TrafficBudget.UsedUp budgetUsedUp = budget.relay(TrafficBudget.account(sender.username()), RELAY_HEADER_BYTES + recordBytes);
            if (budgetUsedUp == null) {
                if (relayLimitBytes != -1) {
                    sender.relayedBytes().put(transfer, total);
                }
                return true;
            }
            usedUp = budgetUsedUp.word();
        }
        sender.relayedBytes().put(transfer, REFUSED);
        logger.debug("Transfer {} is over the relay limit", transfer);
        sender.send(json(Map.of("type", "RELAY_REFUSED", "transfer", transfer, "limitBytes", relayLimitBytes, "usedUp", usedUp)));
        return false;
    }

    @Override
    protected void handlePongMessage(@NonNull WebSocketSession session, @NonNull PongMessage message) {
        reading(session);
    }

    @Scheduled(fixedRate = ServerConstants.HEARTBEAT_SEND_INTERVAL_P2P)
    public void sendAndCheckHeartbeats() {
        for (FileShareConnection connection : connections.values()) {
            if (connection.isSilentFor(ServerConstants.HEARTBEAT_RECEIVE_INTERVAL_P2P)) {
                connection.close(CloseStatus.GOING_AWAY);
            } else {
                connection.send(new PingMessage());
            }
        }
    }

    @PreDestroy
    public void shutdown() {
        workers.shutdown();
    }

    /** The connection a frame came from, or null when it is closing and its frames no longer count. */
    private FileShareConnection reading(WebSocketSession session) {
        FileShareConnection connection = connections.get(session.getId());
        if (connection == null || connection.isClosed()) {
            return null;
        }
        connection.seen();
        return connection;
    }

    /** Only ever finds devices of the given user. */
    private FileShareConnection device(String username, UUID id) {
        FileShareConnection connection = rooms.getOrDefault(username, Map.of()).get(id);
        return connection == null || connection.device() == null ? null : connection;
    }

    private void refuse(FileShareConnection connection) {
        connection.close(CloseStatus.POLICY_VIOLATION.withReason("HELLO expected"));
    }

    private JsonNode parse(String json) {
        try {
            return objectMapper.readTree(json);
        } catch (JsonProcessingException e) {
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
