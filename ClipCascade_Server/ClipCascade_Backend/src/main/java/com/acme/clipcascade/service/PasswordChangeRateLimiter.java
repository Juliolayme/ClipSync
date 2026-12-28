package com.acme.clipcascade.service;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.Locale;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

/**
 * Independent sliding-window rate limiter for self-service password changes (/update-password).
 * Intentionally separated from BruteForceProtectionService so failed password-change attempts
 * cannot lock out login authentication, and login failures do not interfere here.
 *
 * Uses per-key atomic ConcurrentHashMap.compute() for tryAcquire(), isRateLimited(), and reset()
 * so concurrent requests cannot race past MAX_FAILED_ATTEMPTS and reset() never swaps Deque instances.
 */
@Service
public class PasswordChangeRateLimiter {

    public static final int MAX_FAILED_ATTEMPTS = 5;
    public static final Duration WINDOW = Duration.ofMinutes(15);

    private volatile Clock clock;
    private final ConcurrentHashMap<String, Deque<Instant>> attemptsByUser = new ConcurrentHashMap<>();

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
        attemptsByUser.clear();
    }

    private static String normalize(String username) {
        return (username == null) ? "" : username.trim().toLowerCase(Locale.ROOT);
    }

    private static void prune(Deque<Instant> timestamps, Instant cutoff) {
        while (!timestamps.isEmpty() && !timestamps.peekFirst().isAfter(cutoff)) {
            timestamps.pollFirst();
        }
    }

    /**
     * Atomically prunes expired entries, rejects if MAX_FAILED_ATTEMPTS is already reached,
     * and otherwise records this attempt BEFORE password verification (BCrypt) executes.
     *
     * @return true if the attempt slot was acquired; false if rate-limited (caller must return 429).
     */
    public boolean tryAcquire(String username) {
        String key = normalize(username);
        Instant now = clock.instant();
        Instant cutoff = now.minus(WINDOW);
        AtomicBoolean acquired = new AtomicBoolean(false);

        attemptsByUser.compute(key, (k, existing) -> {
            Deque<Instant> deque = (existing != null) ? existing : new ArrayDeque<>();
            prune(deque, cutoff);
            if (deque.size() < MAX_FAILED_ATTEMPTS) {
                deque.addLast(now);
                acquired.set(true);
            }
            return deque;
        });
        return acquired.get();
    }

    public boolean isRateLimited(String username) {
        String key = normalize(username);
        Instant cutoff = clock.instant().minus(WINDOW);
        AtomicBoolean limited = new AtomicBoolean(false);

        attemptsByUser.computeIfPresent(key, (k, deque) -> {
            prune(deque, cutoff);
            limited.set(deque.size() >= MAX_FAILED_ATTEMPTS);
            return deque;
        });
        return limited.get();
    }

    /**
     * Atomically clears recorded attempts in-place inside the same per-key compute lock
     * so concurrent tryAcquire() calls never observe a detached Deque instance.
     */
    public void reset(String username) {
        String key = normalize(username);
        attemptsByUser.computeIfPresent(key, (k, deque) -> {
            deque.clear();
            return deque;
        });
    }
}
