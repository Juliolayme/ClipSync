package com.acme.clipcascade.service;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.*;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.UUID;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.apache.coyote.CloseNowException;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.function.Executable;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;

import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.config.TrafficBudget;
import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.service.HeldFiles.Announced;
import com.acme.clipcascade.service.HeldFiles.Device;
import com.acme.clipcascade.service.HeldFiles.Records;
import com.acme.clipcascade.utils.KeyForms;

/** What needs a clock that can be moved, a disk that is full, or an exact moment. The rest is in HeldFilesServerTests. */
class HeldFilesTests {

    private static final int PIECE = 1 << 20;
    private static final int RECORD = PIECE + 28;
    private static final int SMALL = 100; // One record of 128 bytes.
    private static final String NOTE = KeyForms.b64u(new byte[60]);

    private static final Device LAPTOP = new Device("lan", id());
    private static final Device PHONE = new Device("lan", id());
    private static final Device TABLET = new Device("lan", id());

    @TempDir
    Path place;

    private Path folder;
    private Instant now = Instant.parse("2026-12-31T08:00:00Z");
    private long room = 1L << 50;
    private long dayLimit = -1;
    private JdbcTemplate database;
    private final Set<String> signedIn = new HashSet<>(Set.of(LAPTOP.id(), PHONE.id(), TABLET.id()));
    private final FileShareWebSocketHandler connections = mock(FileShareWebSocketHandler.class);
    private HeldFiles held;

    @BeforeEach
    void database() {
        folder = place.resolve("held");
        DriverManagerDataSource source = new DriverManagerDataSource(
                "jdbc:h2:mem:held" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL");
        new ResourceDatabasePopulator(new ClassPathResource("schema.sql")).execute(source);
        database = new JdbcTemplate(source);
    }

    /** Again with the same database and folder when there are some already. */
    private void start(long accountBytes, long totalBytes) {
        SignedInDevices devices = mock(SignedInDevices.class);
        when(devices.ids(anyString())).thenAnswer(call -> Set.copyOf(signedIn));
        when(devices.takesHeldFiles(anyString(), anyString())).thenReturn(true);
        Clock clock = new Clock() {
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
                return now;
            }
        };
        held = new HeldFiles(accountBytes, totalBytes, new HeldFolder(folder.toString()) {
            @Override
            long room() {
                return room;
            }
        }, database, new TrafficBudget(dayLimit, 0, clock, null), devices, connections, clock);
    }

    private static String id() {
        byte[] bytes = new byte[16];
        new SecureRandom().nextBytes(bytes);
        return KeyForms.b64u(bytes);
    }

    private static byte[] random(int length) {
        byte[] bytes = new byte[length];
        new SecureRandom().nextBytes(bytes);
        return bytes;
    }

    private void pass(Duration time) {
        now = now.plus(time);
    }

    private static Refused refused(String reason, Executable step) {
        Refused refused = assertThrows(Refused.class, step);
        assertEquals(reason, refused.reason());
        return refused;
    }

    private String announce(Device from, Device to, long plainBytes) {
        String id = id();
        assertEquals(new Announced(true, 0, (int) Math.ceilDiv(plainBytes, (long) PIECE)),
                held.announce(from, id, to.id(), NOTE, plainBytes));
        return id;
    }

    private int append(Device from, String id, int number, byte[] records) throws IOException {
        return held.append(from, id, number, records.length, new ByteArrayInputStream(records));
    }

    /** A small one that waits for its receiver. */
    private String ready(Device from, Device to) throws IOException {
        String id = announce(from, to, SMALL);
        assertEquals(1, append(from, id, 0, random(SMALL + 28)));
        held.ready(from, id);
        return id;
    }

    private static byte[] all(Records records) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (records) {
            records.sendTo(out);
        }
        assertEquals(records.length(), out.size());
        return out.toByteArray();
    }

    private Set<String> files() throws IOException {
        try (Stream<Path> files = Files.list(folder)) {
            return new TreeSet<>(files.map(file -> file.getFileName().toString()).toList());
        }
    }

    private Map<String, String> states() {
        return held.parcels("lan").stream().collect(Collectors.toMap(HeldParcel::id, HeldParcel::state));
    }

    /** Does something else after the first bytes. */
    private static InputStream body(byte[] bytes, Executable meanwhile) {
        return new ByteArrayInputStream(bytes) {
            private boolean done;

            @Override
            public int read(byte[] into, int offset, int length) {
                if (pos > 0 && !done) {
                    done = true;
                    assertDoesNotThrow(meanwhile);
                }
                return super.read(into, offset, length);
            }
        };
    }

    /** The same for a receiver. Counts what has arrived. */
    private static class Receiving extends OutputStream {
        private final Executable meanwhile;
        private int bytes;

        private Receiving(Executable meanwhile) {
            this.meanwhile = meanwhile;
        }

        @Override
        public void write(int one) {
            throw new AssertionError();
        }

        @Override
        public void write(byte[] some, int offset, int length) {
            if (bytes == 0) {
                assertDoesNotThrow(meanwhile);
            }
            bytes += length;
        }
    }

    /* ---- Times ---- */

    @Test
    void aParcelIsKeptForADayAndItsEndIsToldForAnother() throws IOException {
        start(RECORD, RECORD);
        String id = announce(LAPTOP, PHONE, SMALL);
        pass(Duration.ofMinutes(9));
        byte[] content = random(SMALL + 28);
        assertEquals(1, append(LAPTOP, id, 0, content));
        pass(Duration.ofMinutes(59));
        held.ready(LAPTOP, id);
        verify(connections).tellHeld("lan", PHONE.id());
        assertEquals(24 * 3600, held.secondsLeft(held.parcels("lan").getFirst()));

        pass(Duration.ofHours(24).minusMillis(1));
        assertEquals(1, held.secondsLeft(held.parcels("lan").getFirst()));
        assertArrayEquals(content, all(held.read(PHONE, id, 0, 1)));
        pass(Duration.ofMillis(1));
        refused("gone", () -> held.read(PHONE, id, 0, 1));
        assertEquals(Map.of(id, "expired"), states());
        assertEquals(Set.of(), files());
        verify(connections).tellHeld("lan", LAPTOP.id());

        pass(Duration.ofHours(24).minusMillis(1));
        held.taken(PHONE, id, "saved"); // Its last word was on the way.
        assertEquals(Map.of(id, "saved"), states());
        held.taken(PHONE, id, "damaged");
        held.ready(LAPTOP, id);
        assertEquals(Map.of(id, "saved"), states(), "only the first counts");
        pass(Duration.ofHours(24));
        assertEquals(Map.of(), states());
    }

    @Test
    void whatIsNeverFinishedGoesWithoutATrace() throws IOException {
        start(10 * RECORD, 10 * RECORD);
        String id = announce(LAPTOP, PHONE, 2 * PIECE);
        String unused = announce(LAPTOP, PHONE, PIECE);
        pass(Duration.ofMinutes(9));
        append(LAPTOP, id, 0, random(RECORD));
        assertEquals(new Announced(false, 0, 1), held.announce(LAPTOP, unused, PHONE.id(), NOTE, PIECE)); // Buys no time.
        pass(Duration.ofMinutes(1));
        assertEquals(Map.of(id, "coming"), states(), "room that nobody uses is free again after ten minutes");
        assertEquals(Set.of(id), files());
        pass(Duration.ofMinutes(58));
        assertEquals(Map.of(id, "coming"), states());
        pass(Duration.ofMinutes(1));
        held.tidy(); // Every minute, also when nobody asks.
        assertEquals(Set.of(), files());
        assertEquals(Map.of(), states());
        refused("gone", () -> append(LAPTOP, id, 1, random(RECORD)));
        verifyNoInteractions(connections);
    }

    @Test
    void aRequestThatCrawlsOrBreaksOffLeavesNothingBehind() throws IOException {
        start(10 * RECORD, 10 * RECORD);
        String id = announce(LAPTOP, PHONE, 3 * PIECE);
        byte[] first = random(RECORD);
        assertEquals(1, append(LAPTOP, id, 0, first));
        byte[] more = random(2 * RECORD);

        assertThrows(CloseNowException.class, () -> held.append(LAPTOP, id, 1, more.length,
                body(more, () -> pass(Duration.ofSeconds(121)))));
        assertThrows(CloseNowException.class, () -> held.append(LAPTOP, id, 1, more.length,
                new ByteArrayInputStream(more, 0, more.length - 1)));
        assertThrows(CloseNowException.class, () -> held.append(LAPTOP, id, 1, more.length, new InputStream() {
            private int calls;

            @Override
            public int read() {
                throw new AssertionError();
            }

            @Override
            public int read(byte[] into, int offset, int length) throws IOException {
                if (calls++ == 3) {
                    throw new IOException("The connection broke");
                }
                return length;
            }
        }));
        assertArrayEquals(first, Files.readAllBytes(folder.resolve(id)));
        assertEquals(1, held.parcels("lan").getFirst().received());

        assertEquals(3, append(LAPTOP, id, 1, more));
        held.ready(LAPTOP, id);
        byte[] arrived = all(held.read(PHONE, id, 0, 8));
        assertArrayEquals(first, Arrays.copyOf(arrived, RECORD));
        assertArrayEquals(more, Arrays.copyOfRange(arrived, RECORD, 3 * RECORD));

        Receiving slow = new Receiving(() -> pass(Duration.ofSeconds(121)));
        Records records = held.read(PHONE, id, 0, 8);
        assertThrows(CloseNowException.class, () -> records.sendTo(slow));
        assertTrue(slow.bytes < RECORD);
        records.close();
    }

    /* ---- Two things at once ---- */

    @Test
    void onlyOneRequestAtATimeAddsToAParcel() throws IOException {
        start(10 * RECORD, 10 * RECORD);
        String id = announce(LAPTOP, PHONE, 2 * PIECE);
        byte[] record = random(RECORD);
        assertEquals(1, held.append(LAPTOP, id, 0, RECORD, body(record, () -> {
            assertEquals(2, refused("busy", () -> append(LAPTOP, id, 0, random(RECORD))).retryAfterSeconds());
            refused("other", () -> append(LAPTOP, id, 1, random(RECORD)));
        })));
        assertArrayEquals(record, Files.readAllBytes(folder.resolve(id)));
        assertEquals(Map.of("received", 1), refused("other", () -> append(LAPTOP, id, 0, record)).details());
        assertEquals(Map.of("received", 1), refused("other", () -> held.ready(LAPTOP, id)).details());
    }

    @Test
    void whatEndsWhileItIsBeingWrittenOrReadIsGone() throws IOException {
        start(10 * RECORD, 10 * RECORD);
        String deleted = announce(LAPTOP, PHONE, PIECE);
        refused("gone", () -> held.append(LAPTOP, deleted, 0, RECORD, body(random(RECORD), () -> {
            held.delete(LAPTOP, deleted);
            refused("exists", () -> held.announce(LAPTOP, deleted, PHONE.id(), NOTE, PIECE));
        })));
        assertEquals(new Announced(true, 0, 1), held.announce(LAPTOP, deleted, PHONE.id(), NOTE, PIECE));
        held.delete(LAPTOP, deleted);

        String signedOut = announce(LAPTOP, PHONE, PIECE);
        refused("gone", () -> held.append(LAPTOP, signedOut, 0, RECORD, body(random(RECORD), () -> signedIn.remove(PHONE.id()))));
        assertEquals(Map.of(signedOut, "signedOut"), states());
        refused("gone", () -> held.ready(LAPTOP, signedOut));
        signedIn.add(PHONE.id());

        for (Executable end : List.<Executable>of(
                () -> held.parcels("lan").forEach(parcel -> held.delete(LAPTOP, parcel.id())),
                () -> pass(Duration.ofSeconds(1)),
                () -> {
                    signedIn.remove(PHONE.id());
                    held.tidy("lan");
                })) {
            signedIn.add(PHONE.id());
            String id = announce(LAPTOP, PHONE, PIECE);
            append(LAPTOP, id, 0, random(RECORD));
            held.ready(LAPTOP, id);
            pass(Duration.ofHours(24).minusSeconds(1));
            Receiving receiving = new Receiving(end);
            Records records = held.read(PHONE, id, 0, 1);
            assertThrows(CloseNowException.class, () -> records.sendTo(receiving));
            assertTrue(receiving.bytes < RECORD);
            records.close();
            held.tidy();
            assertFalse(files().contains(id));
        }
    }

    @Test
    void soManyRequestsRunAtOnce() throws IOException {
        start(10 * RECORD, 1000 * RECORD);
        List<Records> open = new ArrayList<>();
        for (int account = 0; account < 8; account++) {
            for (Device receiver : List.of(PHONE, TABLET)) {
                Device from = new Device("user" + account, LAPTOP.id());
                Device to = new Device("user" + account, receiver.id());
                String id = ready(from, to);
                for (int i = 0; i < 4; i++) {
                    open.add(held.read(to, id, 0, 1));
                }
                refused("busy", () -> held.read(to, id, 0, 1));
            }
            Device from = new Device("user" + account, LAPTOP.id());
            String other = announce(from, new Device("user" + account, PHONE.id()), SMALL);
            refused("busy", () -> append(from, other, 0, random(SMALL + 28)));
        }
        String id = announce(LAPTOP, PHONE, SMALL);
        refused("busy", () -> append(LAPTOP, id, 0, random(SMALL + 28)));
        open.removeFirst().close();
        assertEquals(1, append(LAPTOP, id, 0, random(SMALL + 28)));
        for (Records records : open) {
            records.close();
        }
    }

    /* ---- Room and traffic ---- */

    @Test
    void theRoomIsGivenBackHoweverAParcelEnds() throws IOException {
        start(2 * RECORD, 2 * RECORD);
        List<Executable> ends = List.of(
                () -> held.delete(LAPTOP, held.parcels("lan").getFirst().id()),
                () -> held.taken(PHONE, held.parcels("lan").getFirst().id(), "declined"),
                () -> pass(Duration.ofHours(24)),
                () -> signedIn.remove(PHONE.id()),
                () -> signedIn.removeAll(Set.of(LAPTOP.id(), PHONE.id())));
        for (boolean isReady : new boolean[] { true, false }) {
            for (Executable end : ends) {
                if (!isReady && end == ends.get(1)) {
                    continue; // The receiver does not know of it.
                }
                String id = announce(LAPTOP, PHONE, 2 * PIECE);
                assertEquals(Map.of("usedBytes", 2L * RECORD),
                        refused("full", () -> held.announce(TABLET, id(), PHONE.id(), NOTE, 1)).details());
                assertEquals(isReady ? 2 : 1, append(LAPTOP, id, 0, random(isReady ? 2 * RECORD : RECORD)));
                if (isReady) {
                    held.ready(LAPTOP, id);
                }
                refused("full", () -> held.announce(TABLET, id(), PHONE.id(), NOTE, 1));
                assertDoesNotThrow(end);
                assertEquals(0, HeldFiles.usedBytes(held.parcels("lan")));
                assertEquals(Set.of(), files());
                signedIn.addAll(Set.of(LAPTOP.id(), PHONE.id()));
                pass(Duration.ofHours(24)); // Leaves the list.
            }
        }
        assertEquals(Map.of(), states());
        refused("tooLarge", () -> held.announce(LAPTOP, id(), PHONE.id(), NOTE, 2 * PIECE + 1));
        refused("tooLarge", () -> held.announce(LAPTOP, id(), PHONE.id(), NOTE, 2 * RECORD));
        refused("tooLarge", () -> held.announce(LAPTOP, id(), PHONE.id(), NOTE, Long.MAX_VALUE));
    }

    @Test
    void theServerIsNeverFilledUp() throws IOException {
        start(3 * RECORD, 4 * RECORD);
        String lans = announce(LAPTOP, PHONE, 3 * PIECE);
        Device minh = new Device("minh", LAPTOP.id());
        refused("serverFull", () -> held.announce(minh, id(), PHONE.id(), NOTE, 2 * PIECE));
        String minhs = announce(minh, PHONE, PIECE);
        held.delete(minh, minhs);

        // On the disk everything counts that still has to come.
        room = 4 * RECORD - 1;
        refused("serverFull", () -> held.announce(minh, id(), PHONE.id(), NOTE, PIECE));
        append(LAPTOP, lans, 0, random(RECORD));
        room = 3 * RECORD;
        held.delete(minh, announce(minh, PHONE, PIECE));
        room = RECORD - 1; // Filled by somebody else.
        refused("serverFull", () -> append(LAPTOP, lans, 1, random(RECORD)));
        room = RECORD;
        assertEquals(2, append(LAPTOP, lans, 1, random(RECORD)));
    }

    @Test
    void anAccountHasOnlySoManyParcels() throws IOException {
        start(10 * RECORD, 10 * RECORD);
        for (int i = 0; i < 100; i++) {
            announce(LAPTOP, PHONE, 1);
        }
        refused("tooMany", () -> held.announce(LAPTOP, id(), PHONE.id(), NOTE, 1));
        signedIn.remove(PHONE.id());
        assertEquals(100, states().size());
        signedIn.add(PHONE.id());
        pass(Duration.ofSeconds(1));
        String last = ready(LAPTOP, PHONE);
        held.taken(PHONE, last, "saved");
        assertEquals(100, states().size(), "and as many that have ended");
        assertEquals("saved", states().get(last));
    }

    @Test
    void theReceiverNeverWaitsForTomorrow() throws IOException {
        dayLimit = 128;
        start(RECORD, RECORD);
        assertEquals(Map.of("until", "day"),
                refused("usedUp", () -> held.announce(LAPTOP, id(), PHONE.id(), NOTE, SMALL + 1)).details());
        String id = ready(LAPTOP, PHONE);
        refused("usedUp", () -> held.announce(LAPTOP, id(), PHONE.id(), NOTE, 1));
        all(held.read(PHONE, id, 0, 1));
        all(held.read(PHONE, id, 0, 1));
        refused("usedUp", () -> held.read(PHONE, id, 0, 1));
        pass(Duration.ofHours(16));
        all(held.read(PHONE, id, 0, 1));
        refused("usedUp", () -> held.announce(LAPTOP, id(), PHONE.id(), NOTE, 1));
    }

    @Test
    void eachWayCountsOnce() throws IOException {
        dayLimit = 5 * 128;
        start(RECORD, RECORD);
        String id = ready(LAPTOP, PHONE);
        for (int i = 0; i < 4; i++) {
            all(held.read(PHONE, id, 0, 1));
        }
        refused("usedUp", () -> held.read(PHONE, id, 0, 1));
        String other = ready(new Device("minh", LAPTOP.id()), new Device("minh", PHONE.id()));
        all(held.read(new Device("minh", PHONE.id()), other, 0, 1));
    }

    @Test
    void trafficThatIsUsedUpOnTheWayStopsTheSender() throws IOException {
        dayLimit = 3 * RECORD;
        start(5 * RECORD, 5 * RECORD);
        String one = announce(LAPTOP, PHONE, PIECE);
        String two = announce(LAPTOP, PHONE, 2 * PIECE);
        assertThrows(CloseNowException.class, () -> held.append(LAPTOP, one, 0, RECORD, InputStream.nullInputStream()));
        append(LAPTOP, two, 0, random(RECORD)); // What never came cost nothing.
        held.append(LAPTOP, two, 1, RECORD, body(random(RECORD),
                () -> refused("usedUp", () -> held.announce(TABLET, id(), PHONE.id(), NOTE, 2 * PIECE))));
        assertThrows(CloseNowException.class, () -> held.append(LAPTOP, one, 0, RECORD, new ByteArrayInputStream(new byte[1])));
        refused("usedUp", () -> append(LAPTOP, one, 0, random(RECORD)));
        assertEquals("coming", states().get(one));
    }

    /* ---- The folder ---- */

    @Test
    void onlyWholeRecordsInTheRightNumberCount() throws IOException {
        start(20 * RECORD, 20 * RECORD);
        String id = announce(LAPTOP, PHONE, 9 * PIECE + 5);
        for (int length : new int[] { 0, 1, 33, RECORD - 1, RECORD + 1, 9 * RECORD, 9 * RECORD + 33 }) {
            refused("form", () -> append(LAPTOP, id, 0, new byte[length]));
        }
        refused("form", () -> held.append(LAPTOP, id, 0, -1, new ByteArrayInputStream(new byte[RECORD])));
        assertEquals(8, append(LAPTOP, id, 0, random(8 * RECORD)));
        refused("form", () -> append(LAPTOP, id, 8, random(2 * RECORD)));
        assertEquals(10, append(LAPTOP, id, 8, random(RECORD + 33)));
        refused("other", () -> append(LAPTOP, id, 10, random(RECORD)));
        assertEquals(9L * RECORD + 33, Files.size(folder.resolve(id)));
        assertEquals("rw-------", PosixFilePermissions.toString(Files.getPosixFilePermissions(folder.resolve(id))));
    }

    @Test
    void aStartBringsTheRowsAndTheFilesTogether() throws IOException {
        start(20 * RECORD, 20 * RECORD);
        String whole = ready(LAPTOP, PHONE);
        String lost = ready(LAPTOP, PHONE);
        String tooShort = ready(LAPTOP, PHONE);
        String coming = announce(LAPTOP, PHONE, 2 * PIECE);
        byte[] first = random(RECORD);
        append(LAPTOP, coming, 0, first);
        // As if the power had failed at the worst moments.
        Files.delete(folder.resolve(lost));
        Files.write(folder.resolve(tooShort), new byte[127]);
        Files.write(folder.resolve(coming), new byte[1000], StandardOpenOption.APPEND);
        Files.write(folder.resolve(id()), new byte[10]);
        Path precious = Files.writeString(place.resolve("precious.txt"), "x");
        Files.createSymbolicLink(folder.resolve(id()), precious);
        Files.writeString(folder.resolve("notes.txt"), "not ours");

        start(20 * RECORD, 20 * RECORD);
        assertEquals(Map.of(whole, "ready", coming, "coming"), states());
        assertEquals(new TreeSet<>(Set.of(whole, coming, "notes.txt")), files());
        assertEquals("x", Files.readString(precious));
        all(held.read(PHONE, whole, 0, 1));
        byte[] second = random(RECORD);
        assertEquals(2, append(LAPTOP, coming, 1, second));
        held.ready(LAPTOP, coming);
        assertArrayEquals(first, all(held.read(PHONE, coming, 0, 1)));
        assertArrayEquals(second, all(held.read(PHONE, coming, 1, 1)));

        signedIn.clear(); // As after a restart when logins are only in memory.
        start(20 * RECORD, 20 * RECORD);
        assertEquals(Map.of(), states());
        assertEquals(Set.of("notes.txt"), files());
    }

    @Test
    void noLinkIsFollowedAndNoOtherNameBecomesAPath() throws IOException {
        start(20 * RECORD, 20 * RECORD);
        Path precious = Files.writeString(place.resolve("precious.txt"), "x".repeat(SMALL + 28));
        String planted = id();
        Files.createSymbolicLink(folder.resolve(planted), precious);
        refused("exists", () -> held.announce(LAPTOP, planted, PHONE.id(), NOTE, SMALL));

        String coming = announce(LAPTOP, PHONE, SMALL);
        String ready = ready(LAPTOP, PHONE);
        for (String id : List.of(coming, ready)) {
            Files.delete(folder.resolve(id));
            Files.createSymbolicLink(folder.resolve(id), precious);
        }
        refused("serverFull", () -> append(LAPTOP, coming, 0, random(SMALL + 28)));
        refused("gone", () -> held.read(PHONE, ready, 0, 1));
        held.tidy();
        assertEquals(Map.of(), states());
        assertEquals(Set.of(), files());
        assertEquals("x".repeat(SMALL + 28), Files.readString(precious));

        HeldFolder files = new HeldFolder(folder.toString());
        for (String name : List.of("", "..", "../precious.txt", "a/../../precious.txt00", "\0".repeat(22), "a".repeat(22))) {
            assertThrows(IllegalArgumentException.class, () -> files.create(name), name);
            assertThrows(IllegalArgumentException.class, () -> files.delete(name), name);
        }
    }

    @Test
    void whenItIsOffOrTheFolderCannotBeWrittenNothingStays() throws IOException {
        start(0, RECORD);
        assertEquals(0, held.accountBytes());
        assertFalse(Files.exists(folder), "not made for nothing");

        start(RECORD, RECORD);
        assertEquals(RECORD, held.accountBytes());
        ready(LAPTOP, PHONE);
        start(0, RECORD);
        assertEquals(Set.of(), files());
        assertEquals(0, database.queryForObject("SELECT COUNT(*) FROM held_parcels", Integer.class));

        start(RECORD, RECORD);
        Files.delete(folder.resolve(ready(LAPTOP, PHONE)));
        Files.delete(folder);
        Files.writeString(folder, "a file");
        start(RECORD, RECORD);
        assertEquals(0, held.accountBytes());
        assertEquals(0, database.queryForObject("SELECT COUNT(*) FROM held_parcels", Integer.class));
        held.tidy();

        HeldFolder none = new HeldFolder("\0"); // As D:\files with quotes around it is on Windows.
        assertFalse(none.prepare());
        assertEquals(Map.of(), none.sizes());
    }
}
