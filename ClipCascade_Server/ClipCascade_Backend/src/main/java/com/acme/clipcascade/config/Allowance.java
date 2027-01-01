package com.acme.clipcascade.config;

import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.LongSupplier;

/**
 * So much at once for everybody who is counted here, and then a little more all the time until it is
 * as much again. It can go below nothing, which only makes the wait longer. In memory only.
 */
public class Allowance {

    private static final int REMEMBERED = 20_000;

    private record Level(double left, long at) {
    }

    private final long most;
    private final double perMillisecond;
    private final LongSupplier milliseconds;
    // Whoever has used nothing for the longest time first.
    private final Map<String, Level> levels = new LinkedHashMap<>() {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, Level> eldest) {
            return size() > REMEMBERED;
        }
    };

    /** The time is the one in which nothing at all becomes the most again. */
    public Allowance(long most, Duration time, LongSupplier milliseconds) {
        this.most = most;
        this.perMillisecond = (double) most / time.toMillis();
        this.milliseconds = milliseconds;
    }

    /** What is left now. It fills up so many times slower. */
    public synchronized double left(String who, int slower) {
        Level level = levels.get(who);
        if (level == null) {
            return most;
        }
        long passed = Math.max(0, milliseconds.getAsLong() - level.at);
        return Math.min(most, level.left + passed * perMillisecond / slower);
    }

    /** Answers with what is left afterwards. */
    public synchronized double spend(String who, long amount, int slower) {
        double left = left(who, slower) - amount;
        levels.remove(who); // So that it goes to the end.
        levels.put(who, new Level(left, milliseconds.getAsLong()));
        return left;
    }

    /** Until so much is there again, at least one. */
    public int minutesUntil(String who, long needed, int slower) {
        double missing = Math.max(0, needed - left(who, slower));
        return (int) Math.max(1, Math.ceil(missing * slower / perMillisecond / 60_000));
    }
}
