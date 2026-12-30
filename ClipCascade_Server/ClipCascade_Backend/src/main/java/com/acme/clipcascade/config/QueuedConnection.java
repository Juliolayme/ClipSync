package com.acme.clipcascade.config;

import java.io.IOException;
import java.time.Duration;
import java.util.ArrayDeque;
import java.util.Queue;
import java.util.concurrent.Executor;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.socket.BinaryMessage;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;

/**
 * One WebSocket connection. What goes to it waits in a bounded queue and is written on a thread of
 * its own, so sending never blocks and a slow device costs nobody else anything.
 */
abstract class QueuedConnection {

    static final int MAX_WAITING_BYTES = 8 << 20;
    // Counted for each waiting frame, so that tiny frames cannot use much more memory than they claim.
    static final int FRAME_COST = 256;

    private static final Logger logger = LoggerFactory.getLogger(QueuedConnection.class);

    private record Waiting(WebSocketMessage<?> message, int cost) {
    }

    private final WebSocketSession session;
    private final Executor workers;

    // Not the time of day, which jumps when somebody sets the clock.
    private volatile long lastSeen = System.nanoTime();

    private final Queue<Waiting> queue = new ArrayDeque<>();
    private int waitingBytes;
    private boolean writing;
    private boolean closed;
    private CloseStatus closesWith; // once the queue is empty, null when it does not close

    QueuedConnection(WebSocketSession session, Executor workers) {
        this.session = session;
        this.workers = workers;
    }

    /** What the log calls it. */
    abstract String description();

    /** Runs once on a thread of its own when this side ends the connection. */
    abstract void onClose();

    /** Told each time more or less is waiting than before. */
    void waitingChanged(int bytes) {
    }

    String sessionId() {
        return session.getId();
    }

    void seen() {
        lastSeen = System.nanoTime();
    }

    boolean isSilentFor(int milliseconds) {
        return System.nanoTime() - lastSeen > Duration.ofMillis(milliseconds).toNanos();
    }

    void send(WebSocketMessage<?> message) {
        // Asked now, because writing a binary message empties it.
        int cost = message.getPayloadLength() + FRAME_COST;
        synchronized (this) {
            if (closed || closesWith != null) {
                return;
            }
            if (waitingBytes + cost <= MAX_WAITING_BYTES) {
                waitingBytes += cost;
                waitingChanged(cost);
                queue.add(new Waiting(message, cost));
                if (!writing) {
                    writing = true;
                    workers.execute(this::writeQueue);
                }
                return;
            }
        }
        closeTooSlow();
    }

    void closeTooSlow() {
        logger.info("{} is too slow, closing it", description());
        close(CloseStatus.SERVICE_OVERLOAD.withReason("Too slow"));
    }

    private void writeQueue() {
        for (Waiting next = next(null); next != null; next = next(next)) {
            try {
                write(session, next.message());
            } catch (Exception e) {
                logger.debug("Could not write to {}", description());
                close(CloseStatus.SERVER_ERROR);
                return;
            }
        }
        CloseStatus status;
        synchronized (this) {
            status = closesWith;
        }
        if (status != null) {
            close(status);
        }
    }

    /** What has been said already still gets out, because it can be the reason. Nothing new does. */
    void closeAfterwards(CloseStatus status) {
        synchronized (this) {
            closesWith = status;
            if (writing) {
                return;
            }
        }
        close(status);
    }

    /** Waits until all of it is on its way. */
    void write(WebSocketSession session, WebSocketMessage<?> message) throws IOException {
        session.sendMessage(message);
        if (message instanceof BinaryMessage) {
            // Whoever takes files slowly is there, although the answer to a ping only comes after all of them.
            // A ping of ours says nothing: it also gets out when nobody is there any more.
            seen();
        }
    }

    private synchronized Waiting next(Waiting written) {
        if (written != null && !closed) { // Closing has already given everything back.
            waitingBytes -= written.cost();
            waitingChanged(-written.cost());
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
            onClose();
            try {
                session.close(status);
            } catch (Exception e) {
                logger.debug("Could not close {}", description());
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
        waitingChanged(-waitingBytes);
        waitingBytes = 0;
        return true;
    }

    synchronized boolean isClosed() {
        return closed;
    }

    /** Closed, or it will be as soon as everything has got out. */
    synchronized boolean isEnding() {
        return closed || closesWith != null;
    }

    synchronized int waitingBytes() {
        return waitingBytes;
    }
}
