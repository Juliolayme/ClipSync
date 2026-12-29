package com.acme.clipcascade.config;

import java.time.Duration;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.function.LongSupplier;

/**
 * Keeps people from trying codes on the Share page one after another, and one address from taking
 * all the places. Whoever uses it makes sure that only one thread does at a time.
 */
class ShareGuard {

    static final int WRONG_PER_ADDRESS = 20;
    static final int WRONG_PER_MINUTE = 300;
    static final int JOINS_PER_MINUTE = 30;
    static final int JOINS_PER_HOUR = 300;

    /** What a socket takes up of its address. One that is paired and costs hardly any traffic counts a quarter. */
    static final int FULL = 4;
    static final int LITTLE = 1;

    private static final Duration WRONG_WINDOW = Duration.ofMinutes(10);
    private static final long MINUTE = Duration.ofMinutes(1).toNanos();
    private static final int REMEMBERED_ADDRESSES = 20_000;

    /** Why someone has to wait, so that they are told the true reason. */
    enum Reason {
        /** This address joined too often, with right or wrong codes. */
        JOINS,
        /** This address typed too many wrong digits. A scanned code or a link still works. */
        WRONG,
        /** Somebody is guessing, so nobody can use digits. A scanned code or a link still works. */
        PAUSED,
        /** The devices of this address have said too much to each other today, see TrafficBudget. */
        TRAFFIC;

        String word() {
            return name().toLowerCase(Locale.ROOT);
        }
    }

    record Refusal(Reason reason, int minutes) {
    }

    /** Counts what each address does within a time that starts with the first. */
    private final class Counter {
        private record Count(long since, int count) {
        }

        private final long window;
        private final int allowed;
        // The oldest first.
        private final Map<String, Count> counts = new LinkedHashMap<>() {
            @Override
            protected boolean removeEldestEntry(Map.Entry<String, Count> eldest) {
                return size() > REMEMBERED_ADDRESSES;
            }
        };

        private Counter(Duration window, int allowed) {
            this.window = window.toNanos();
            this.allowed = allowed;
        }

        private void add(String address) {
            long now = nanoTime.getAsLong();
            Count count = counts.get(address);
            if (count == null || now - count.since >= window) {
                counts.remove(address); // So that it goes to the end.
                counts.put(address, new Count(now, 1));
            } else {
                counts.put(address, new Count(count.since, count.count + 1));
            }
        }

        /** 0 when it is not too often yet. */
        private long wait(String address) {
            Count count = counts.get(address);
            return count == null || count.count < allowed ? 0 : count.since + window - nanoTime.getAsLong();
        }
    }

    private final LongSupplier nanoTime;
    private final Map<String, Integer> sockets = new HashMap<>();
    private final Counter wrong = new Counter(WRONG_WINDOW, WRONG_PER_ADDRESS);
    private final Counter joinsPerMinute = new Counter(Duration.ofMinutes(1), JOINS_PER_MINUTE);
    private final Counter joinsPerHour = new Counter(Duration.ofHours(1), JOINS_PER_HOUR);
    private long wrongSince;
    private int wrongEverywhere;
    private boolean digitsStopped;
    private long digitsStoppedSince;

    ShareGuard(LongSupplier nanoTime) {
        this.nanoTime = nanoTime;
        wrongSince = nanoTime.getAsLong();
    }

    /** False when this address has too many sockets open. Otherwise it has a full one more. */
    boolean enter(String address, int allowed) {
        if (sockets.getOrDefault(address, 0) + FULL > allowed * FULL) {
            return false;
        }
        change(address, FULL);
        return true;
    }

    /** A socket of this address takes up more or less than before, in all what it had when it closes. */
    void change(String address, int difference) {
        sockets.merge(address, difference, (before, more) -> before + more > 0 ? before + more : null);
    }

    /** Null when this address may join now. */
    Refusal refusal(String address, boolean withDigits) {
        long wait = Math.max(joinsPerMinute.wait(address), joinsPerHour.wait(address));
        if (wait > 0) {
            return new Refusal(Reason.JOINS, minutes(wait));
        }
        if (!withDigits) {
            return null;
        }
        wait = wrong.wait(address);
        if (wait > 0) {
            return new Refusal(Reason.WRONG, minutes(wait));
        }
        wait = digitsStoppedSince + MINUTE - nanoTime.getAsLong();
        digitsStopped &= wait > 0;
        return digitsStopped ? new Refusal(Reason.PAUSED, minutes(wait)) : null;
    }

    private static int minutes(long wait) {
        return (int) ((wait + MINUTE - 1) / MINUTE);
    }

    /** Someone may try to join, with a right or a wrong code. */
    void joins(String address) {
        joinsPerMinute.add(address);
        joinsPerHour.add(address);
    }

    /** Wrong digits. The long ids cannot be guessed, so a link that is too old counts against nobody. */
    void wrong(String address) {
        wrong.add(address);
        long now = nanoTime.getAsLong();
        if (now - wrongSince >= MINUTE) {
            wrongSince = now;
            wrongEverywhere = 0;
        }
        if (++wrongEverywhere >= WRONG_PER_MINUTE) {
            wrongSince = now;
            wrongEverywhere = 0;
            digitsStopped = true;
            digitsStoppedSince = now;
        }
    }
}
