package com.acme.clipcascade.service;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.Locale;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

/**
 * Independent sliding-window rate limiter for self-service password changes (/update-password).
 * Intentionally separated from BruteForceProtectionService so failed password-change attempts
 * cannot lock out login authentication, and login failures do not interfere here.
 */
@Service
public class PasswordChangeRateLimiter {

    public static final int MAX_FAILED_ATTEMPTS = 5;
    public static final Duration WINDOW = Duration.ofMinutes(15);

    private volatile Clock clock;
    private final ConcurrentHashMap<String, Deque<Instant>> failuresByUser = new ConcurrentHashMap<>();

    @Autowired
    public PasswordChangeRateLimiter() {
        this(Clock.systemUTC());
    }

    public PasswordChangeRateLimiter(Clock clock) {
        this.clock = clock;
    }

    public void setClock(Clock clock) {
        this.clock = (clock != null) ? clock : Clock.systemUTC();
    }

    public void clear() {
        failuresByUser.clear();
    }

    private static String normalize(String username) {
        return (username == null) ? "" : username.trim().toLowerCase(Locale.ROOT);
    }

    private void prune(Deque<Instant> timestamps, Instant cutoff) {
        while (!timestamps.isEmpty() && !timestamps.peekFirst().isAfter(cutoff)) {
            timestamps.pollFirst();
        }
    }

    public boolean isRateLimited(String username) {
        String key = normalize(username);
        Deque<Instant> timestamps = failuresByUser.get(key);
        if (timestamps == null) {
            return false;
        }
        Instant cutoff = clock.instant().minus(WINDOW);
        synchronized (timestamps) {
            prune(timestamps, cutoff);
            return timestamps.size() >= MAX_FAILED_ATTEMPTS;
        }
    }

    /**
     * Records a failed current-password verification and returns true if the user
     * has reached or exceeded MAX_FAILED_ATTEMPTS within WINDOW.
     */
    public boolean recordFailureAndCheckLimited(String username) {
        String key = normalize(username);
        Deque<Instant> timestamps = failuresByUser.computeIfAbsent(key, k -> new ArrayDeque<>());
        Instant now = clock.instant();
        Instant cutoff = now.minus(WINDOW);
        synchronized (timestamps) {
            prune(timestamps, cutoff);
            timestamps.addLast(now);
            return timestamps.size() >= MAX_FAILED_ATTEMPTS;
        }
    }

    public void reset(String username) {
        failuresByUser.remove(normalize(username));
    }
}
