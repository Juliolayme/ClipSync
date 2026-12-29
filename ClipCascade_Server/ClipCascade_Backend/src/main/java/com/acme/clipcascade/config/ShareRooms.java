package com.acme.clipcascade.config;

import java.security.SecureRandom;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.LongSupplier;

/**
 * Who waits with which code on the Share page, and who is paired with whom. In memory only.
 * Whoever uses it makes sure that only one thread does at a time.
 */
class ShareRooms<M> {

    static final int MAX_ROOMS = 2_000;
    static final int EXPIRES_SECONDS = 600;
    // Many times what two devices need to find each other. Without it, strangers could send anything this way.
    static final int MAX_SIGNAL_BYTES = 1 << 20;

    /** The guest is null until someone has joined. */
    static final class Room<M> {
        private final M host;
        private M guest;
        private String code;
        private String id;
        private long deadline;
        private long relayLimitBytes;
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

        M host() {
            return host;
        }

        M guest() {
            return guest;
        }

        /** The one on the other side, null when nobody is there yet. */
        M other(M member) {
            return member == host ? guest : host;
        }

        long relayLimitBytes() {
            return relayLimitBytes;
        }

        /** Counts a message for the other side. False when the two have used up what they get. */
        boolean signal(int bytes) {
            signalBytes += bytes;
            return signalBytes <= MAX_SIGNAL_BYTES;
        }

        /** Counts what is about to be passed on. False when that would be more than allowed. */
        boolean relay(int bytes) {
            if (relayLimitBytes < 0) {
                return true;
            }
            // Room for the frames around the files, so that files of exactly the limit still pass.
            long allowed = relayLimitBytes == 0 ? 0 : relayLimitBytes + relayLimitBytes / 1_000 + (64 << 10);
            if (relayedBytes + bytes > allowed) {
                return false;
            }
            relayedBytes += bytes;
            return true;
        }
    }

    // Only the rooms that someone can still join.
    private final Map<String, Room<M>> byCode = new HashMap<>();
    private final Map<String, Room<M>> byId = new HashMap<>();
    private int paired;

    private final SecureRandom random = new SecureRandom();
    private final LongSupplier nanoTime;

    ShareRooms(LongSupplier nanoTime) {
        this.nanoTime = nanoTime;
    }

    /** Null when the server is full. */
    Room<M> open(M host) {
        if (size() >= MAX_ROOMS) {
            return null;
        }
        Room<M> room = new Room<>(host);
        giveCode(room);
        return room;
    }

    /** Takes the guest out again. The code they used stays used up. */
    void removeGuest(Room<M> room) {
        close(room);
        room.guest = null;
        room.relayedBytes = 0;
        room.signalBytes = 0;
        giveCode(room);
    }

    private void giveCode(Room<M> room) {
        do {
            room.code = String.format(Locale.ROOT, "%06d", random.nextInt(1_000_000));
        } while (byCode.containsKey(room.code));
        byte[] bytes = new byte[16];
        random.nextBytes(bytes);
        room.id = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
        room.deadline = nanoTime.getAsLong() + Duration.ofSeconds(EXPIRES_SECONDS).toNanos();
        byCode.put(room.code, room);
        byId.put(room.id, room);
    }

    Room<M> findByCode(String code) {
        return joinable(byCode.get(code));
    }

    Room<M> findById(String id) {
        return joinable(byId.get(id));
    }

    private Room<M> joinable(Room<M> room) {
        return room == null || isExpired(room) ? null : room;
    }

    /** From now on neither the code nor the id leads here. */
    void join(Room<M> room, M guest, long relayLimitBytes) {
        forget(room);
        room.guest = guest;
        room.relayLimitBytes = relayLimitBytes;
        paired++;
    }

    void close(Room<M> room) {
        if (room.guest == null) {
            forget(room);
        } else {
            paired--;
        }
    }

    private void forget(Room<M> room) {
        byCode.remove(room.code, room);
        byId.remove(room.id, room);
    }

    /** Closes the rooms nobody came to in time, and returns them. */
    List<Room<M>> removeExpired() {
        List<Room<M>> expired = new ArrayList<>(byId.values());
        expired.removeIf(room -> !isExpired(room));
        expired.forEach(this::forget);
        return expired;
    }

    private boolean isExpired(Room<M> room) {
        return nanoTime.getAsLong() - room.deadline >= 0;
    }

    int size() {
        return byId.size() + paired;
    }
}
