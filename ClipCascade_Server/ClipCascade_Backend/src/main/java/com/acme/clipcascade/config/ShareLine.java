package com.acme.clipcascade.config;

import java.time.Duration;
import java.util.concurrent.atomic.AtomicLong;

/**
 * The place that one connection to /sharing takes up, from before it becomes a WebSocket until Tomcat has
 * let go of it, which can be long after both sides have closed it. It also knows how much went through.
 */
class ShareLine {

    /** What comes around each frame on the way: its head, the encryption and the packet. */
    static final int FRAME_COST = 64;

    /** What a line may use for anything that is not passed on to somebody: its own frames, pings, and nonsense. */
    static final long FREE_BYTES = 64 << 10;
    private static final double FREE_AGAIN_NANOS = Duration.ofMinutes(10).toNanos();

    /** The handler of the messages, as far as a line needs it. */
    interface Owner {
        boolean beginsReading(ShareLine line);

        void endsReading(ShareLine line);

        void inAMoment(Runnable task);

        /** Can be told more than once. */
        void isGone(ShareLine line);
    }

    private final Owner owner;
    private final String address;
    private final String username;
    private final long since;
    private volatile ShareUpgradeHandler upgrade; // null before the upgrade, and in tests
    private volatile ShareConnection connection; // null until it is open

    // This belongs to whoever holds the lock of the handler.
    private int places = ShareGuard.FULL;

    // What somebody else pays for: what was passed on.
    private final AtomicLong accounted = new AtomicLong();
    private long charged;
    private double free = FREE_BYTES;
    private long freeSince;

    ShareLine(Owner owner, String address, String username, long now) {
        this.owner = owner;
        this.address = address;
        this.username = username;
        this.since = now;
        this.freeSince = now;
    }

    String address() {
        return address;
    }

    /** Null for guests. */
    String username() {
        return username;
    }

    long since() {
        return since;
    }

    void goesThrough(ShareUpgradeHandler handler) {
        upgrade = handler;
    }

    /** False when the request was refused after all. */
    boolean isUpgraded() {
        return upgrade != null;
    }

    boolean isClosed() {
        ShareUpgradeHandler now = upgrade;
        return now != null && now.isClosed();
    }

    ShareConnection connection() {
        return connection;
    }

    void isOpen(ShareConnection opened) {
        connection = opened;
    }

    /** How much of its address this one takes up, see {@link ShareGuard#FULL}. */
    int places() {
        return places;
    }

    void setPlaces(int newPlaces) {
        places = newPlaces;
    }

    /* ---- Reading ---- */

    boolean beginsReading() {
        return owner.beginsReading(this);
    }

    void endsReading() {
        owner.endsReading(this);
    }

    void inAMoment(Runnable task) {
        owner.inAMoment(task);
    }

    void isGone() {
        owner.isGone(this);
    }

    /* ---- Counting ---- */

    /** Overridden in tests. */
    long traffic() {
        ShareUpgradeHandler now = upgrade;
        return now == null ? 0 : now.traffic();
    }

    /** A message of this length was paid for elsewhere. Some browsers and apps cut long ones into many frames. */
    void isPaid(int length) {
        accounted.addAndGet(length + (long) FRAME_COST * (1 + length / (4 << 10)));
    }

    /** What nobody has paid for since the last time, except what may still be on its way to be paid. */
    synchronized long unpaid(long onItsWay) {
        long more = traffic() - accounted.get() - charged - onItsWay;
        if (more <= 0) {
            return 0;
        }
        charged += more;
        return more;
    }

    /** False when that is more than a visitor who keeps to the rules could need. */
    synchronized boolean uses(long bytes, long now) {
        free = Math.min(FREE_BYTES, free + (now - freeSince) / FREE_AGAIN_NANOS * FREE_BYTES) - bytes;
        freeSince = now;
        return free >= 0;
    }
}
