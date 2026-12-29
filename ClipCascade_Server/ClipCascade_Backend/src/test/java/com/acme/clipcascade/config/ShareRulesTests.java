package com.acme.clipcascade.config;

import static org.junit.jupiter.api.Assertions.*;

import java.time.Clock;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;

import com.acme.clipcascade.config.ShareGuard.Reason;
import com.acme.clipcascade.config.ShareGuard.Refusal;
import com.acme.clipcascade.config.ShareRooms.Room;
import com.acme.clipcascade.config.TrafficBudget.UsedUp;

/** The rules of the Share page on their own: codes, counting, addresses and pages. */
class ShareRulesTests {

    private long now;

    private void pass(long seconds) {
        now += TimeUnit.SECONDS.toNanos(seconds);
    }

    @Test
    void codesAreRandomAndNeverTheSameAtOneTime() {
        ShareRooms<String> rooms = new ShareRooms<>(() -> now);
        Set<String> codes = new HashSet<>();
        Set<String> ids = new HashSet<>();
        Room<String> last = null;
        for (int i = 0; i < ShareRooms.MAX_ROOMS; i++) {
            last = rooms.open("host");
            assertTrue(last.code().matches("\\d{6}"));
            assertTrue(last.id().matches("[\\w-]{22}"));
            codes.add(last.code());
            ids.add(last.id());
        }
        assertEquals(ShareRooms.MAX_ROOMS, codes.size());
        assertEquals(ShareRooms.MAX_ROOMS, ids.size());
        assertNull(rooms.open("host"), "the server is full");
        rooms.join(last, "guest");
        assertNull(rooms.open("host"), "pairs count too");
        rooms.close(last);
        assertNotNull(rooms.open("host"));
    }

    @Test
    void aCodeEndsWhenSomeoneComesOrTimeIsUp() {
        ShareRooms<String> rooms = new ShareRooms<>(() -> now);
        Room<String> used = rooms.open("host");
        Room<String> unused = rooms.open("host");
        String code = used.code();
        assertSame(used, rooms.findByCode(code));
        assertSame(used, rooms.findById(used.id()));
        rooms.join(used, "guest");
        assertNull(rooms.findByCode(code));
        assertNull(rooms.findById(used.id()));

        pass(599);
        assertSame(unused, rooms.findById(unused.id()));
        assertTrue(rooms.removeExpired().isEmpty());
        pass(1);
        assertNull(rooms.findById(unused.id()));
        assertNull(rooms.findByCode(unused.code()));
        assertEquals(1, rooms.removeExpired().size());
        assertEquals(1, rooms.size(), "the pair stays");

        rooms.removeGuest(used);
        assertNull(rooms.findByCode(code), "a new code for the next one");
        assertSame(used, rooms.findByCode(used.code()));
        pass(599);
        assertSame(used, rooms.findByCode(used.code()), "with its own ten minutes");
    }

    @Test
    void aRoomWaitsForItsHostWithTheSameCode() {
        ShareRooms<String> rooms = new ShareRooms<>(() -> now);
        Room<String> room = rooms.open("host");
        String code = room.code();
        String resume = room.resume();
        assertTrue(resume.matches("[\\w-]{22}") && !resume.equals(room.id()));
        pass(100);
        rooms.hostLeaves(room, "a");
        assertSame(room, rooms.findByCode(code));
        assertNull(rooms.findByResume(room.id()), "what is in the link does not make anybody the host");
        rooms.join(room, "guest");
        assertNull(rooms.findByCode(code), "one at a time");
        pass(59);
        assertTrue(rooms.waitingFor(ShareWebSocketHandler.WAIT_FOR_HOST).isEmpty());
        pass(1);
        assertEquals(List.of(room), rooms.waitingFor(ShareWebSocketHandler.WAIT_FOR_HOST));
        rooms.stopWaiting(room);
        assertSame(room, rooms.findByCode(code));

        assertSame(room, rooms.findByResume(resume));
        rooms.hostReturns(room, "host again");
        assertEquals(440, rooms.secondsLeft(room));
        rooms.join(room, "guest");
        assertSame(room, rooms.findByResume(resume), "the host may have slept while the guest came");
        room.signal("guest", 10);
        assertSame(room, rooms.findByResume(resume));
        room.signal("host again", 10);
        assertNull(rooms.findByResume(resume), "not in the middle of a handshake");

        rooms.removeGuest(room);
        assertNull(rooms.findByResume(resume));
        rooms.hostLeaves(room, "a");
        pass(600);
        assertNull(rooms.findByResume(room.resume()));
        assertEquals(List.of(room), rooms.removeExpired());
    }

    @Test
    void roomsWithoutTheirHostTakeNobodyThePlace() {
        ShareRooms<String> rooms = new ShareRooms<>(() -> now);
        List<Room<String>> away = new ArrayList<>();
        for (int i = 0; i < ShareRooms.MAX_ROOMS; i++) {
            Room<String> room = rooms.open("host");
            away.add(room);
            rooms.hostLeaves(room, "address " + i / ShareRooms.MAX_AWAY_PER_ADDRESS);
        }
        assertEquals(ShareRooms.MAX_ROOMS, rooms.size());
        rooms.join(away.get(0), "guest");
        assertNotNull(rooms.open("somebody who is here"));
        assertSame(away.get(0), rooms.findByResume(away.get(0).resume()), "somebody waits in this one");
        assertNull(rooms.findByResume(away.get(1).resume()));

        Room<String> one = rooms.open("host");
        rooms.hostLeaves(one, "address 7");
        assertNull(rooms.findByResume(away.get(7 * ShareRooms.MAX_AWAY_PER_ADDRESS).resume()), "so many for one address, the oldest goes");
        assertSame(one, rooms.findByResume(one.resume()));
    }

    @Test
    void whatIsSaidToFindEachOtherIsCountedForAllGuestsOfARoom() {
        ShareRooms<String> rooms = new ShareRooms<>(() -> now);
        Room<String> room = rooms.open("host");
        // Every message comes in and goes out, so 128 KiB are 64 KiB of messages.
        for (int i = 0; i < 8; i++) {
            rooms.join(room, "guest");
            assertTrue(room.signal("guest", 4 << 10));
            assertTrue(room.signal("host", 4 << 10));
            rooms.removeGuest(room);
        }
        rooms.join(room, "guest");
        assertFalse(room.signal("guest", 1));
    }

    private static void allow(Room<String> room, long bytes) {
        room.allow(new ShareLimits.Relay(bytes, "account:lan", null));
    }

    @Test
    void theRelayStopsAtTheLimit() {
        ShareRooms<String> rooms = new ShareRooms<>(() -> now);
        Room<String> room = rooms.open("host");
        rooms.join(room, "guest");
        assertFalse(room.relay(1));
        rooms.removeGuest(room);
        rooms.join(room, "guest");
        allow(room, -1);
        assertTrue(room.relay(Integer.MAX_VALUE) && room.relay(Integer.MAX_VALUE));

        rooms.removeGuest(room);
        rooms.join(room, "guest");
        allow(room, 100L << 20);
        int records = (100 << 20) / 61_440 + 1;
        for (int i = 0; i < records; i++) {
            assertTrue(room.relay(61_440 + 21), "a file of exactly the limit still passes");
        }
        assertFalse(room.relay(1 << 20));
        rooms.removeGuest(room);
        rooms.join(room, "guest");
        allow(room, 1 << 20);
        assertTrue(room.relay(1 << 20), "counted anew for the next guest");
        assertFalse(room.relay(1 << 20));
    }

    @Test
    void wrongTriesCountAgainstTheirAddress() {
        ShareGuard guard = new ShareGuard(() -> now);
        for (int i = 0; i < 20; i++) {
            assertNull(guard.refusal("a", true));
            guard.wrong("a");
        }
        assertEquals(new Refusal(Reason.WRONG, 10), guard.refusal("a", true));
        assertNull(guard.refusal("a", false), "a scanned code or a link still works, as the page says");
        assertNull(guard.refusal("b", true));
        pass(9 * 60 + 1);
        assertEquals(new Refusal(Reason.WRONG, 1), guard.refusal("a", true));
        pass(59);
        assertNull(guard.refusal("a", true));
        guard.wrong("a");
        assertNull(guard.refusal("a", true), "counted anew");
    }

    @Test
    void joiningIsLimitedForEachAddressWhetherRightOrWrong() {
        ShareGuard guard = new ShareGuard(() -> now);
        for (int minute = 0; minute < 10; minute++) {
            for (int i = 0; i < 30; i++) {
                assertNull(guard.refusal("a", i % 2 == 0));
                guard.joins("a");
            }
            assertNull(guard.refusal("b", true));
            if (minute < 9) {
                assertEquals(new Refusal(Reason.JOINS, 1), guard.refusal("a", true));
                assertEquals(new Refusal(Reason.JOINS, 1), guard.refusal("a", false));
            }
            pass(60);
        }
        assertEquals(new Refusal(Reason.JOINS, 50), guard.refusal("a", false));
        pass(50 * 60);
        assertNull(guard.refusal("a", false));
    }

    @Test
    void manyWrongTriesFromEverywhereStopOnlyTheDigits() {
        ShareGuard guard = new ShareGuard(() -> now);
        for (int i = 0; i < 299; i++) {
            guard.wrong("address " + i);
        }
        pass(61);
        guard.wrong("one more");
        assertNull(guard.refusal("b", true), "that was another minute");
        for (int i = 0; i < 299; i++) {
            guard.wrong("again " + i);
        }
        assertEquals(new Refusal(Reason.PAUSED, 1), guard.refusal("b", true));
        assertNull(guard.refusal("b", false), "a scanned code still works");
        pass(59);
        assertEquals(new Refusal(Reason.PAUSED, 1), guard.refusal("b", true));
        pass(1);
        assertNull(guard.refusal("b", true));
    }

    @Test
    void anAddressHasOnlySoManySockets() {
        ShareGuard guard = new ShareGuard(() -> now);
        for (int i = 0; i < 10; i++) {
            assertTrue(guard.enter("a", 10));
        }
        assertFalse(guard.enter("a", 10));
        assertTrue(guard.enter("a", 30), "someone signed in at the same address");
        assertTrue(guard.enter("b", 10));
        guard.change("a", -ShareGuard.FULL);
        guard.change("a", -ShareGuard.FULL);
        assertTrue(guard.enter("a", 10));
        assertFalse(guard.enter("a", 10));
        for (int i = 0; i < 2; i++) { // Two that are paired and quiet make room for one more.
            assertFalse(guard.enter("a", 10));
            guard.change("a", ShareGuard.LITTLE - ShareGuard.FULL);
        }
        assertTrue(guard.enter("a", 10));
    }

    private Instant wallClock = Instant.parse("2026-12-29T23:00:00Z");

    private TrafficBudget budget(long dayLimit, long monthLimit) {
        return budget(dayLimit, monthLimit, null);
    }

    private TrafficBudget budget(long dayLimit, long monthLimit, JdbcTemplate database) {
        return new TrafficBudget(dayLimit, monthLimit, new Clock() {
            @Override
            public ZoneId getZone() {
                return ZoneOffset.UTC;
            }

            @Override
            public Clock withZone(ZoneId zone) {
                return this;
            }

            @Override
            public Instant instant() {
                return wallClock;
            }
        }, database);
    }

    @Test
    void whatIsUsedUpStaysSoAfterARestart() {
        DriverManagerDataSource source = new DriverManagerDataSource("jdbc:h2:mem:relay-usage;DB_CLOSE_DELAY=-1");
        new ResourceDatabasePopulator(new ClassPathResource("schema.sql")).execute(source);
        JdbcTemplate database = new JdbcTemplate(source);

        TrafficBudget before = budget(1_000, 2_500, database);
        assertNull(before.relay("account:lan", 300));
        before.save();
        assertNull(before.relay("account:lan", 200));
        assertNull(before.relay("address:192.0.2.1", 100));
        before.save();

        TrafficBudget after = budget(1_000, 2_500, database);
        assertEquals(new TrafficBudget.Month("2026-12", 1_200, 2_500), after.month());
        assertEquals(UsedUp.DAY, after.relay("account:lan", 1));
        assertNull(after.relay("account:hoa", 1));
        assertEquals(0, database.queryForObject("SELECT COUNT(*) FROM relay_usage WHERE used_by LIKE 'address:%'", Integer.class));
        assertEquals(new TrafficBudget.Left(0, UsedUp.MONTH), budget(-1, 1_000, database).relayLeft("account:hoa"),
                "the limit is lower now than what was used already");

        wallClock = Instant.parse("2027-01-01T00:00:00Z");
        assertEquals(new TrafficBudget.Month("2027-01", 0, 2_500), budget(1_000, 2_500, database).month());
    }

    @Test
    void whatIsPassedOnCountsTwiceForItsAccountAndDayAndForTheMonth() {
        TrafficBudget budget = budget(1_000, 2_500);
        assertEquals(new TrafficBudget.Left(500, UsedUp.DAY), budget.relayLeft("account:lan"));
        assertNull(budget.relay("account:lan", 500));
        assertEquals(UsedUp.DAY, budget.relay("account:lan", 1));
        assertEquals(new TrafficBudget.Left(0, UsedUp.DAY), budget.relayLeft("account:lan"));
        assertNull(budget.relay("account:minh", 500));
        assertEquals(new TrafficBudget.Left(250, UsedUp.MONTH), budget.relayLeft("account:hoa"));
        assertNull(budget.relay("account:hoa", 250));
        assertEquals(UsedUp.MONTH, budget.relay("account:hoa", 1));
        assertEquals(new TrafficBudget.Month("2026-12", 2_500, 2_500), budget.month());

        assertEquals(61, budget.minutesToTomorrow());
        wallClock = wallClock.plusSeconds(3_600);
        assertEquals(UsedUp.MONTH, budget.relay("account:lan", 1), "a new day of the same month");
        wallClock = Instant.parse("2027-01-01T00:00:00Z");
        assertNull(budget.relay("account:lan", 1));
        assertEquals(new TrafficBudget.Month("2027-01", 2, 2_500), budget.month());

        assertEquals(new TrafficBudget.Left(-1, UsedUp.MONTH), budget(-1, 0).relayLeft("account:lan"));
        assertEquals(UsedUp.DAY, budget(0, 0).relay("account:lan", 1));
        assertNull(budget(-1, 0).relay("account:lan", Integer.MAX_VALUE));
    }

    @Test
    void anAddressCanSayOnlySoMuchADay() {
        TrafficBudget budget = budget(-1, 0);
        for (int i = 0; i < 160; i++) {
            assertTrue(budget.maySignal("a"));
            assertTrue(budget.signal("a", 64 << 10));
        }
        assertFalse(budget.maySignal("a"));
        assertFalse(budget.signal("a", 1));
        assertTrue(budget.maySignal("b"));
        wallClock = wallClock.plusSeconds(3_600);
        assertTrue(budget.maySignal("a"));
    }

    @ParameterizedTest
    @CsvSource(nullValues = "-", value = {
            "-,                                -,                          localhost,        8080, true",
            "https://clip.example.com,         clip.example.com,           clip.example.com, 80,   true",  // A proxy that does not tell about HTTPS.
            "https://clip.example.com,         Clip.Example.com:443,       clip.example.com, 443,  true",
            "https://clip.example.com:8743,    clip.example.com:8743,      clip.example.com, 8743, true",
            "https://clip.example.com,         clipcascade:8080,           clip.example.com, 443,  true",  // A proxy that tells.
            "http://192.168.1.5:8080,          192.168.1.5:8080,           192.168.1.5,      8080, true",
            "https://evil.example,             clip.example.com,           clip.example.com, 443,  false",
            "https://clip.example.com.evil.example, clip.example.com,      clip.example.com, 443,  false",
            "https://clip.example.com:9999,    clip.example.com,           clip.example.com, 443,  false",
            "http://localhost:3000,            localhost:8080,             localhost,        8080, false",
            "null,                             clip.example.com,           clip.example.com, 443,  false",
            "'',                               clip.example.com,           clip.example.com, 443,  false",
            "https://clip.example.com@evil.example, clip.example.com,      clip.example.com, 443,  false",
            "chrome-extension://abcdef,        clip.example.com,           clip.example.com, 443,  false" })
    void onlyTheServersOwnPageMayConnect(String origin, String host, String serverName, int port, boolean allowed) {
        assertEquals(allowed, ShareHandshake.isOwnPage(origin, host, serverName, port));
    }
}
