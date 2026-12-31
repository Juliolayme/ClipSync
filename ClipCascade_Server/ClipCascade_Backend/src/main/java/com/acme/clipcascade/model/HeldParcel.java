package com.acme.clipcascade.model;

/**
 * One upload that the server keeps, see docs/v1/HELD.md. The names of the devices are their ids in /my-devices.
 *
 * @param received how many records are there
 * @param endsAt   in milliseconds: until when it is kept, or stays in the list once it has ended
 */
public record HeldParcel(String id, String kind, String username, String sender, String receiver, String note,
        long plainBytes, int received, String state, long endsAt) {

    public static final String DEVICE = "device"; // The kind.

    public static final String COMING = "coming";
    public static final String READY = "ready";
    public static final String EXPIRED = "expired";
    public static final String SIGNED_OUT = "signedOut";

    private static final int PIECE_BYTES = 1 << 20;
    private static final int SEAL_BYTES = 28; // Nonce and tag.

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

    /** Where this record begins. Behind the last one that is the end. */
    public long offset(int record) {
        return Math.min((long) record * (PIECE_BYTES + SEAL_BYTES), heldBytes());
    }

    @Override
    public String toString() {
        return "HeldParcel[" + id + "]";
    }
}
