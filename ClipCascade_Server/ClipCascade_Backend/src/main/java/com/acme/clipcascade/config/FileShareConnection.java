package com.acme.clipcascade.config;

import java.util.ArrayDeque;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Queue;
import java.util.UUID;
import java.util.concurrent.Executor;
import java.util.function.Consumer;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;

import com.acme.clipcascade.utils.TimeUtility;

/**
 * One connection to /filesharing. What goes to it waits in a bounded queue and is written on a
 * thread of its own, so sending never blocks and a slow device costs nobody else anything.
 */
class FileShareConnection {

    static final int MAX_WAITING_BYTES = 8 << 20;
    // Counted for each waiting frame, so that tiny frames cannot use much more memory than they claim.
    private static final int FRAME_COST = 256;
    // Devices send one transfer at a time, so an older one than these has ended.
    private static final int REMEMBERED_TRANSFERS = 64;

    private static final Logger logger = LoggerFactory.getLogger(FileShareConnection.class);

    private record Waiting(WebSocketMessage<?> message, int cost) {
    }

    private final UUID id = UUID.randomUUID();
    private final WebSocketSession session;
    private final String username;
    private final Executor workers;
    private final Consumer<FileShareConnection> onClose;

    private volatile Map<String, String> device;
    private volatile long lastSeen = TimeUtility.getCurrentTimeInMilliseconds();

    private final Queue<Waiting> queue = new ArrayDeque<>();
    private int waitingBytes;
    private boolean writing;
    private boolean closed;

    // Only used by the thread that reads this connection.
    private final Map<UUID, Long> relayedBytes = new LinkedHashMap<>(16, 0.75f, true) {
        @Override
        protected boolean removeEldestEntry(Map.Entry<UUID, Long> eldest) {
            return size() > REMEMBERED_TRANSFERS;
        }
    };

    FileShareConnection(WebSocketSession session, String username, Executor workers,
            Consumer<FileShareConnection> onClose) {
        this.session = session;
        this.username = username;
        this.workers = workers;
        this.onClose = onClose;
    }

    UUID id() {
        return id;
    }

    String sessionId() {
        return session.getId();
    }

    String username() {
        return username;
    }

    /** What the other devices are told about this one, null before its HELLO. */
    Map<String, String> device() {
        return device;
    }

    void introduce(String name, String kind) {
        device = Map.of("id", id.toString(), "name", name, "kind", kind);
    }

    void seen() {
        lastSeen = TimeUtility.getCurrentTimeInMilliseconds();
    }

    long lastSeen() {
        return lastSeen;
    }

    Map<UUID, Long> relayedBytes() {
        return relayedBytes;
    }

    void send(WebSocketMessage<?> message) {
        // Asked now, because writing a binary message empties it.
        int cost = message.getPayloadLength() + FRAME_COST;
        synchronized (this) {
            if (closed) {
                return;
            }
            if (waitingBytes + cost <= MAX_WAITING_BYTES) {
                waitingBytes += cost;
                queue.add(new Waiting(message, cost));
                if (!writing) {
                    writing = true;
                    workers.execute(this::writeQueue);
                }
                return;
            }
        }
        logger.info("File sharing connection {} is too slow, closing it", sessionId());
        close(CloseStatus.SERVICE_OVERLOAD.withReason("Too slow"));
    }

    private void writeQueue() {
        for (Waiting next = next(null); next != null; next = next(next)) {
            try {
                session.sendMessage(next.message());
            } catch (Exception e) {
                logger.debug("Could not write to file sharing connection {}", sessionId());
                close(CloseStatus.SERVER_ERROR);
                return;
            }
        }
    }

    private synchronized Waiting next(Waiting written) {
        if (written != null) {
            waitingBytes -= written.cost();
        }
        Waiting next = queue.poll();
        writing = next != null;
        return next;
    }

    /** Takes effect at once. The socket itself closes later, because that waits for a write in progress. */
    void close(CloseStatus status) {
        if (!stop()) {
            return;
        }
        workers.execute(() -> {
            onClose.accept(this);
            try {
                session.close(status);
            } catch (Exception e) {
                logger.debug("Could not close file sharing connection {}", sessionId());
            }
        });
    }

    /** From now on nothing goes in or out. False if that was already so. */
    synchronized boolean stop() {
        if (closed) {
            return false;
        }
        closed = true;
        queue.clear();
        return true;
    }

    synchronized boolean isClosed() {
        return closed;
    }
}
