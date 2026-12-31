package com.acme.clipcascade.model;

import java.util.Objects;

/**
 * One upload that the server keeps, see docs/v1/HELD.md. The names of the devices are their ids in /my-devices.
 *
 * @param username  whose room and traffic it takes
 * @param sender    a device, or the inbox that a visitor uses
 * @param receiver  a device, or null for a link
 * @param received  how many records are there
 * @param endsAt    in milliseconds: until when it is kept, or stays in the list once it has ended
 * @param seconds   how long a link works, 0 for the other kinds
 * @param downloads how often a link works, 0 when nobody counts
 * @param taken     how many of these downloads are gone
 */
public record HeldParcel(String id, String kind, String username, String sender, String receiver, String note,
        long plainBytes, int received, String state, long endsAt, int seconds, int downloads, int taken) {

    public static final String DEVICE = "device"; // The kinds.
    public static final String LINK = "link";
    public static final String INBOX = "inbox";

    public static final String COMING = "coming";
    public static final String READY = "ready";
    public static final String EXPIRED = "expired";
    public static final String SIGNED_OUT = "signedOut";
    public static final String USED_UP = "usedUp";

    private static final int PIECE_BYTES = 1 << 20;
    private static final int SEAL_BYTES = 28; // Nonce and tag.
    public static final int RECORD_BYTES = PIECE_BYTES + SEAL_BYTES; // All but the last one.

    /** One of which nothing has come yet. */
    public static HeldParcel announced(String id, String kind, String username, String sender, String receiver, String note,
            long plainBytes, int seconds, int downloads, long endsAt) {
        return new HeldParcel(id, kind, username, sender, receiver, note, plainBytes, 0, COMING, endsAt, seconds, downloads, 0);
    }

    /** Whether the same was announced before, by the same sender. */
    public boolean isRepeatedBy(HeldParcel again) {
        return kind.equals(again.kind) && username.equals(again.username) && sender.equals(again.sender)
                && Objects.equals(receiver, again.receiver) && note.equals(again.note) && plainBytes == again.plainBytes
                && seconds == again.seconds && downloads == again.downloads;
    }

    public boolean isLink() {
        return kind.equals(LINK);
    }

    /** Whether it comes from somebody without an account. */
    public boolean isFromVisitor() {
        return kind.equals(INBOX);
    }

    public boolean hasDownloadsLeft() {
        return downloads == 0 || taken < downloads;
    }

    /** Whether it has content and takes up room. */
    public boolean isKept() {
        return state.equals(COMING) || state.equals(READY);
    }

    public int records() {
        return (int) ((plainBytes + PIECE_BYTES - 1) / PIECE_BYTES);
    }

    public long heldBytes() {
        return plainBytes + (long) SEAL_BYTES * records();
    }

    /** What has not come yet. */
    public long bytesToCome() {
        return heldBytes() - offset(received);
    }

    /** Where this record begins. Behind the last one that is the end. */
    public long offset(int record) {
        return Math.min((long) record * RECORD_BYTES, heldBytes());
    }

    @Override
    public String toString() {
        return "HeldParcel[" + id + "]";
    }
}
