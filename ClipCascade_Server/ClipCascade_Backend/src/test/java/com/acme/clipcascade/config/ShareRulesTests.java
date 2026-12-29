package com.acme.clipcascade.config;

import static org.junit.jupiter.api.Assertions.*;

import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import com.acme.clipcascade.config.ShareRooms.Room;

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
        rooms.join(last, "guest", 0);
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
        rooms.join(used, "guest", 0);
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
    void theRelayStopsAtTheLimit() {
        ShareRooms<String> rooms = new ShareRooms<>(() -> now);
        Room<String> room = rooms.open("host");
        rooms.join(room, "guest", 0);
        assertFalse(room.relay(1));
        rooms.removeGuest(room);
        rooms.join(room, "guest", -1);
        assertTrue(room.relay(Integer.MAX_VALUE) && room.relay(Integer.MAX_VALUE));

        rooms.removeGuest(room);
        rooms.join(room, "guest", 100L << 20);
        int records = (100 << 20) / 61_440 + 1;
        for (int i = 0; i < records; i++) {
            assertTrue(room.relay(61_440 + 21), "a file of exactly the limit still passes");
        }
        assertFalse(room.relay(1 << 20));
        rooms.removeGuest(room);
        rooms.join(room, "guest", 1 << 20);
        assertTrue(room.relay(1 << 20), "counted anew for the next guest");
        assertFalse(room.relay(1 << 20));
    }

    @Test
    void wrongTriesCountAgainstTheirAddress() {
        ShareGuard guard = new ShareGuard(() -> now);
        for (int i = 0; i < 10; i++) {
            assertEquals(0, guard.minutesToWait("a", true));
            guard.wrong("a");
        }
        assertEquals(10, guard.minutesToWait("a", true));
        assertEquals(10, guard.minutesToWait("a", false));
        assertEquals(0, guard.minutesToWait("b", true));
        pass(9 * 60 + 1);
        assertEquals(1, guard.minutesToWait("a", true));
        pass(59);
        assertEquals(0, guard.minutesToWait("a", true));
        guard.wrong("a");
        assertEquals(0, guard.minutesToWait("a", true), "counted anew");
    }

    @Test
    void manyWrongTriesFromEverywhereStopOnlyTheDigits() {
        ShareGuard guard = new ShareGuard(() -> now);
        for (int i = 0; i < 299; i++) {
            guard.wrong("address " + i);
        }
        pass(61);
        guard.wrong("one more");
        assertEquals(0, guard.minutesToWait("b", true), "that was another minute");
        for (int i = 0; i < 299; i++) {
            guard.wrong("again " + i);
        }
        assertEquals(1, guard.minutesToWait("b", true));
        assertEquals(0, guard.minutesToWait("b", false), "a scanned code still works");
        pass(59);
        assertEquals(1, guard.minutesToWait("b", true));
        pass(1);
        assertEquals(0, guard.minutesToWait("b", true));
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
        guard.leave("a");
        guard.leave("a");
        assertTrue(guard.enter("a", 10));
    }

    @ParameterizedTest
    @CsvSource(nullValues = "-", value = {
            "203.0.113.7,                 -,                          203.0.113.7,        true",
            "203.0.113.7,                 198.51.100.1,               203.0.113.7,        true",  // Nobody can choose an address.
            "127.0.0.1,                   198.51.100.1,               198.51.100.1,       true",
            "172.18.0.2,                  '9.9.9.9, 198.51.100.1',    198.51.100.1,       true",  // Only what the proxy added.
            "0:0:0:0:0:0:0:1,             198.51.100.1:4711,          198.51.100.1,       true",
            "fd00::2,                     '[2001:db8:1:2::1]:4711',   2001:db8:1:2:9::9,  true",  // One connection, many addresses.
            "2001:db8:1:2::1,             -,                          2001:db8:1:3::1,    false",
            "::ffff:203.0.113.7,          -,                          203.0.113.7,        true",
            "192.168.1.5,                 evil.example,               192.168.1.5,        true",
            "192.168.1.5,                 -,                          192.168.1.6,        false" })
    void visitorsAreToldApartByWhereTheyComeFrom(String remote, String forwardedFor, String sameAs, boolean same) {
        assertEquals(same, ShareAddress.of(sameAs, null).equals(ShareAddress.of(remote, forwardedFor)));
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
