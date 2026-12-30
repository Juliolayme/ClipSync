package com.acme.clipcascade.config;

import java.security.SecureRandom;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.function.LongSupplier;

/**
 * Who waits with which code on the Share page, and who is paired with whom. In memory only.
 * Whoever uses it makes sure that only one thread does at a time.
 */
class ShareRooms<M> {

    static final int MAX_ROOMS = 2_000;
    static final int EXPIRES_SECONDS = 600;
    // Several times what two devices need to find each other. Without it, strangers could send anything this way.
    static final int MAX_SIGNAL_BYTES = 128 << 10;
    // As much again for two that stay together, because each new way between them takes about 15 KiB of it.
    private static final double SIGNALS_AGAIN_NANOS = Duration.ofMinutes(5).toNanos();
    // How long the place of someone whose line has broken is kept.
    static final Duration HOLD = Duration.ofSeconds(60);
    static final Duration HOLD_LONGER = Duration.ofSeconds(120);
    // Rooms whose host is away cost no socket, so they need a limit of their own.
    static final int MAX_AWAY_PER_ADDRESS = 40;

    /**
     * The guest is null until someone has joined. Either one is null while its line is broken, for example
     * because the person is just passing the link on, or comparing the number, in another app.
     */
    static final class Room<M> {
        private M host;
        private M guest;
        private long guestSince;
        private long guestLeftAt;
        private long hostLeftAt;
        private boolean hostSpoke;
        private boolean holds;
        private boolean stays;
        private boolean isIntroduced;
        private boolean hasRelayed;
        private String awayFrom;
        private String guestAwayFrom;
        private String hostLogin; // of the one who is away, null for a guest of the server
        private String guestLogin;
        private String code;
        private String id;
        private String resume;
        private String guestResume; // null without a guest who can come back
        private long deadline;
        private ShareLimits.Relay relay = ShareLimits.Relay.NONE;
        private long relayedBytes;
        private double signalsLeft = MAX_SIGNAL_BYTES;
        private long signalsSince;

        private Room(M host, long now) {
            this.host = host;
            this.signalsSince = now;
        }

        String code() {
            return code;
        }

        String id() {
            return id;
        }

        /** Only the host gets it. Whoever shows it later is the host. */
        String resume() {
            return resume;
        }

        /** The same for the guest. Null when it cannot come back. */
        String guestResume() {
            return guestResume;
        }

        M host() {
            return host;
        }

        M guest() {
            return guest;
        }

        boolean isPaired() {
            return host != null && guest != null;
        }

        /**
         * Whether the two are kept together while one of them has no line. Both apps have to know how to go
         * on after that. With an app that cannot do so once files go through here, the other one is told at once.
         */
        boolean holds() {
            return holds && isIntroduced && (stays || !hasRelayed);
        }

        /** Whether both apps can also go on in the middle of a file. Then they get more time. */
        boolean stays() {
            return stays;
        }

        Duration holdTime() {
            return stays ? HOLD_LONGER : HOLD;
        }

        boolean isIntroduced() {
            return isIntroduced;
        }

        /** Holds the place of a guest whose line is broken. */
        boolean waitsForGuest() {
            return guest == null && guestResume != null;
        }

        /** Whether the host has answered this guest. From then on a host that knows nothing of it cannot go on. */
        boolean hostSpoke() {
            return hostSpoke;
        }

        /** The one on the other side, null when nobody is there. */
        M other(M member) {
            return member == host ? guest : host;
        }

        /** Says whose place is kept, so that it does not outlive that login. */
        void isKeptFor(boolean isHost, String loginId) {
            if (isHost) {
                hostLogin = loginId;
            } else {
                guestLogin = loginId;
            }
        }

        ShareLimits.Relay relay() {
            return relay;
        }

        void allow(ShareLimits.Relay allowed) {
            relay = allowed;
        }

        /** How much this pair has passed on, also over the lines they had before. */
        long relayedBytes() {
            return relayedBytes;
        }

        /** Whether what one of them says goes nowhere for a while, although files were just going through. */
        boolean isInterrupted() {
            return !isPaired() && hasRelayed && holds();
        }

        /**
         * Counts a message for the other side, with what came in and what goes out. False when the two have
         * used up what they get. It goes on counting for the next guest, or a host could go on without end.
         * mayGetMore: whether the address of the sender has something left, or nothing is added.
         */
        boolean signal(M sender, int traffic, long now, boolean mayGetMore) {
            hostSpoke |= sender == host;
            if (stays && mayGetMore) {
                signalsLeft = Math.min(MAX_SIGNAL_BYTES, signalsLeft + (now - signalsSince) / SIGNALS_AGAIN_NANOS * MAX_SIGNAL_BYTES);
            }
            signalsSince = now;
            signalsLeft -= traffic;
            return signalsLeft >= 0;
        }

        /** How much the two may say right now before they have to wait. */
        int signalsLeft() {
            return (int) Math.max(0, signalsLeft);
        }

        /** Counts what is about to be passed on. False when that would be more than allowed. */
        boolean relay(int bytes) {
            // Room for the frames around the files, so that files of exactly the limit still pass.
            if (relay.bytes() >= 0 && relayedBytes + bytes > ShareLimits.withFrames(relay.bytes())) {
                return false;
            }
            relayedBytes += bytes;
            hasRelayed = true;
            return true;
        }
    }

    // The oldest first. Each one keeps its code until it ends, so that no other gets the same.
    private final Set<Room<M>> rooms = new LinkedHashSet<>();
    private final Map<String, Room<M>> byCode = new HashMap<>();
    private final Map<String, Room<M>> byId = new HashMap<>();
    private final Map<String, Room<M>> byResume = new HashMap<>();
    private final Map<String, Room<M>> byGuestResume = new HashMap<>();

    private final SecureRandom random = new SecureRandom();
    private final LongSupplier nanoTime;

    ShareRooms(LongSupplier nanoTime) {
        this.nanoTime = nanoTime;
    }

    /** Null when the server is full. Whoever is here comes before those who are away. */
    Room<M> open(M host) {
        if (rooms.size() >= MAX_ROOMS) {
            rooms.stream().filter(room -> room.host == null && room.guest == null).findFirst().ifPresent(this::close);
        }
        if (rooms.size() >= MAX_ROOMS) {
            return null;
        }
        Room<M> room = new Room<>(host, nanoTime.getAsLong());
        rooms.add(room);
        giveCode(room);
        return room;
    }

    /** Takes the guest out again. The code they used stays used up. */
    void removeGuest(Room<M> room) {
        forget(room);
        room.guest = null;
        room.hostSpoke = room.holds = room.stays = room.isIntroduced = room.hasRelayed = false;
        room.relayedBytes = 0;
        giveCode(room);
    }

    private void giveCode(Room<M> room) {
        do {
            room.code = String.format(Locale.ROOT, "%06d", random.nextInt(1_000_000));
        } while (byCode.containsKey(room.code));
        room.id = secret();
        room.resume = secret();
        room.deadline = nanoTime.getAsLong() + Duration.ofSeconds(EXPIRES_SECONDS).toNanos();
        byCode.put(room.code, room);
        byId.put(room.id, room);
        byResume.put(room.resume, room);
    }

    private String secret() {
        byte[] bytes = new byte[16];
        random.nextBytes(bytes);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    Room<M> findByCode(String code) {
        return joinable(byCode.get(code));
    }

    Room<M> findById(String id) {
        return joinable(byId.get(id));
    }

    private Room<M> joinable(Room<M> room) {
        return room == null || room.guest != null || room.waitsForGuest() || isExpired(room) ? null : room;
    }

    /** From now on neither the code nor the id leads here. */
    void join(Room<M> room, M guest) {
        room.guest = guest;
        room.guestSince = nanoTime.getAsLong();
    }

    /** The guest did not want to wait for the host any longer. The code still works for the next try. */
    void stopWaiting(Room<M> room) {
        room.guest = null;
        room.holds = room.stays = room.isIntroduced = false;
        forgetGuest(room);
    }

    /** The two know of each other now. When both can come back, their places are kept. */
    void introduce(Room<M> room, boolean holds, boolean stays) {
        room.isIntroduced = true;
        room.holds = holds;
        room.stays = holds && stays;
        if (holds && room.guestResume == null) {
            room.guestResume = secret();
            byGuestResume.put(room.guestResume, room);
        } else if (!holds) {
            forgetGuest(room);
        }
    }

    /* ---- When the line of the host breaks ---- */

    /** The room stays for as long as its code works. */
    void hostLeaves(Room<M> room, String address) {
        room.host = null;
        room.awayFrom = address;
        room.guestSince = room.hostLeftAt = nanoTime.getAsLong();
        makeRoom(address);
    }

    void guestLeaves(Room<M> room, String address) {
        room.guest = null;
        room.guestAwayFrom = address;
        room.guestLeftAt = nanoTime.getAsLong();
        makeRoom(address);
    }

    /** Nobody is told when a room goes in which nobody is. */
    private void makeRoom(String address) {
        List<Room<M>> away = rooms.stream().filter(one -> one.host == null && address.equals(one.awayFrom)
                || one.waitsForGuest() && address.equals(one.guestAwayFrom)).toList();
        if (away.size() > MAX_AWAY_PER_ADDRESS) {
            away.stream().filter(one -> one.host == null && one.guest == null).findFirst().ifPresent(this::close);
        }
    }

    /** The room in which the host waits for somebody, or null. */
    Room<M> findByResume(String resume) {
        Room<M> room = byResume.get(resume);
        return room == null || room.hostSpoke || isExpired(room) ? null : room;
    }

    /** The room in which this one, a host or a guest, was with somebody, or null. */
    Room<M> findHeld(String resume, boolean isHost) {
        Room<M> room = (isHost ? byResume : byGuestResume).get(resume);
        return room == null || !(isHost ? room.holds() : room.guestResume != null && (room.stays || !room.hasRelayed)) ? null : room;
    }

    void hostReturns(Room<M> room, M host) {
        room.host = host;
        room.awayFrom = null;
    }

    /** The host knows nothing of the guest, who has to begin again. */
    void hostBeginsAgain(Room<M> room, M host) {
        hostReturns(room, host);
        room.isIntroduced = false;
    }

    void guestReturns(Room<M> room, M guest) {
        room.guest = guest;
        room.guestAwayFrom = null;
        room.guestSince = nanoTime.getAsLong();
    }

    /** The rooms whose guest has been away for as long as its place is kept. */
    List<Room<M>> waitedForGuest() {
        long now = nanoTime.getAsLong();
        return rooms.stream().filter(room -> room.waitsForGuest() && now - room.guestLeftAt >= room.holdTime().toNanos()).toList();
    }

    /** The same for a host that had begun with a guest. */
    List<Room<M>> waitedForHost() {
        long now = nanoTime.getAsLong();
        return rooms.stream().filter(room -> room.host == null && room.hostSpoke && now - room.hostLeftAt >= room.holdTime().toNanos()).toList();
    }

    /** The guests who have waited this long for a host that is away. */
    List<Room<M>> waitingFor(Duration time) {
        long now = nanoTime.getAsLong();
        return rooms.stream().filter(room -> room.host == null && !room.hostSpoke && room.guest != null
                && now - room.guestSince >= time.toNanos()).toList();
    }

    /** The rooms in which somebody with this login has a place but no line at the moment. */
    List<Room<M>> keptFor(String loginId) {
        return rooms.stream().filter(room -> room.host == null && loginId.equals(room.hostLogin)
                || room.waitsForGuest() && loginId.equals(room.guestLogin)).toList();
    }

    /* ---- The end ---- */

    void close(Room<M> room) {
        if (rooms.remove(room)) {
            forget(room);
        }
    }

    private void forget(Room<M> room) {
        byCode.remove(room.code, room);
        byId.remove(room.id, room);
        byResume.remove(room.resume, room);
        forgetGuest(room);
    }

    private void forgetGuest(Room<M> room) {
        byGuestResume.remove(room.guestResume, room);
        room.guestResume = null;
    }

    /** Closes the rooms in which nobody met in time, and returns them. */
    List<Room<M>> removeExpired() {
        List<Room<M>> expired = new ArrayList<>(rooms);
        // Those who are kept together have a time of their own.
        expired.removeIf(room -> room.isPaired() || room.waitsForGuest() || room.host == null && room.hostSpoke || !isExpired(room));
        expired.forEach(this::close);
        return expired;
    }

    private boolean isExpired(Room<M> room) {
        return nanoTime.getAsLong() - room.deadline >= 0;
    }

    int secondsLeft(Room<M> room) {
        return (int) Math.max(1, Duration.ofNanos(room.deadline - nanoTime.getAsLong()).toSeconds());
    }

    int size() {
        return rooms.size();
    }
}
