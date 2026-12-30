package com.acme.clipcascade.service;

import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Duration;
import java.util.Base64;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.function.LongSupplier;
import java.util.function.Supplier;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

/**
 * The open codes with which a signed-in computer lets a phone in, see docs/v1/LINK.md. They live in
 * memory only. One lock guards them all: every step is short, and of two phones only one may win.
 */
@Service
public class DeviceLinkService {

    public static final int VERSION = 1;
    public static final int CLAIM_SECONDS = 120;
    public static final int APPROVE_SECONDS = 60;
    public static final int FINISH_SECONDS = 60;
    public static final int DONE_SECONDS = 30;
    public static final int LEFT_SECONDS = 30;
    public static final int MAX_LINKS_PER_USER = 10;
    public static final int MAX_LINKS = 1_000;
    public static final int MAX_WRONG_KEYS = 5;

    /** SIGNING_IN is the short time in which the phone's session is made. LEFT: the phone cancelled. */
    public enum State {
        WAITING, CLAIMED, APPROVED, SIGNING_IN, DONE, LEFT, GONE
    }

    /** What the computer may know. The last three are null until a phone has claimed the link. */
    public record Status(State state, String name, String kind, String number) {
        private static final Status GONE = new Status(State.GONE, null, null, null);
        private static final Status LEFT = new Status(State.LEFT, null, null, null);
    }

    public enum ClaimResult {
        CLAIMED, TAKEN, WRONG_KEY, GONE
    }

    /** The number is null unless the phone has the link now. */
    public record Claim(ClaimResult result, String number) {
    }

    /** What the phone is let in with, the login it depends on, and what the phone calls itself. */
    public record SignIn(String username, String loginId, String box, String name, String kind) {
        @Override
        public String toString() {
            return "SignIn[REDACTED]";
        }
    }

    /** CLAIMED: ask again. SIGNING_IN: sign this phone in now. GONE: never. */
    public record Finish(State state, SignIn signIn) {
        private static final Finish GONE = new Finish(State.GONE, null);
    }

    private static final class Link {
        private final String username;
        private final String loginId;
        private final byte[] verifier;
        private String box;
        private State state;
        private long deadline;
        private int wrongKeys;
        private byte[] ticket;
        private String name;
        private String kind;
        private String number;

        private Link(String username, String loginId, byte[] verifier, String box) {
            this.username = username;
            this.loginId = loginId;
            this.verifier = verifier;
            this.box = box;
        }
    }

    private final Map<String, Link> links = new HashMap<>();
    private final SecureRandom random = new SecureRandom();
    private final LongSupplier nanoTime;

    @Autowired
    public DeviceLinkService() {
        this(System::nanoTime);
    }

    public DeviceLinkService(LongSupplier nanoTime) {
        this.nanoTime = nanoTime;
    }

    /** Returns the id of the new link, or null when there are too many already. */
    public synchronized String create(String username, String loginId, byte[] verifier, String box) {
        removeExpired();
        links.values().removeIf(link -> link.loginId.equals(loginId));
        if (links.size() >= MAX_LINKS
                || links.values().stream().filter(link -> link.username.equals(username)).count() >= MAX_LINKS_PER_USER) {
            return null;
        }
        byte[] bytes = new byte[16];
        random.nextBytes(bytes);
        String id = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
        Link link = new Link(username, loginId, verifier, box);
        move(link, State.WAITING, CLAIM_SECONDS);
        links.put(id, link);
        return id;
    }

    public synchronized Status status(String id, String loginId) {
        Link link = own(id, loginId);
        return link == null ? Status.GONE
                : link.state == State.LEFT ? Status.LEFT
                : new Status(link.state, link.name, link.kind, link.number);
    }

    /** False when this number is not the one of the phone that is waiting. Saying yes twice changes nothing. */
    public synchronized boolean approve(String id, String loginId, String number) {
        Link link = own(id, loginId);
        if (link == null || link.state == State.LEFT || link.number == null || !link.number.equals(number)) {
            return false;
        }
        if (link.state == State.CLAIMED) {
            move(link, State.APPROVED, FINISH_SECONDS);
        }
        return true;
    }

    public synchronized void end(String id, String loginId) {
        if (own(id, loginId) != null) {
            links.remove(id);
        }
    }

    public Claim claim(String id, byte[] claimKey, byte[] ticket, String name, String kind) {
        return claimWith(id, sha256(claimKey), ticket, name, kind);
    }

    private synchronized Claim claimWith(String id, byte[] verifier, byte[] ticket, String name, String kind) {
        Link link = open(id);
        if (link == null) {
            return new Claim(ClaimResult.GONE, null);
        }
        // Before everything else, so that only someone who saw the code learns more.
        if (!MessageDigest.isEqual(link.verifier, verifier)) {
            if (++link.wrongKeys >= MAX_WRONG_KEYS) {
                links.remove(id);
            }
            return new Claim(ClaimResult.WRONG_KEY, null);
        }
        if (link.state == State.LEFT) {
            return new Claim(ClaimResult.GONE, null);
        }
        if (link.state == State.WAITING) {
            link.ticket = ticket.clone();
            link.name = name;
            link.kind = kind;
            link.number = String.format(Locale.ROOT, "%04d", random.nextInt(10_000));
            move(link, State.CLAIMED, APPROVE_SECONDS);
        } else if (!MessageDigest.isEqual(link.ticket, ticket)) {
            return new Claim(ClaimResult.TAKEN, null);
        }
        return new Claim(ClaimResult.CLAIMED, link.number);
    }

    /** Hands out the sign-in once. The caller then makes the session and calls {@link #done} or {@link #failed}. */
    public synchronized Finish finish(String id, byte[] ticket) {
        Link link = open(id);
        if (link == null || link.ticket == null || !MessageDigest.isEqual(link.ticket, ticket)) {
            return Finish.GONE;
        }
        if (link.state == State.CLAIMED) {
            return new Finish(State.CLAIMED, null);
        }
        if (link.state != State.APPROVED) {
            return Finish.GONE;
        }
        SignIn signIn = new SignIn(link.username, link.loginId, link.box, link.name, link.kind);
        link.box = null;
        move(link, State.SIGNING_IN, FINISH_SECONDS);
        return new Finish(State.SIGNING_IN, signIn);
    }

    /**
     * The phone does not want to be let in any more. Ends also a sign-in that is just being made. False
     * when it is not this phone's link, or no longer. Saying it twice changes nothing.
     */
    public synchronized boolean leave(String id, byte[] ticket) {
        Link link = open(id);
        if (link == null || link.ticket == null || link.state == State.DONE || !MessageDigest.isEqual(link.ticket, ticket)) {
            return false;
        }
        if (link.state != State.LEFT) {
            link.box = null;
            move(link, State.LEFT, LEFT_SECONDS);
        }
        return true;
    }

    /** False when the link ended while the session was being made. That session must then end too. */
    public synchronized boolean done(String id) {
        Link link = open(id);
        if (link == null || link.state != State.SIGNING_IN) {
            return false;
        }
        move(link, State.DONE, DONE_SECONDS);
        return true;
    }

    public synchronized void failed(String id) {
        Link link = links.get(id);
        if (link != null && link.state != State.LEFT) { // The computer still has to learn that the phone left.
            links.remove(id);
        }
    }

    public synchronized void endLogin(String loginId) {
        links.values().removeIf(link -> link.loginId.equals(loginId));
    }

    /** As {@link #endUser}, for some logins only. */
    public synchronized void endLogins(Set<String> loginIds, Runnable endLogins) {
        links.values().removeIf(link -> loginIds.contains(link.loginId));
        endLogins.run();
    }

    /**
     * Ends the links of a user together with their logins. Nothing can happen to a link in between:
     * a phone that is just being let in finds its link gone afterwards, whichever came first.
     */
    public synchronized <T> T endUser(String username, Supplier<T> endLogins) {
        links.values().removeIf(link -> link.username.equals(username));
        return endLogins.get();
    }

    /** As {@link #endUser}, for everybody. */
    public synchronized void endAll(Runnable endLogins) {
        links.clear();
        endLogins.run();
    }

    @Scheduled(fixedDelay = 30_000, initialDelay = 30_000)
    public synchronized void removeExpired() {
        links.values().removeIf(this::isExpired);
    }

    private void move(Link link, State state, int seconds) {
        link.state = state;
        link.deadline = nanoTime.getAsLong() + Duration.ofSeconds(seconds).toNanos();
    }

    private boolean isExpired(Link link) {
        return nanoTime.getAsLong() - link.deadline >= 0;
    }

    private Link open(String id) {
        Link link = links.get(id);
        return link == null || isExpired(link) ? null : link;
    }

    private Link own(String id, String loginId) {
        Link link = open(id);
        return link == null || !link.loginId.equals(loginId) ? null : link;
    }

    private static byte[] sha256(byte[] value) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(value);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }
}
