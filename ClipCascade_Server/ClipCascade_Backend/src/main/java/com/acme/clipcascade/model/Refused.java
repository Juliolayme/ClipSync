package com.acme.clipcascade.model;

import java.util.Map;

import org.springframework.http.HttpStatus;

/** Answered with a status and one word that an app can act on, see section 4 of docs/v1/KEYS.md and of HELD.md. */
public class Refused extends RuntimeException {

    private final HttpStatus status;
    private final String reason;
    private final Map<String, Object> details; // Beside the reason.
    private final int retryAfterSeconds; // 0 unless there is something to wait for.

    private Refused(HttpStatus status, String reason, Map<String, Object> details, int retryAfterSeconds) {
        super(reason, null, false, false);
        this.status = status;
        this.reason = reason;
        this.details = details;
        this.retryAfterSeconds = retryAfterSeconds;
    }

    private Refused(HttpStatus status, String reason) {
        this(status, reason, Map.of(), 0);
    }

    /** A field is missing or malformed, or its value is not accepted. */
    public static Refused badSettings() {
        return new Refused(HttpStatus.BAD_REQUEST, "badSettings");
    }

    public static Refused defaultPassword() {
        return new Refused(HttpStatus.BAD_REQUEST, "defaultPassword");
    }

    /** A page that was opened before the account or the server changed. */
    public static Refused reloadPage() {
        return new Refused(HttpStatus.BAD_REQUEST, "reloadPage");
    }

    public static Refused wrongPassword() {
        return new Refused(HttpStatus.FORBIDDEN, "wrongPassword");
    }

    public static Refused notMoved() {
        return new Refused(HttpStatus.CONFLICT, "notMoved");
    }

    public static Refused moved() {
        return new Refused(HttpStatus.CONFLICT, "moved");
    }

    /** Another device was first. */
    public static Refused replaced() {
        return new Refused(HttpStatus.CONFLICT, "replaced");
    }

    public static Refused waitFor(int minutes) {
        int least = Math.max(1, minutes);
        return new Refused(HttpStatus.TOO_MANY_REQUESTS, "wait", Map.of("minutes", least), 60 * least);
    }

    /* ---- For files that the server keeps ---- */

    public static Refused off() {
        return new Refused(HttpStatus.FORBIDDEN, "off");
    }

    /** What was sent does not look as it has to. */
    public static Refused form() {
        return new Refused(HttpStatus.BAD_REQUEST, "form");
    }

    /** Not there, not any more, or not for the one who asks. */
    public static Refused gone() {
        return new Refused(HttpStatus.NOT_FOUND, "gone");
    }

    public static Refused noDevice() {
        return new Refused(HttpStatus.NOT_FOUND, "noDevice");
    }

    public static Refused cannotTake() {
        return new Refused(HttpStatus.CONFLICT, "cannotTake");
    }

    public static Refused exists() {
        return new Refused(HttpStatus.CONFLICT, "exists");
    }

    /** The server has another number of records than the one who asks believes. */
    public static Refused other(int received) {
        return new Refused(HttpStatus.CONFLICT, "other", Map.of("received", received), 0);
    }

    public static Refused tooLarge() {
        return new Refused(HttpStatus.PAYLOAD_TOO_LARGE, "tooLarge");
    }

    public static Refused full(long usedBytes) {
        return new Refused(HttpStatus.TOO_MANY_REQUESTS, "full", Map.of("usedBytes", usedBytes), 0);
    }

    /** The same for somebody without an account, whom it does not concern how much there is. */
    public static Refused full() {
        return new Refused(HttpStatus.TOO_MANY_REQUESTS, "full");
    }

    public static Refused tooMany() {
        return new Refused(HttpStatus.TOO_MANY_REQUESTS, "tooMany");
    }

    public static Refused serverFull() {
        return new Refused(HttpStatus.INSUFFICIENT_STORAGE, "serverFull");
    }

    /** until: when there is traffic again, "day" or "month". */
    public static Refused usedUp(String until) {
        return new Refused(HttpStatus.TOO_MANY_REQUESTS, "usedUp", Map.of("until", until), 0);
    }

    public static Refused busy() {
        return new Refused(HttpStatus.TOO_MANY_REQUESTS, "busy", Map.of(), 2);
    }

    /* ---- */

    public HttpStatus status() {
        return status;
    }

    public String reason() {
        return reason;
    }

    public Map<String, Object> details() {
        return details;
    }

    public int retryAfterSeconds() {
        return retryAfterSeconds;
    }
}
