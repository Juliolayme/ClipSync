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
    // Rooms whose host is away cost no socket, so they need a limit of their own.
    static final int MAX_AWAY_PER_ADDRESS = 40;

    /**
     * The guest is null until someone has joined. The host is null while its line is broken, for
     * example because the person is just passing the link on in another app.
     */
    static final class Room<M> {
        private M host;
        private M guest;
        private long guestSince;
        private boolean hostSpoke;
        private String awayFrom;
        private String code;
        private String id;
        private String resume;
        private long deadline;
        private ShareLimits.Relay relay = ShareLimits.Relay.NONE;
        private long relayedBytes;
        private int signalBytes;

        private Room(M host) {
            this.host = host;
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

        M host() {
            return host;
        }

        M guest() {
            return guest;
        }

        boolean isPaired() {
            return host != null && guest != null;
        }

        /** Whether the host has answered this guest. From then on another line of the host cannot go on with it. */
        boolean hostSpoke() {
            return hostSpoke;
        }

        /** The one on the other side, null when nobody is there. */
        M other(M member) {
            return member == host ? guest : host;
        }

        ShareLimits.Relay relay() {
            return relay;
        }

        void allow(ShareLimits.Relay allowed) {
            relay = allowed;
        }

        /**
         * Counts a message for the other side, as received and as sent. False when the two have used up
         * what they get. It goes on counting for the next guest, or a host could go on without end.
         */
        boolean signal(M sender, int bytes) {
            hostSpoke |= sender == host;
            signalBytes += 2 * bytes;
            return signalBytes <= MAX_SIGNAL_BYTES;
        }

        /** Counts what is about to be passed on. False when that would be more than allowed. */
        boolean relay(int bytes) {
            // Room for the frames around the files, so that files of exactly the limit still pass.
            if (relay.bytes() >= 0 && relayedBytes + bytes > ShareLimits.withFrames(relay.bytes())) {
                return false;
            }
            relayedBytes += bytes;
            return true;
        }
    }

    // The oldest first. Each one keeps its code until it ends, so that no other gets the same.
    private final Set<Room<M>> rooms = new LinkedHashSet<>();
    private final Map<String, Room<M>> byCode = new HashMap<>();
    private final Map<String, Room<M>> byId = new HashMap<>();
    private final Map<String, Room<M>> byResume = new HashMap<>();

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
        Room<M> room = new Room<>(host);
        rooms.add(room);
        giveCode(room);
        return room;
    }

    /** Takes the guest out again. The code they used stays used up. */
    void removeGuest(Room<M> room) {
        forget(room);
        room.guest = null;
        room.hostSpoke = false;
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
        return room == null || room.guest != null || isExpired(room) ? null : room;
    }

    /** From now on neither the code nor the id leads here. */
    void join(Room<M> room, M guest) {
        room.guest = guest;
        room.guestSince = nanoTime.getAsLong();
    }

    /** The guest did not want to wait for the host any longer. The code still works for the next try. */
    void stopWaiting(Room<M> room) {
        room.guest = null;
    }

    /* ---- When the line of the host breaks ---- */

    /** The room stays for as long as its code works. */
    void hostLeaves(Room<M> room, String address) {
        room.host = null;
        room.awayFrom = address;
        room.guestSince = nanoTime.getAsLong();
        List<Room<M>> away = rooms.stream().filter(one -> one.host == null && address.equals(one.awayFrom)).toList();
        if (away.size() > MAX_AWAY_PER_ADDRESS) {
            away.stream().filter(one -> one.guest == null).findFirst().ifPresent(this::close);
        }
    }

    /** The room the host can go on with, or null. */
    Room<M> findByResume(String resume) {
        Room<M> room = byResume.get(resume);
        return room == null || room.hostSpoke || isExpired(room) ? null : room;
    }

    void hostReturns(Room<M> room, M host) {
        room.host = host;
        room.awayFrom = null;
    }

    /** The guests who have waited this long for a host that is away. */
    List<Room<M>> waitingFor(Duration time) {
        long now = nanoTime.getAsLong();
        return rooms.stream().filter(room -> room.host == null && room.guest != null
                && now - room.guestSince >= time.toNanos()).toList();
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
    }

    /** Closes the rooms in which nobody met in time, and returns them. */
    List<Room<M>> removeExpired() {
        List<Room<M>> expired = new ArrayList<>(rooms);
        expired.removeIf(room -> room.isPaired() || !isExpired(room));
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
