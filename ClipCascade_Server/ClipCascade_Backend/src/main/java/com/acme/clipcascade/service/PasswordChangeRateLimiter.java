package com.acme.clipcascade.service;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import jakarta.servlet.http.HttpSession;

/**
 * Independent sliding-window rate limiter for everything a signed-in device has to prove its password for again:
 * changing it (/update-password), and the key of its account (/account-key).
 *
 * Counted for each login and not for each account. Otherwise a lost phone that is still signed in could keep its
 * owner from changing the password.
 *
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

    /** In the session of a login that was made with a code: what the login that made the code counts as. */
    public static final String COUNTS_AS = PasswordChangeRateLimiter.class.getName() + ".countsAs";
    private static final int MANY_LOGINS = 10_000;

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

    /** What the tries of this login count as. */
    public static String keyOf(HttpSession login) {
        return login.getAttribute(COUNTS_AS) instanceof String other ? other : SignedInDevices.idOf(login.getId());
    }

    private static String normalize(String who) {
        return (who == null) ? "" : who;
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
    public boolean tryAcquire(String who) {
        String key = normalize(who);
        forgetOld();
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

    public boolean isRateLimited(String who) {
        String key = normalize(who);
        Instant cutoff = clock.instant().minus(WINDOW);
        AtomicBoolean limited = new AtomicBoolean(false);

        attemptsByUser.computeIfPresent(key, (k, deque) -> {
            prune(deque, cutoff);
            limited.set(deque.size() >= MAX_FAILED_ATTEMPTS);
            return deque;
        });
        return limited.get();
    }

    /** Until this login may try again, at least 1. */
    public int minutesLeft(String who) {
        Instant now = clock.instant();
        Instant[] first = new Instant[1];
        attemptsByUser.computeIfPresent(normalize(who), (k, deque) -> {
            first[0] = deque.peekFirst();
            return deque;
        });
        long seconds = first[0] == null ? 0 : Duration.between(now, first[0].plus(WINDOW)).toSeconds();
        return (int) Math.max(1, Math.ceilDiv(seconds, 60));
    }

    /** Logins come and go, and most of them never try anything wrong. */
    private void forgetOld() {
        if (attemptsByUser.size() > MANY_LOGINS) {
            Instant cutoff = clock.instant().minus(WINDOW);
            attemptsByUser.keySet().forEach(key -> attemptsByUser.computeIfPresent(key, (k, deque) -> {
                prune(deque, cutoff);
                return deque.isEmpty() ? null : deque;
            }));
        }
    }

    /**
     * Atomically clears recorded attempts in-place inside the same per-key compute lock
     * so concurrent tryAcquire() calls never observe a detached Deque instance.
     */
    public void reset(String who) {
        String key = normalize(who);
        attemptsByUser.computeIfPresent(key, (k, deque) -> {
            deque.clear();
            return deque;
        });
    }
}
