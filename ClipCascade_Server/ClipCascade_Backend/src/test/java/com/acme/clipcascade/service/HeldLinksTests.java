package com.acme.clipcascade.service;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.*;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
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
import org.springframework.test.util.ReflectionTestUtils;

import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.config.TrafficBudget;
import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.service.HeldFiles.Device;
import com.acme.clipcascade.service.HeldFiles.Records;
import com.acme.clipcascade.service.HeldLinks.Place;
import com.acme.clipcascade.service.HeldLinks.Upload;
import com.acme.clipcascade.utils.KeyForms;

/** Links with a clock that can be moved, and their limits. What a server answers is in HeldLinksServerTests. */
class HeldLinksTests {

    private static final int PIECE = 1 << 20;
    private static final int RECORD = PIECE + 28;
    private static final int SMALL = 100; // One record of 128 bytes.
    private static final int DAY = 86_400;
    private static final String NOTE = KeyForms.b64u(new byte[120]);

    private static final Device LAPTOP = new Device("lan", id());
    private static final Device PHONE = new Device("lan", id());

    @TempDir
    Path place;

    private Path folder;
    private Instant now = Instant.parse("2026-12-31T08:00:00Z");
    private long dayLimit = -1;
    private JdbcTemplate database;
    private final Set<String> signedIn = new HashSet<>(Set.of(LAPTOP.id(), PHONE.id()));
    private final FileShareWebSocketHandler connections = mock(FileShareWebSocketHandler.class);
    private HeldFiles held;
    private HeldLinks links;

    @BeforeEach
    void database() {
        folder = place.resolve("held");
        DriverManagerDataSource source = new DriverManagerDataSource(
                "jdbc:h2:mem:links" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL");
        new ResourceDatabasePopulator(new ClassPathResource("schema.sql")).execute(source);
        new ResourceDatabasePopulator(new ClassPathResource("schema.sql")).execute(source); // As at every start.
        database = new JdbcTemplate(source);
        database.update("INSERT INTO users (username, password) VALUES ('lan', 'x')");
    }

    /** Again with the same database and folder when there are some already. */
    private void start(long accountBytes) {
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
        held = new HeldFiles(accountBytes, 1L << 40, new HeldFolder(folder.toString()) {
            @Override
            long room() {
                return 1L << 50;
            }
        }, database, new TrafficBudget(dayLimit, 0, clock, null), devices, connections, clock);
        links = new HeldLinks(true, held, clock::millis);
    }

    private static String id() {
        return KeyForms.b64u(random(16));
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

    private String link(int seconds, int downloads, long plainBytes, byte[] content) throws IOException {
        String id = id();
        held.announceLink(LAPTOP, id, NOTE, plainBytes, seconds, downloads);
        for (int from = 0; from * (long) RECORD < content.length; from += 8) {
            byte[] some = Arrays.copyOfRange(content, from * RECORD, (int) Math.min((from + 8L) * RECORD, content.length));
            held.append(LAPTOP, id, from, some.length, new ByteArrayInputStream(some));
        }
        held.ready(LAPTOP, id);
        return id;
    }

    private String smallLink(int seconds, int downloads) throws IOException {
        return link(seconds, downloads, SMALL, random(SMALL + 28));
    }

    private static byte[] all(Records records) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (records) {
            records.sendTo(out);
        }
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

    private String inbox(int seconds, long mostBytes) {
        String id = id();
        assertTrue(held.makeInbox(PHONE, id, seconds, mostBytes));
        return id;
    }

    private int append(String inbox, String id, String ticket, int from, byte[] records) throws IOException {
        return links.append(inbox, id, ticket, from, records.length, new ByteArrayInputStream(records));
    }

    /** A small one that waits in the inbox. */
    private String given(String inbox) throws IOException {
        String id = id();
        String ticket = links.upload(inbox, id, NOTE, SMALL).ticket();
        assertEquals(1, append(inbox, id, ticket, 0, random(SMALL + 28)));
        links.ready(inbox, id, ticket);
        return id;
    }

    /* ---- Links to download ---- */

    @Test
    void aLinkWorksForItsTimeAndNotAMomentLonger() throws IOException {
        start(10 * RECORD);
        for (int seconds : new int[] { 3600, DAY, 7 * DAY }) {
            String id = smallLink(seconds, 0);
            assertEquals(seconds, held.secondsLeft(links.link(id)));
            signedIn.clear(); // Nobody has to stay signed in for it.
            String ticket = links.download(id);
            pass(Duration.ofSeconds(seconds).minusMillis(1));
            links.link(id);
            String late = links.download(id);
            pass(Duration.ofMillis(1));
            refused("gone", () -> links.link(id));
            refused("gone", () -> links.download(id));
            for (String one : List.of(ticket, late)) {
                refused("gone", () -> links.read(id, one, 0, 1));
            }
            assertEquals("expired", states().get(id));
            assertEquals(Set.of(), files());
            pass(Duration.ofHours(24));
            assertEquals(Map.of(), states());
            signedIn.addAll(Set.of(LAPTOP.id(), PHONE.id()));
        }
    }

    @Test
    void theLastDownloadCanBeFinishedAndThenNothingStays() throws IOException {
        start(10 * RECORD);
        byte[] content = random(SMALL + 28);
        String id = link(7 * DAY, 2, SMALL, content);
        String first = links.download(id);
        String last = links.download(id);
        refused("gone", () -> links.link(id));
        refused("gone", () -> links.download(id));
        assertArrayEquals(content, all(links.read(id, last, 0, 1)));
        links.done(id, last);
        refused("gone", () -> links.read(id, last, 0, 1));
        assertArrayEquals(content, all(links.read(id, first, 0, 1)), "somebody else is still at it");
        links.done(id, first);
        assertEquals(Map.of(id, "usedUp"), states());
        assertEquals(Set.of(), files());
        verify(connections).tellHeld("lan", LAPTOP.id());

        String left = smallLink(7 * DAY, 1);
        String ticket = links.download(left);
        pass(Duration.ofHours(6).minusMillis(1));
        all(links.read(left, ticket, 0, 1));
        pass(Duration.ofMillis(1));
        assertEquals("usedUp", states().get(left), "whoever closes the page says nothing");
        assertEquals(Set.of(), files());

        String endless = smallLink(DAY, 0);
        links.done(endless, links.download(endless));
        links.link(endless);
        String shorter = smallLink(3600, 1);
        links.download(shorter);
        pass(Duration.ofHours(1));
        assertEquals("usedUp", states().get(shorter), "never longer than the link itself");
    }

    @Test
    void aTicketIsForOneParcelAndGivesItOutTwice() throws IOException {
        start(100 * RECORD);
        String id = link(DAY, 0, 3 * PIECE, random(3 * RECORD));
        String other = smallLink(DAY, 0);
        String ticket = links.download(id);
        for (String wrong : Arrays.asList(null, "", id, links.download(other), ticket + "A", ticket.toLowerCase(), "ế")) {
            refused("gone", () -> links.read(id, wrong, 0, 1));
            refused("gone", () -> links.done(id, wrong));
        }
        for (int i = 0; i < 2; i++) {
            assertEquals(3 * RECORD, all(links.read(id, ticket, 0, 8)).length);
        }
        refused("gone", () -> links.read(id, ticket, 2, 1));
        assertEquals(RECORD, all(links.read(id, links.download(id), 2, 1)).length);

        String old = links.download(id);
        pass(Duration.ofHours(6));
        refused("gone", () -> links.read(id, old, 0, 1));

        String kept = links.download(other);
        String unused = links.download(other);
        for (int i = 2; i < HeldLinks.TICKETS_OF_A_LINK; i++) {
            links.download(other);
        }
        all(links.read(other, kept, 0, 1));
        links.download(other); // One too many.
        refused("gone", () -> links.read(other, unused, 0, 1));
        all(links.read(other, kept, 0, 1));
        pass(Duration.ofHours(6));
        links.tidy();
        assertEquals(Map.of(), ReflectionTestUtils.getField(links, "tickets"));
    }

    /** Or a page that has to wait for its turn would soon need another download, and perhaps there is none left. */
    @Test
    void aTicketLosesNothingWhenItIsRefused() throws IOException {
        start(100 * RECORD);
        String id = smallLink(DAY, 9);
        String ticket = links.download(id);
        List<Records> others = new ArrayList<>();
        for (int i = 0; i < 8; i++) {
            others.add(links.read(id, links.download(id), 0, 1));
        }
        for (int i = 0; i < 5; i++) {
            refused("busy", () -> links.read(id, ticket, 0, 1));
        }
        refused("form", () -> links.read(id, ticket, 1, 1));
        others.removeFirst().close();
        assertEquals(128, all(links.read(id, ticket, 0, 1)).length);
        for (Records records : others) {
            records.close();
        }
    }

    /** One visitor is done in the very moment in which another one takes the last download. */
    @Test
    void theLastDownloadIsNotLostToSomebodyWhoIsDone() throws Exception {
        start(10 * RECORD);
        HeldFiles slow = spy(held);
        HeldLinks here = new HeldLinks(true, slow, () -> now.toEpochMilli());
        String id = smallLink(DAY, 2);
        String first = here.download(id);
        Thread done = new Thread(() -> here.done(id, first));
        doAnswer(call -> {
            Object parcel = call.callRealMethod();
            done.start();
            done.join(500);
            return parcel;
        }).when(slow).takeDownload(id);
        String last = here.download(id);
        done.join();
        assertEquals(128, all(here.read(id, last, 0, 1)).length);
        here.done(id, last);
        assertEquals(Map.of(id, "usedUp"), states());
    }

    @Test
    void aDeviceReadsNoLinkAndAVisitorNoParcelOfADevice() throws IOException {
        start(100 * RECORD);
        String link = smallLink(DAY, 0);
        refused("gone", () -> held.read(LAPTOP, link, 0, 1));
        refused("gone", () -> held.taken(LAPTOP, link, "saved"));
        String parcel = id();
        held.announce(LAPTOP, parcel, PHONE.id(), NOTE, SMALL);
        held.append(LAPTOP, parcel, 0, SMALL + 28, new ByteArrayInputStream(random(SMALL + 28)));
        held.ready(LAPTOP, parcel);
        String inbox = inbox(DAY, RECORD);
        String given = given(inbox);
        for (String id : List.of(parcel, given, inbox)) {
            refused("gone", () -> links.link(id));
            refused("gone", () -> links.download(id));
        }
        held.delete(LAPTOP, given); // Only by saying that it is not wanted.
        assertEquals("ready", states().get(given));
        assertEquals(128, all(held.read(PHONE, given, 0, 1)).length);
        refused("gone", () -> held.read(LAPTOP, given, 0, 1));
        held.delete(PHONE, link); // Any device of the account.
        assertFalse(states().containsKey(link));
        held.delete(new Device("minh", PHONE.id()), smallLink(DAY, 0));
        assertEquals(3, states().size());
    }

    @Test
    void whatIsDownloadedCountsForTheAccountAndLeavesAQuarterOfItsDay() throws IOException {
        dayLimit = 8 * 128;
        start(RECORD);
        String id = smallLink(DAY, 0);
        for (int i = 0; i < 5; i++) {
            all(links.read(id, links.download(id), 0, 1));
        }
        assertNull(held.usedUpForVisitors("lan", 128));
        String begun = links.download(id);
        String tooLate = links.download(id);
        all(links.read(id, begun, 0, 1));
        assertEquals(Map.of("until", "day"), refused("usedUp", () -> links.read(id, tooLate, 0, 1)).details());
        refused("usedUp", () -> links.download(id));
        assertEquals("day", held.usedUpForVisitors("lan", 128));
        assertNull(held.usedUp("lan", 128));
        smallLink(DAY, 0);
        assertEquals("day", held.usedUp("lan", 128));
        pass(Duration.ofHours(16));
        refused("gone", () -> links.read(id, tooLate, 0, 1));
        all(links.read(id, links.download(id), 0, 1));
    }

    @Test
    void whenTheAccountIsLockedOrGoneItsLinksGoToo() throws IOException {
        start(10 * RECORD);
        String id = smallLink(7 * DAY, 0);
        signedIn.clear();
        held.renamed("lan", "hoa");
        database.update("UPDATE users SET username = 'hoa'");
        held.tidy();
        links.link(id);
        assertEquals(Map.of(), states());
        assertEquals(1, held.parcels("hoa").size());
        database.update("UPDATE users SET enabled = FALSE");
        held.tidy();
        refused("gone", () -> links.link(id));
        assertEquals(Set.of(), files());
    }

    @Test
    void afterARestartALinkIsStillThere() throws IOException {
        start(10 * RECORD);
        String id = smallLink(DAY, 2);
        String inbox = inbox(DAY, 1000);
        String before = links.download(id);
        start(10 * RECORD);
        refused("gone", () -> links.read(id, before, 0, 1));
        all(links.read(id, links.download(id), 0, 1));
        refused("gone", () -> links.download(id));
        links.inbox(inbox);
        start(0);
        refused("off", () -> links.link(id));
        assertEquals(0, database.queryForObject("SELECT COUNT(*) FROM held_inboxes", Integer.class));
    }

    /* ---- Links to send with ---- */

    @Test
    void anInboxTakesNoMoreThanItsOwnerSaidHoweverSomebodyTries() throws IOException {
        start(100 * RECORD);
        String inbox = inbox(DAY, 4 * RECORD);
        assertEquals(4 * RECORD, links.bytesLeft(links.inbox(inbox)));
        assertTrue(refused("full", () -> links.upload(inbox, id(), NOTE, 4 * PIECE + 1)).details().isEmpty());
        refused("full", () -> links.upload(inbox, id(), NOTE, Long.MAX_VALUE));

        String id = id();
        Upload upload = links.upload(inbox, id, NOTE, 3 * PIECE);
        assertEquals(RECORD, links.bytesLeft(links.inbox(inbox)), "from now on");
        append(inbox, id, upload.ticket(), 0, random(RECORD));
        assertEquals(RECORD, links.bytesLeft(links.inbox(inbox)));
        links.delete(inbox, id, upload.ticket());
        assertEquals(3 * RECORD, links.bytesLeft(links.inbox(inbox)), "what has come has come");
        refused("full", () -> links.upload(inbox, id(), NOTE, 4 * PIECE));

        // Taking it out of the inbox gives nothing back either.
        String taken = id();
        String ticket = links.upload(inbox, taken, NOTE, PIECE).ticket();
        append(inbox, taken, ticket, 0, random(RECORD));
        links.ready(inbox, taken, ticket);
        held.taken(PHONE, taken, "saved");
        assertEquals(2 * RECORD, links.bytesLeft(links.inbox(inbox)));

        // And whoever breaks off again and again gets to twice as much on the way.
        String broken = id();
        String last = links.upload(inbox, broken, NOTE, PIECE).ticket();
        for (int i = 0; i < 20; i++) { // As long as nothing comes, nothing counts.
            assertThrows(CloseNowException.class, () -> links.append(inbox, broken, last, 0, RECORD, InputStream.nullInputStream()));
        }
        for (int i = 0; i < 6; i++) {
            assertEquals(0, links.received(inbox, broken, last));
            assertThrows(CloseNowException.class, () -> links.append(inbox, broken, last, 0, RECORD,
                    new ByteArrayInputStream(random(RECORD - 1))));
        }
        refused("full", () -> links.received(inbox, broken, last));
        refused("full", () -> append(inbox, broken, last, 0, random(RECORD)));
        assertEquals(0, links.bytesLeft(links.inbox(inbox)));
        assertEquals(Set.of(broken), files());
    }

    @Test
    void anInboxHoldsOnlySoManyAndNeverStopsTheAccount() throws IOException {
        start(1000 * RECORD);
        String inbox = inbox(DAY, 100 * RECORD);
        for (int i = 0; i < 4; i++) {
            links.upload(inbox, id(), NOTE, SMALL);
        }
        refused("tooMany", () -> links.upload(inbox, id(), NOTE, SMALL));
        pass(Duration.ofHours(1)); // Those have gone without a trace.
        for (int i = 0; i < 20; i++) {
            given(inbox);
        }
        refused("tooMany", () -> links.upload(inbox, id(), NOTE, SMALL));
        for (int i = 0; i < 9; i++) {
            inbox(DAY, RECORD);
        }
        refused("tooMany", () -> held.makeInbox(LAPTOP, id(), DAY, RECORD));
        for (int i = 0; i < 100; i++) {
            held.announce(LAPTOP, id(), PHONE.id(), NOTE, 1);
        }
        refused("tooMany", () -> held.announceLink(LAPTOP, id(), NOTE, 1, DAY, 0));
        refused("tooLarge", () -> held.makeInbox(PHONE, id(), DAY, 1000L * RECORD + 1));
        assertFalse(held.makeInbox(PHONE, inbox, DAY, 100 * RECORD));
        refused("exists", () -> held.makeInbox(LAPTOP, inbox, DAY, 100 * RECORD));
    }

    @Test
    void aFullAccountTakesNothingFromVisitorsAndSaysNoNumbers() throws IOException {
        dayLimit = 10 * RECORD;
        start(4 * RECORD);
        String inbox = inbox(DAY, 3 * RECORD);
        String id = link(DAY, 0, 3 * PIECE, random(3 * RECORD));
        assertEquals(RECORD, links.bytesLeft(links.inbox(inbox)));
        assertEquals(Map.of(), refused("full", () -> links.upload(inbox, id(), NOTE, 2 * PIECE)).details());
        for (int records : new int[] { 2, 2, 3 }) {
            all(links.read(id, links.download(id), 0, records));
        }
        assertEquals("day", held.usedUp("lan", HeldParcel.RECORD_BYTES));
        held.delete(LAPTOP, id);
        refused("usedUp", () -> links.upload(inbox, id(), NOTE, 1));
    }

    @Test
    void aQuarterOfTheRoomAndOfTheDayIsAlwaysTheOwners() throws IOException {
        dayLimit = 8 * RECORD;
        start(8 * RECORD);
        refused("tooLarge", () -> held.makeInbox(PHONE, id(), DAY, 6 * RECORD + 1));
        String inbox = inbox(DAY, 6 * RECORD);
        String other = inbox(DAY, 6 * RECORD);
        String id = id();
        String ticket = links.upload(inbox, id, NOTE, 4 * PIECE).ticket();
        assertEquals(2 * RECORD, links.bytesLeft(links.inbox(other)));
        refused("full", () -> links.upload(other, id(), NOTE, 2 * PIECE + 1));
        links.upload(other, id(), NOTE, 2 * PIECE);
        assertEquals(0, links.bytesLeft(links.inbox(inbox)));
        link(DAY, 0, 2 * PIECE, random(2 * RECORD));
        refused("full", () -> held.announceLink(LAPTOP, id(), NOTE, 1, DAY, 0));

        append(inbox, id, ticket, 0, random(4 * RECORD));
        links.ready(inbox, id, ticket);
        held.taken(PHONE, id, "saved");
        refused("usedUp", () -> links.upload(other, id(), NOTE, 2 * PIECE + 1));
        held.announce(LAPTOP, id(), PHONE.id(), NOTE, 2 * PIECE);
    }

    @Test
    void noLinkIsLargerThanWhatCanBeDownloadedInADay() {
        dayLimit = 8 * RECORD;
        start(7 * RECORD);
        refused("tooLarge", () -> held.announceLink(LAPTOP, id(), NOTE, 6 * PIECE + 1, DAY, 0));
        held.announceLink(LAPTOP, id(), NOTE, 6 * PIECE, DAY, 0);
        refused("full", () -> held.announce(LAPTOP, id(), PHONE.id(), NOTE, 7 * PIECE));
        dayLimit = -1;
        start(7 * RECORD);
        assertEquals(7 * RECORD, held.linkBytes());
    }

    @Test
    void whatCameWaitsForAWeekAndTheInboxWithIt() throws IOException {
        start(100 * RECORD);
        String inbox = inbox(3600, RECORD);
        String waiting = given(inbox);
        verify(connections).tellHeld("lan", PHONE.id());
        String slow = id();
        Upload upload = links.upload(inbox, slow, NOTE, SMALL);
        pass(Duration.ofMinutes(59));
        String slower = id();
        Upload last = links.upload(inbox, slower, NOTE, SMALL);
        pass(Duration.ofMinutes(1));
        refused("gone", () -> links.inbox(inbox));
        refused("gone", () -> links.upload(inbox, id(), NOTE, SMALL));
        refused("gone", () -> append(inbox, slow, upload.ticket(), 0, random(SMALL + 28)));
        append(inbox, slower, last.ticket(), 0, random(SMALL + 28)); // Who has begun may finish.
        links.ready(inbox, slower, last.ticket());
        assertEquals(1, held.inboxes("lan").size());
        assertEquals(0, held.secondsLeft(held.inboxes("lan").getFirst()));
        pass(Duration.ofDays(7).minusHours(1).minusMillis(1));
        assertEquals("ready", states().get(waiting));
        pass(Duration.ofMillis(1));
        assertEquals(Map.of(waiting, "expired", slower, "ready"), states());
        held.taken(PHONE, slower, "declined");
        assertEquals(List.of(), held.inboxes("lan"));
        assertEquals(Set.of(), files());
    }

    @Test
    void anInboxEndsWithItsLoginAndTakesEverythingAlong() throws IOException {
        start(100 * RECORD);
        List<Executable> ends = List.of(() -> signedIn.remove(PHONE.id()),
                () -> held.deleteInbox(LAPTOP, held.inboxes("lan").getFirst().id()));
        for (Executable end : ends) {
            String inbox = inbox(DAY, RECORD);
            String ready = given(inbox);
            String coming = id();
            Upload upload = links.upload(inbox, coming, NOTE, SMALL);
            held.deleteInbox(new Device("minh", PHONE.id()), inbox);
            assertEquals(Set.of(ready, coming), files());
            assertDoesNotThrow(end);
            held.tidy();
            assertEquals(Set.of(), files());
            assertEquals(Map.of(), states());
            refused("gone", () -> links.inbox(inbox));
            refused("gone", () -> append(inbox, coming, upload.ticket(), 0, random(SMALL + 28)));
            refused("gone", () -> links.ready(inbox, coming, upload.ticket()));
            signedIn.add(PHONE.id());
        }
    }

    @Test
    void aVisitorNeverGetsAnythingBackAndTouchesOnlyTheirOwn() throws IOException {
        start(100 * RECORD);
        String inbox = inbox(DAY, RECORD);
        String id = id();
        Upload upload = links.upload(inbox, id, NOTE, SMALL);
        assertEquals(1, append(inbox, id, upload.ticket(), 0, random(SMALL + 28)));
        assertEquals(1, links.received(inbox, id, upload.ticket()));
        refused("gone", () -> links.read(id, upload.ticket(), 0, 1));

        Upload again = links.upload(inbox, id, NOTE, SMALL); // The answer was lost, or the server was started again.
        assertEquals(1, again.announced().received());
        refused("gone", () -> links.received(inbox, id, upload.ticket()));
        refused("exists", () -> links.upload(inbox, id, KeyForms.b64u(new byte[121]), SMALL));
        String other = inbox(DAY, RECORD);
        refused("exists", () -> links.upload(other, id, NOTE, SMALL));
        refused("gone", () -> links.received(other, id, again.ticket()));
        refused("gone", () -> links.ready(other, id, again.ticket()));
        String second = id();
        Upload seconds = links.upload(inbox, second, NOTE, SMALL);
        refused("gone", () -> links.delete(inbox, id, seconds.ticket()));
        refused("other", () -> links.ready(inbox, second, seconds.ticket()));

        links.ready(inbox, id, again.ticket());
        links.ready(inbox, id, again.ticket());
        refused("gone", () -> links.received(inbox, id, again.ticket()));
        refused("gone", () -> append(inbox, id, again.ticket(), 0, random(SMALL + 28)));
        refused("gone", () -> links.delete(inbox, id, again.ticket()));
        assertEquals("ready", states().get(id));
        held.taken(PHONE, id, "saved");
        links.ready(inbox, id, again.ticket());
        refused("exists", () -> links.upload(inbox, id, NOTE, SMALL));
    }

    /* ---- Who asks too much ---- */

    /** Their notes need not even open. The app that refuses them by itself must not make the server forget anything else. */
    @Test
    void whatVisitorsSendPushesNothingElseOutOfTheList() throws IOException {
        start(1000 * RECORD);
        String own = id();
        held.announce(LAPTOP, own, PHONE.id(), NOTE, SMALL);
        held.append(LAPTOP, own, 0, SMALL + 28, new ByteArrayInputStream(random(SMALL + 28)));
        held.ready(LAPTOP, own);
        held.taken(PHONE, own, "saved");
        String inbox = inbox(DAY, RECORD);
        for (int i = 0; i < 101; i++) {
            pass(Duration.ofSeconds(1));
            held.taken(PHONE, given(inbox), "unreadable");
        }
        assertEquals("saved", states().get(own));
        assertEquals(101, states().size(), "and of theirs there are never more than a hundred");
    }

    @Test
    void visitorsHavePlacesOfTheirOwn() throws IOException {
        start(100 * RECORD);
        List<Place> places = new ArrayList<>();
        for (int address = 0; address < 8; address++) {
            for (int i = 0; i < HeldLinks.PLACES_OF_AN_ADDRESS; i++) {
                places.add(links.enter("192.0.2." + address));
            }
        }
        refused("busy", () -> links.enter("192.0.2.200"));
        places.removeFirst().close();
        refused("busy", () -> links.enter("192.0.2.1"));
        places.add(links.enter("192.0.2.0"));
        places.forEach(Place::close);
        assertEquals(Map.of(), ReflectionTestUtils.getField(links, "places"));

        List<Records> open = new ArrayList<>();
        for (int link = 0; link < 2; link++) {
            String id = smallLink(DAY, 0);
            for (int i = 0; i < 8; i++) {
                open.add(links.read(id, links.download(id), 0, 1));
            }
            refused("busy", () -> links.read(id, links.download(id), 0, 1));
        }
        String third = smallLink(DAY, 0); // The laptop is not kept from sending meanwhile.
        refused("busy", () -> links.read(third, links.download(third), 0, 1));
        open.removeFirst().close();
        open.add(links.read(third, links.download(third), 0, 1));
        for (Records records : open) {
            records.close();
        }
    }

    @Test
    void anAddressBeginsOnlySoOften() {
        start(RECORD);
        for (int i = 0; i < HeldLinks.BEGINNINGS; i++) {
            links.begins("192.0.2.1");
        }
        Refused refused = refused("wait", () -> links.begins("192.0.2.1"));
        assertEquals(List.of(Map.of("minutes", 1), 60), List.of(refused.details(), refused.retryAfterSeconds()));
        links.begins("192.0.2.2");
        pass(Duration.ofSeconds(11));
        links.begins("192.0.2.1");
        refused("wait", () -> links.begins("192.0.2.1"));
    }

    @Test
    void whenLinksAreOffTheyStayButDoNothing() throws IOException {
        start(RECORD);
        String id = smallLink(DAY, 0);
        String inbox = inbox(DAY, RECORD);
        String ticket = links.download(id);
        HeldLinks off = new HeldLinks(false, held, () -> 0);
        assertFalse(off.isOn());
        for (Executable step : List.<Executable>of(() -> off.link(id), () -> off.download(id), () -> off.read(id, ticket, 0, 1),
                () -> off.done(id, ticket), () -> off.inbox(inbox), () -> off.upload(inbox, id(), NOTE, 1),
                () -> off.received(inbox, id, ticket), () -> off.ready(inbox, id, ticket), () -> off.delete(inbox, id, ticket),
                () -> off.begins("192.0.2.1"))) {
            refused("off", step);
        }
        links.link(id);
    }
}
