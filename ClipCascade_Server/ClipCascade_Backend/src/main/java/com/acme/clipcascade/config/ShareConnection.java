package com.acme.clipcascade.config;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.concurrent.Executor;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.Consumer;

import org.apache.tomcat.websocket.WsSession;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.adapter.NativeWebSocketSession;

import com.acme.clipcascade.config.ShareRooms.Room;

/**
 * One connection to /sharing. Frames arrive in small parts and are put together here, so that a
 * visitor who only waits needs no large buffer.
 */
class ShareConnection extends QueuedConnection {

    /** This much may wait here before whoever sends it is no longer read. The rest then waits on their side. */
    static final int ENOUGH_WAITING = 512 << 10;

    private final WsSession socket; // null in tests
    private final String address;
    private final String username;
    private final AtomicLong heldByAll;
    private final Consumer<ShareConnection> onClose;

    // These belong to whoever holds the lock of the handler.
    private Room<ShareConnection> room;
    private long withoutRoomSince;
    private boolean relayRefused;
    private int places = ShareGuard.FULL;

    // Only used by the thread that reads this connection.
    private ByteArrayOutputStream parts;
    private int partsLength;
    private boolean dropping;
    private long minuteStart;
    private int framesThisMinute;

    private final AtomicBoolean isPaused = new AtomicBoolean();

    // Guarded by this: the memory of the parts, and who waits until less is waiting here.
    private int partsHeld;
    private ShareConnection sender;
    private int senderGoesOnAt;

    ShareConnection(WebSocketSession session, String address, String username, long now, AtomicLong heldByAll,
            Executor workers, Consumer<ShareConnection> onClose) {
        super(session, workers);
        socket = session instanceof NativeWebSocketSession nativeSession
                && nativeSession.getNativeSession() instanceof WsSession wsSession ? wsSession : null;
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

    /** How much of its address this one takes up, see {@link ShareGuard#FULL}. */
    int places() {
        return places;
    }

    void setPlaces(int newPlaces) {
        places = newPlaces;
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
        if (sender != null && waitingBytes() <= senderGoesOnAt) {
            letSenderGoOn();
        }
    }

    @Override
    synchronized boolean stop() {
        letGo();
        letSenderGoOn();
        return super.stop();
    }

    /**
     * When this visitor reads slowly, the one who sends has to wait as well instead of filling the
     * memory of everybody. Only to be called while a frame of that sender is being handled.
     */
    synchronized void slowDown(ShareConnection from, int enough) {
        if (sender == null && !isClosed() && waitingBytes() > enough) {
            sender = from;
            senderGoesOnAt = enough / 2;
            from.pause();
        }
    }

    synchronized void letSenderGoOn() {
        if (sender != null) {
            sender.goOn();
            sender = null;
        }
    }

    /** Nothing more is read, not even answers to a ping, and soon the network lets the other side send no more. */
    private void pause() {
        if (socket != null && isPaused.compareAndSet(false, true)) {
            socket.suspend();
        }
    }

    private void goOn() {
        if (isPaused.compareAndSet(true, false)) {
            seen();
            socket.resume();
        }
    }

    boolean isPaused() {
        return isPaused.get();
    }

    /** How much memory this connection takes up now. */
    synchronized int held() {
        return waitingBytes() + partsHeld;
    }
}
