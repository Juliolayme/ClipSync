package com.acme.clipcascade.config;

import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Executor;
import java.util.function.Consumer;

import org.springframework.web.socket.WebSocketSession;

/** One connection to /filesharing. */
class FileShareConnection extends QueuedConnection {

    // Devices send one transfer at a time, so an older one than these has ended.
    private static final int REMEMBERED_TRANSFERS = 64;

    private final UUID id = UUID.randomUUID();
    private final String username;
    private final String loginId;
    private final Consumer<FileShareConnection> onClose;

    private volatile Map<String, String> device;

    // Only used by the thread that reads this connection.
    private final Map<UUID, Long> relayedBytes = new LinkedHashMap<>(16, 0.75f, true) {
        @Override
        protected boolean removeEldestEntry(Map.Entry<UUID, Long> eldest) {
            return size() > REMEMBERED_TRANSFERS;
        }
    };

    FileShareConnection(WebSocketSession session, String username, String loginId, Executor workers,
            Consumer<FileShareConnection> onClose) {
        super(session, workers);
        this.username = username;
        this.loginId = loginId;
        this.onClose = onClose;
    }

    @Override
    String description() {
        return "File sharing connection " + sessionId();
    }

    @Override
    void onClose() {
        onClose.accept(this);
    }

    UUID id() {
        return id;
    }

    String username() {
        return username;
    }

    String loginId() {
        return loginId;
    }

    /** What the other devices are told about this one, null before its HELLO. */
    Map<String, String> device() {
        return device;
    }

    /** features and session can be empty. session: what the device calls itself in sealed messages. */
    void introduce(String name, String kind, String features, String session) {
        Map<String, String> known = new HashMap<>(Map.of("id", id.toString(), "name", name, "kind", kind));
        if (!features.isEmpty()) {
            known.put("features", features);
        }
        if (!session.isEmpty()) {
            known.put("session", session);
        }
        device = Map.copyOf(known);
    }

    Map<UUID, Long> relayedBytes() {
        return relayedBytes;
    }
}
