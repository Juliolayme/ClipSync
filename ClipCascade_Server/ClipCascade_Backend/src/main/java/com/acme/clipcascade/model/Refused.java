package com.acme.clipcascade.model;

import org.springframework.http.HttpStatus;

/** Answered with a status and one word that an app can act on, see docs/v1/KEYS.md, section 4. */
public class Refused extends RuntimeException {

    private final HttpStatus status;
    private final String reason;
    private final int minutes; // 0 unless there is something to wait for.

    private Refused(HttpStatus status, String reason, int minutes) {
        super(reason, null, false, false);
        this.status = status;
        this.reason = reason;
        this.minutes = minutes;
    }

    /** A field is missing or malformed, or its value is not accepted. */
    public static Refused badSettings() {
        return new Refused(HttpStatus.BAD_REQUEST, "badSettings", 0);
    }

    public static Refused defaultPassword() {
        return new Refused(HttpStatus.BAD_REQUEST, "defaultPassword", 0);
    }

    /** A page that was opened before the account or the server changed. */
    public static Refused reloadPage() {
        return new Refused(HttpStatus.BAD_REQUEST, "reloadPage", 0);
    }

    public static Refused wrongPassword() {
        return new Refused(HttpStatus.FORBIDDEN, "wrongPassword", 0);
    }

    public static Refused notMoved() {
        return new Refused(HttpStatus.CONFLICT, "notMoved", 0);
    }

    public static Refused moved() {
        return new Refused(HttpStatus.CONFLICT, "moved", 0);
    }

    /** Another device was first. */
    public static Refused replaced() {
        return new Refused(HttpStatus.CONFLICT, "replaced", 0);
    }

    public static Refused waitFor(int minutes) {
        return new Refused(HttpStatus.TOO_MANY_REQUESTS, "wait", Math.max(1, minutes));
    }

    public HttpStatus status() {
        return status;
    }

    public String reason() {
        return reason;
    }

    public int minutes() {
        return minutes;
    }
}
