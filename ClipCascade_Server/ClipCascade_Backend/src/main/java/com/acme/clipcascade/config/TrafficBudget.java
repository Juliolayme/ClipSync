package com.acme.clipcascade.config;

import java.sql.ResultSet;
import java.time.Clock;
import java.time.Duration;
import java.time.LocalDate;
import java.time.YearMonth;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.LongSupplier;
import java.util.stream.Collectors;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.sql.init.dependency.DependsOnDatabaseInitialization;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import jakarta.annotation.PreDestroy;

/**
 * How much of its traffic the server gives away, because a rented server has only so much each month.
 * Everything counts as it comes in and as it goes out, like the provider counts it. So what is passed on
 * counts twice.
 * Days and months begin at midnight of CC_TIME_ZONE. What accounts and the whole server have used is
 * written to the database now and then; addresses are only ever kept in memory.
 */
@Component
@DependsOnDatabaseInitialization
public class TrafficBudget {

    /**
     * What the devices of one address say without an account: to find each other, and whatever else goes
     * over their lines. Mobile networks put thousands of people behind one address, so whoever uses it up
     * must not take it from the others for longer than minutes.
     */
    static final long SAID_AT_ONCE = 4L << 20;
    static final Duration SAID_AGAIN_AFTER = Duration.ofMinutes(10);
    /** After so much in a day it fills up more slowly. It never ends altogether. */
    static final long SAID_FAST_IN_A_DAY = 128L << 20;
    static final int SLOWER = 4;
    /** What a new pair needs. */
    static final long FOR_A_PAIR = 64L << 10;
    /** So far below nothing not even a new connection is let in. */
    static final long FAR_TOO_MUCH = -(1L << 20);

    private static final Logger logger = LoggerFactory.getLogger(TrafficBudget.class);
    private static final int REMEMBERED_ADDRESSES = 20_000;
    private static final String EVERYBODY = "everybody";
    private static final String ACCOUNT = "account:";
    private static final String VISITORS = "visitors:";

    public enum UsedUp {
        DAY, MONTH;

        /** As the frames for clients say it. */
        public String word() {
            return name().toLowerCase(Locale.ROOT);
        }
    }

    /** How much can still be passed on, -1 without a limit, and which limit that is. */
    record Left(long bytes, UsedUp usedUp) {
    }

    public record Month(String month, long usedBytes, long limitBytes) {
    }

    private final long dayLimit; // -1 for none
    private final long monthLimit; // 0 for none
    private final Clock clock;
    private final JdbcTemplate database; // null in some tests

    // One more than the days on both sides of a change of the clock.
    private static final int REMEMBERED_DAYS = 3;

    private LocalDate day;
    private String month;
    // By month. None is forgotten, so a clock that was wrong for a while takes nothing away.
    private final Map<String, Long> usedInMonth = new HashMap<>();
    // By day and by who used it, the oldest day first.
    private final Map<String, Map<String, Long>> relayedOnDay = new LinkedHashMap<>() {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, Map<String, Long>> eldest) {
            return size() > REMEMBERED_DAYS;
        }
    };
    private Map<String, Long> relayedToday;
    // The oldest first.
    private final Map<String, Long> saidToday = new LinkedHashMap<>() {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, Long> eldest) {
            return size() > REMEMBERED_ADDRESSES;
        }
    };
    private final Allowance said;

    private record Row(String usedBy, String period) {
    }

    private final Map<Row, Long> notWritten = new HashMap<>(); // The whole sum of the period.

    @Autowired
    public TrafficBudget(ClipCascadeProperties properties, JdbcTemplate database) {
        this(properties.getFileRelayDailyLimitInBytes(), properties.getRelayMonthlyLimitInBytes(),
                Clock.system(properties.getTimeZone()), () -> System.nanoTime() / 1_000_000, database);
    }

    /** For tests, with a clock of their own and perhaps without a database. */
    public TrafficBudget(long dayLimit, long monthLimit, Clock clock, JdbcTemplate database) {
        this(dayLimit, monthLimit, clock, clock::millis, database);
    }

    /** The second clock is one that nobody sets. */
    private TrafficBudget(long dayLimit, long monthLimit, Clock clock, LongSupplier milliseconds, JdbcTemplate database) {
        this.dayLimit = dayLimit;
        this.monthLimit = monthLimit;
        this.clock = clock;
        this.database = database;
        said = new Allowance(SAID_AT_ONCE, SAID_AGAIN_AFTER, milliseconds);
        if (database != null) {
            database.query("SELECT used_by, counted_in, used_bytes FROM relay_usage ORDER BY counted_in", (ResultSet row) -> {
                if (EVERYBODY.equals(row.getString(1))) {
                    usedInMonth.put(row.getString(2), row.getLong(3));
                } else {
                    relayedOnDay.computeIfAbsent(row.getString(2), one -> new HashMap<>()).put(row.getString(1), row.getLong(3));
                }
            });
        }
        turnThePage();
    }

    /** Who pays for what is passed on: an account, or the address of someone without one. */
    public static String account(String username) {
        return ACCOUNT + username;
    }

    /** What people without an account use of this one, through its links. It counts for the account too. */
    public static String visitors(String username) {
        return VISITORS + username;
    }

    /** How much of the account they may use, so that there is always something left for its owner. */
    public static long shareOfVisitors(long bytes) {
        return bytes / 4 * 3;
    }

    /** The most that one link can ever give out. */
    public long mostOfALink(long accountBytes) {
        return dayLimit < 0 ? accountBytes : Math.min(accountBytes, shareOfVisitors(dayLimit));
    }

    static String address(String address) {
        return "address:" + address;
    }

    /** Null when it may be passed on, and then it counts. */
    public UsedUp relay(String payer, int bytes) {
        return spend(payer, 2L * bytes);
    }

    /** The same for traffic in one direction. */
    public synchronized UsedUp spend(String payer, long traffic) {
        UsedUp usedUp = tooLittleFor(payer, traffic);
        if (usedUp == null) {
            count(payer, traffic);
        }
        return usedUp;
    }

    /** Null when there is enough for so much. Nothing is counted. */
    public synchronized UsedUp tooLittleFor(String payer, long traffic) {
        turnThePage();
        if (monthLimit > 0 && usedThisMonth() + traffic > monthLimit) {
            return UsedUp.MONTH;
        }
        long limit = payer.startsWith(VISITORS) ? shareOfVisitors(dayLimit) : dayLimit;
        return dayLimit >= 0 && relayedToday.getOrDefault(payer, 0L) + traffic > limit ? UsedUp.DAY : null;
    }

    /** Whether there is enough or not. */
    public synchronized void count(String payer, long traffic) {
        turnThePage();
        countForEverybody(traffic);
        countToday(payer, traffic);
    }

    /** The same for what visitors use of an account. */
    public synchronized void countForVisitors(String username, long traffic) {
        count(account(username), traffic);
        countToday(visitors(username), traffic);
    }

    private void countToday(String payer, long traffic) {
        long today = relayedToday.merge(payer, traffic, Long::sum);
        if (payer.startsWith(ACCOUNT) || payer.startsWith(VISITORS)) {
            notWritten.put(new Row(payer, day.toString()), today);
        }
    }

    private long usedThisMonth() {
        return usedInMonth.getOrDefault(month, 0L);
    }

    private void countForEverybody(long cost) {
        notWritten.put(new Row(EVERYBODY, month), usedInMonth.merge(month, cost, Long::sum));
    }

    synchronized Left relayLeft(String payer) {
        turnThePage();
        long today = dayLimit < 0 ? Long.MAX_VALUE : dayLimit - relayedToday.getOrDefault(payer, 0L);
        long thisMonth = monthLimit <= 0 ? Long.MAX_VALUE : monthLimit - usedThisMonth();
        long left = Math.min(today, thisMonth);
        return new Left(left == Long.MAX_VALUE ? -1 : Math.max(0, left) / 2, thisMonth <= today ? UsedUp.MONTH : UsedUp.DAY);
    }

    /**
     * Counts what the devices of an address said, as it came in and as it went out. It also counts for the
     * month, but whoever is in the middle of something is never stopped by it.
     */
    synchronized void say(String address, long traffic) {
        turnThePage();
        said.spend(address, traffic, slower(address));
        saidToday.merge(address, traffic, Long::sum);
        countForEverybody(traffic);
    }

    private int slower(String address) {
        return saidToday.getOrDefault(address, 0L) > SAID_FAST_IN_A_DAY ? SLOWER : 1;
    }

    /** Whether there is enough for one more pair. */
    synchronized boolean maySay(String address) {
        turnThePage();
        return said.left(address, slower(address)) >= FOR_A_PAIR;
    }

    synchronized boolean hasSaidFarTooMuch(String address) {
        turnThePage();
        return said.left(address, slower(address)) < FAR_TOO_MUCH;
    }

    synchronized int minutesUntilItMaySay(String address) {
        turnThePage();
        return said.minutesUntil(address, FOR_A_PAIR, slower(address));
    }

    public synchronized Month month() {
        turnThePage();
        return new Month(month, usedThisMonth(), Math.max(0, monthLimit));
    }

    /** Also back, when somebody corrects the clock. Then what was counted before counts again. */
    private void turnThePage() {
        LocalDate today = LocalDate.now(clock);
        if (today.equals(day)) {
            return;
        }
        day = today;
        month = YearMonth.from(today).toString();
        relayedToday = relayedOnDay.computeIfAbsent(today.toString(), one -> new HashMap<>());
        saidToday.clear();
    }

    /** What is lost when the server is killed is what went through within this time. */
    @Scheduled(fixedDelay = 60_000, initialDelay = 60_000)
    @PreDestroy
    public void save() {
        Map<Row, Long> sums;
        List<String> days;
        synchronized (this) {
            turnThePage();
            if (database == null || notWritten.isEmpty()) {
                return;
            }
            sums = Map.copyOf(notWritten);
            notWritten.clear();
            days = List.copyOf(relayedOnDay.keySet());
        }
        // Without the lock, so that nothing on its way waits for the database.
        try {
            sums.forEach((row, bytes) -> {
                if (database.update("UPDATE relay_usage SET used_bytes = ? WHERE used_by = ? AND counted_in = ?",
                        bytes, row.usedBy, row.period) == 0) {
                    database.update("INSERT INTO relay_usage (used_by, counted_in, used_bytes) VALUES (?, ?, ?)",
                            row.usedBy, row.period, bytes);
                }
            });
            // The sums of the months stay. That is one short row a month.
            database.update("DELETE FROM relay_usage WHERE used_by <> '" + EVERYBODY + "' AND counted_in NOT IN ("
                    + days.stream().map(one -> "?").collect(Collectors.joining(", ")) + ")", days.toArray());
        } catch (DataAccessException e) {
            logger.warn("Could not write down how much was passed on");
            synchronized (this) { // Tried again in a minute, with what has come on top.
                sums.forEach(notWritten::putIfAbsent);
            }
        }
    }
}
