package com.acme.clipcascade.config;

import java.sql.ResultSet;
import java.time.Clock;
import java.time.Duration;
import java.time.LocalDate;
import java.time.YearMonth;
import java.time.ZoneOffset;
import java.time.ZonedDateTime;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;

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
 * Everything that is passed on counts twice, as received and as sent, like the provider counts it.
 * Days and months are those of UTC. What accounts and the whole server have used is written to the
 * database now and then; addresses are only ever kept in memory.
 */
@Component
@DependsOnDatabaseInitialization
public class TrafficBudget {

    static final long SIGNAL_BYTES_PER_ADDRESS = 20L << 20;

    private static final Logger logger = LoggerFactory.getLogger(TrafficBudget.class);
    private static final int REMEMBERED_ADDRESSES = 20_000;
    private static final String EVERYBODY = "everybody";
    private static final String ACCOUNT = "account:";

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

    private LocalDate day;
    private YearMonth month;
    private long usedThisMonth;
    private final Map<String, Long> relayedToday = new HashMap<>();
    // The oldest first.
    private final Map<String, Long> signalledToday = new LinkedHashMap<>() {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, Long> eldest) {
            return size() > REMEMBERED_ADDRESSES;
        }
    };
    private final Map<String, Long> notWritten = new HashMap<>(); // By who used it, the whole sum of the period.

    @Autowired
    public TrafficBudget(ClipCascadeProperties properties, JdbcTemplate database) {
        this(properties.getFileRelayDailyLimitInBytes(), properties.getRelayMonthlyLimitInBytes(), Clock.systemUTC(), database);
    }

    /** For tests, with a clock of their own and perhaps without a database. */
    public TrafficBudget(long dayLimit, long monthLimit, Clock clock, JdbcTemplate database) {
        this.dayLimit = dayLimit;
        this.monthLimit = monthLimit;
        this.clock = clock;
        this.database = database;
        day = LocalDate.now(clock);
        month = YearMonth.from(day);
        if (database != null) {
            database.query("SELECT used_by, used_bytes FROM relay_usage WHERE counted_in = ? OR counted_in = ?", (ResultSet row) -> {
                if (EVERYBODY.equals(row.getString(1))) {
                    usedThisMonth = row.getLong(2);
                } else {
                    relayedToday.put(row.getString(1), row.getLong(2));
                }
            }, day.toString(), month.toString());
        }
    }

    /** Who pays for what is passed on: an account, or the address of someone without one. */
    public static String account(String username) {
        return ACCOUNT + username;
    }

    static String address(String address) {
        return "address:" + address;
    }

    /** Null when it may be passed on, and then it counts. */
    public synchronized UsedUp relay(String payer, int bytes) {
        turnThePage();
        long cost = 2L * bytes;
        if (monthLimit > 0 && usedThisMonth + cost > monthLimit) {
            return UsedUp.MONTH;
        }
        long today = relayedToday.getOrDefault(payer, 0L) + cost;
        if (dayLimit >= 0 && today > dayLimit) {
            return UsedUp.DAY;
        }
        usedThisMonth += cost;
        relayedToday.put(payer, today);
        notWritten.put(EVERYBODY, usedThisMonth);
        if (payer.startsWith(ACCOUNT)) {
            notWritten.put(payer, today);
        }
        return null;
    }

    synchronized Left relayLeft(String payer) {
        turnThePage();
        long today = dayLimit < 0 ? Long.MAX_VALUE : dayLimit - relayedToday.getOrDefault(payer, 0L);
        long thisMonth = monthLimit <= 0 ? Long.MAX_VALUE : monthLimit - usedThisMonth;
        long left = Math.min(today, thisMonth);
        return new Left(left == Long.MAX_VALUE ? -1 : Math.max(0, left) / 2, thisMonth <= today ? UsedUp.MONTH : UsedUp.DAY);
    }

    /** Counts what two devices say to find each other. False when their address has had enough for today. */
    synchronized boolean signal(String address, int bytes) {
        turnThePage();
        return signalledToday.merge(address, 2L * bytes, Long::sum) <= SIGNAL_BYTES_PER_ADDRESS;
    }

    synchronized boolean maySignal(String address) {
        turnThePage();
        return signalledToday.getOrDefault(address, 0L) < SIGNAL_BYTES_PER_ADDRESS;
    }

    int minutesToTomorrow() {
        ZonedDateTime now = ZonedDateTime.now(clock).withZoneSameInstant(ZoneOffset.UTC);
        return (int) Duration.between(now, now.toLocalDate().plusDays(1).atStartOfDay(ZoneOffset.UTC)).toMinutes() + 1;
    }

    public synchronized Month month() {
        turnThePage();
        return new Month(month.toString(), usedThisMonth, Math.max(0, monthLimit));
    }

    private void turnThePage() {
        LocalDate today = LocalDate.now(clock);
        if (today.equals(day)) {
            return;
        }
        day = today;
        relayedToday.clear();
        signalledToday.clear();
        notWritten.keySet().removeIf(user -> !EVERYBODY.equals(user));
        if (!YearMonth.from(today).equals(month)) {
            month = YearMonth.from(today);
            usedThisMonth = 0;
            notWritten.clear();
        }
    }

    /** What is lost when the server is killed is what went through within this time. */
    @Scheduled(fixedDelay = 60_000, initialDelay = 60_000)
    @PreDestroy
    public void save() {
        Map<String, Long> sums;
        String today;
        String thisMonth;
        synchronized (this) {
            turnThePage();
            if (database == null || notWritten.isEmpty()) {
                return;
            }
            sums = Map.copyOf(notWritten);
            notWritten.clear();
            today = day.toString();
            thisMonth = month.toString();
        }
        // Without the lock, so that nothing on its way waits for the database.
        try {
            sums.forEach((user, bytes) -> {
                String period = EVERYBODY.equals(user) ? thisMonth : today;
                if (database.update("UPDATE relay_usage SET used_bytes = ? WHERE used_by = ? AND counted_in = ?", bytes, user, period) == 0) {
                    database.update("INSERT INTO relay_usage (used_by, counted_in, used_bytes) VALUES (?, ?, ?)", user, period, bytes);
                }
            });
            database.update("DELETE FROM relay_usage WHERE counted_in <> ? AND counted_in <> ?", today, thisMonth);
        } catch (DataAccessException e) {
            logger.warn("Could not write down how much was passed on");
            synchronized (this) { // Tried again in a minute, with what has come on top.
                if (today.equals(day.toString())) {
                    sums.forEach(notWritten::putIfAbsent);
                }
            }
        }
    }
}
