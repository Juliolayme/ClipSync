package com.acme.clipcascade.config;

import java.time.Duration;
import java.util.HashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.LongSupplier;

/**
 * Keeps people from trying codes on the Share page one after another, and one address from taking
 * all the places. Whoever uses it makes sure that only one thread does at a time.
 */
class ShareGuard {

    static final int WRONG_PER_ADDRESS = 10;
    static final int WRONG_PER_MINUTE = 300;

    private static final long ADDRESS_WINDOW = Duration.ofMinutes(10).toNanos();
    private static final long MINUTE = Duration.ofMinutes(1).toNanos();
    private static final int REMEMBERED_ADDRESSES = 20_000;

    private static final class Wrong {
        private final long since;
        private int count;

        private Wrong(long since) {
            this.since = since;
        }
    }

    private final LongSupplier nanoTime;
    private final Map<String, Integer> sockets = new HashMap<>();
    // The oldest first.
    private final Map<String, Wrong> wrongByAddress = new LinkedHashMap<>() {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, Wrong> eldest) {
            return size() > REMEMBERED_ADDRESSES;
        }
    };
    private Wrong wrongEverywhere;
    private boolean digitsStopped;
    private long digitsStoppedSince;

    ShareGuard(LongSupplier nanoTime) {
        this.nanoTime = nanoTime;
        wrongEverywhere = new Wrong(nanoTime.getAsLong());
    }

    /** False when this address has too many sockets open. Otherwise {@link #leave} must follow once. */
    boolean enter(String address, int allowed) {
        int open = sockets.getOrDefault(address, 0);
        if (open >= allowed) {
            return false;
        }
        sockets.put(address, open + 1);
        return true;
    }

    void leave(String address) {
        sockets.computeIfPresent(address, (key, open) -> open > 1 ? open - 1 : null);
    }

    /** For how many minutes this address has to wait before it may try again, 0 when it may now. */
    int minutesToWait(String address, boolean withDigits) {
        long now = nanoTime.getAsLong();
        Wrong wrong = wrongByAddress.get(address);
        if (wrong != null && now - wrong.since >= ADDRESS_WINDOW) {
            wrongByAddress.remove(address);
            wrong = null;
        }
        long wait = wrong != null && wrong.count >= WRONG_PER_ADDRESS ? wrong.since + ADDRESS_WINDOW - now : 0;
        if (withDigits && digitsStopped) {
            long left = digitsStoppedSince + MINUTE - now;
            digitsStopped = left > 0;
            wait = Math.max(wait, left);
        }
        return wait <= 0 ? 0 : (int) ((wait + MINUTE - 1) / MINUTE);
    }

    void wrong(String address) {
        long now = nanoTime.getAsLong();
        for (Iterator<Wrong> oldest = wrongByAddress.values().iterator(); oldest.hasNext()
                && now - oldest.next().since >= ADDRESS_WINDOW;) {
            oldest.remove();
        }
        wrongByAddress.computeIfAbsent(address, key -> new Wrong(now)).count++;

        if (now - wrongEverywhere.since >= MINUTE) {
            wrongEverywhere = new Wrong(now);
        }
        if (++wrongEverywhere.count >= WRONG_PER_MINUTE) {
            wrongEverywhere = new Wrong(now);
            digitsStopped = true;
            digitsStoppedSince = now;
        }
    }
}
