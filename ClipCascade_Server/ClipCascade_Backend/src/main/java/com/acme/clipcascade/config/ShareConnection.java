package com.acme.clipcascade.config;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.concurrent.Executor;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.Consumer;

import org.springframework.web.socket.WebSocketSession;

import com.acme.clipcascade.config.ShareRooms.Room;

/**
 * One connection to /sharing. Frames arrive in small parts and are put together here, so that a
 * visitor who only waits needs no large buffer.
 */
class ShareConnection extends QueuedConnection {

    private final String address;
    private final String username;
    private final AtomicLong heldByAll;
    private final Consumer<ShareConnection> onClose;

    // These three belong to whoever holds the lock of the handler.
    private Room<ShareConnection> room;
    private long withoutRoomSince;
    private boolean relayRefused;

    // Only used by the thread that reads this connection.
    private ByteArrayOutputStream parts;
    private int partsLength;
    private boolean dropping;
    private long minuteStart;
    private int framesThisMinute;

    // Guarded by this. The memory of the parts.
    private int partsHeld;

    ShareConnection(WebSocketSession session, String address, String username, long now, AtomicLong heldByAll,
            Executor workers, Consumer<ShareConnection> onClose) {
        super(session, workers);
        this.address = address;
        this.username = username;
        this.heldByAll = heldByAll;
        this.onClose = onClose;
        this.withoutRoomSince = now;
        this.minuteStart = now;
    }

    /** Without anything that tells one visitor from another. */
    @Override
    String description() {
        return "A connection of the Share page";
    }

    @Override
    void onClose() {
        onClose.accept(this);
    }

    String address() {
        return address;
    }

    /** Null for guests. */
    String username() {
        return username;
    }

    Room<ShareConnection> room() {
        return room;
    }

    long withoutRoomSince() {
        return withoutRoomSince;
    }

    void enter(Room<ShareConnection> newRoom) {
        room = newRoom;
        relayRefused = false;
    }

    void leaveRoom(long now) {
        room = null;
        withoutRoomSince = now;
    }

    /** True only the first time in each room. */
    boolean refuseRelay() {
        boolean first = !relayRefused;
        relayRefused = true;
        return first;
    }

    boolean relayRefused() {
        return relayRefused;
    }

    /** Counts one more text frame. False when there were too many within a minute. */
    boolean countFrame(long now, long minute, int allowed) {
        if (now - minuteStart >= minute) {
            minuteStart = now;
            framesThisMinute = 0;
        }
        return ++framesThisMinute <= allowed;
    }

    /** Adds the next part of a frame. False when the frame gets too long. An unwanted frame is only counted. */
    boolean add(ByteBuffer part, int maxLength, boolean wanted) {
        partsLength += part.remaining();
        dropping |= !wanted;
        if (partsLength > maxLength) {
            return false;
        }
        if (dropping) {
            release();
        } else if (hold(part.remaining())) {
            if (parts == null) {
                parts = new ByteArrayOutputStream(part.remaining());
            }
            // Copied, because the container uses its buffer again.
            byte[] bytes = new byte[part.remaining()];
            part.get(bytes);
            parts.writeBytes(bytes);
        }
        return true;
    }

    /** The whole frame after its last part, or null when it was not wanted. */
    byte[] take() {
        byte[] frame = dropping || parts == null ? null : parts.toByteArray();
        release();
        partsLength = 0;
        dropping = false;
        return frame;
    }

    private void release() {
        parts = null;
        letGo();
    }

    private synchronized boolean hold(int bytes) {
        if (isClosed()) {
            return false;
        }
        partsHeld += bytes;
        waitingChanged(bytes);
        return true;
    }

    private synchronized void letGo() {
        waitingChanged(-partsHeld);
        partsHeld = 0;
    }

    @Override
    void waitingChanged(int bytes) {
        heldByAll.addAndGet(bytes);
    }

    @Override
    synchronized boolean stop() {
        letGo();
        return super.stop();
    }

    /** How much memory this connection takes up now. */
    synchronized int held() {
        return waitingBytes() + partsHeld;
    }
}
