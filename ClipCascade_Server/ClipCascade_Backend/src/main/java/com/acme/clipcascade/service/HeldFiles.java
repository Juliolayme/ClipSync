package com.acme.clipcascade.service;

import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.NoSuchFileException;
import java.nio.file.StandardOpenOption;
import java.sql.Connection;
import java.time.Clock;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.atomic.AtomicLong;
import java.util.stream.Collectors;

import org.apache.coyote.CloseNowException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.sql.init.dependency.DependsOnDatabaseInitialization;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.config.TrafficBudget;
import com.acme.clipcascade.model.HeldInbox;
import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;

/**
 * Files that the server keeps for a while, for a device that is switched off or for a link, see docs/v1/HELD.md,
 * sections 3, 4 and 6. They are sealed. The rows of the database say what is there, and {@link HeldFolder} has the
 * content. People without an account come through {@link HeldLinks}.
 *
 * All decisions are made one after the other, in the synchronized methods. Only the bytes themselves come and go
 * at the same time. A row is always changed before its file is deleted, so what a crash leaves behind is a file
 * without a row, and that is looked for.
 */
@Service
@DependsOnDatabaseInitialization
public class HeldFiles {

    public static final int HOURS = 24;

    public static final int MOST_RECORDS_AT_ONCE = 8;
    private static final Duration KEPT = Duration.ofHours(HOURS);
    private static final Duration KEPT_FROM_VISITORS = Duration.ofDays(7);
    private static final Duration UNFINISHED = Duration.ofHours(1);
    /** Room that somebody asked for and never uses is there for others again after this time. */
    private static final Duration UNUSED = Duration.ofMinutes(10);
    /** The last download of a link goes on for so long. */
    static final Duration LAST_DOWNLOAD = Duration.ofHours(6);
    private static final Duration LONGEST_REQUEST = Duration.ofSeconds(120);
    private static final int MOST_PARCELS = 100; // Of one account, and as many that have ended.
    private static final int MOST_INBOXES = 10;
    private static final int MOST_IN_AN_INBOX = 20;
    private static final int MOST_COMING_TO_AN_INBOX = 4;
    private static final int REQUESTS_OF_A_DEVICE = 4;
    private static final int REQUESTS_OF_AN_ACCOUNT = 8;
    /** Those of visitors count apart, so that they never take the places of the devices. */
    private static final int REQUESTS_FOR_A_LINK = 8;
    private static final int REQUESTS_FOR_ALL_LINKS_OF_AN_ACCOUNT = 16;
    private static final int REQUESTS = 64;
    /** So often the receiver may fetch everything, whatever the budget says. */
    private static final int PAID_FOR = 2;

    private static final Logger logger = LoggerFactory.getLogger(HeldFiles.class);
    private static final RowMapper<HeldParcel> PARCEL = (row, number) -> new HeldParcel(row.getString("id"),
            row.getString("kind"), row.getString("username"), row.getString("sender"), row.getString("receiver"),
            row.getString("note"), row.getLong("plain_bytes"), row.getInt("received"), row.getString("state"),
            row.getLong("ends_at"), row.getInt("seconds"), row.getInt("downloads"), row.getInt("taken"));
    private static final RowMapper<HeldInbox> INBOX = (row, number) -> new HeldInbox(row.getString("id"),
            row.getString("username"), row.getString("device"), row.getLong("most_bytes"), row.getLong("came_bytes"),
            row.getLong("ends_at"));
    private static final String KEPT_ONES = "SELECT * FROM held_parcels WHERE state IN ('coming', 'ready')";

    /**
     * A login that asks, by its id in /my-devices. A visitor asks in the name of the account whose link it is, by the
     * id of the link.
     */
    public record Device(String username, String id, boolean isVisitor) {

        public Device(String username, String id) {
            this(username, id, false);
        }
    }

    /** isNew is false when the same was announced before. */
    public record Announced(boolean isNew, int received, int records) {
    }

    private final long accountBytes; // 0 when nothing is kept here.
    private final long totalBytes;
    private final HeldFolder folder;
    private final JdbcTemplate database;
    private final TrafficBudget budget;
    private final SignedInDevices signedInDevices;
    private final FileShareWebSocketHandler connections;
    private final Clock clock;
    /** H2 writes to the disk up to a second later. When the power goes out before that, what a device was told would not be so. */
    private final boolean isWrittenLater;

    /** A request with records. bytes: how much may come or go with it. */
    private record Running(Device device, long bytes) {
    }

    private final List<Running> running = new ArrayList<>();
    private final Set<String> written = new HashSet<>(); // Parcels to which something is just being added.
    private final Map<String, Long> fetched = new HashMap<>(); // How many bytes the receiver has got.

    @Autowired
    public HeldFiles(ClipCascadeProperties properties, JdbcTemplate database, TrafficBudget budget,
            SignedInDevices signedInDevices, FileShareWebSocketHandler connections) {
        this(properties.getHeldFilesAccountLimitInBytes(), properties.getHeldFilesTotalLimitInBytes(),
                new HeldFolder(properties.getHeldFilesFolder()), database, budget, signedInDevices, connections,
                Clock.systemUTC());
    }

    /** For tests, with a clock of their own. */
    HeldFiles(long accountBytes, long totalBytes, HeldFolder folder, JdbcTemplate database, TrafficBudget budget,
            SignedInDevices signedInDevices, FileShareWebSocketHandler connections, Clock clock) {
        this.accountBytes = accountBytes > 0 && folder.prepare() ? accountBytes : 0;
        this.totalBytes = totalBytes;
        this.folder = folder;
        this.database = database;
        this.budget = budget;
        this.signedInDevices = signedInDevices;
        this.connections = connections;
        this.clock = clock;
        isWrittenLater = database.execute(
                (Connection connection) -> "H2".equals(connection.getMetaData().getDatabaseProductName()));
        if (this.accountBytes == 0) {
            database.update("DELETE FROM held_parcels");
            database.update("DELETE FROM held_inboxes");
        }
        tidy();
    }

    /** The most that may lie here for one account, 0 when nothing is kept. */
    public long accountBytes() {
        return accountBytes;
    }

    /** The most that one link to download may have. With more, nobody could ever load all of it in a day. */
    public long linkBytes() {
        return budget.mostOfALink(accountBytes);
    }

    /** The most that may lie here from visitors, for one account. */
    public long inboxBytes() {
        return TrafficBudget.shareOfVisitors(accountBytes);
    }

    /* ---- Sending ---- */

    public synchronized Announced announce(Device sender, String id, String receiver, String note, long plainBytes) {
        tidy(sender.username());
        HeldParcel parcel = HeldParcel.announced(id, HeldParcel.DEVICE, sender.username(), sender.id(), receiver, note,
                plainBytes, 0, 0, whenUnusedEnds());
        Announced before = announcedBefore(parcel);
        if (before != null) {
            return before;
        }
        if (receiver.equals(sender.id())) {
            throw Refused.form();
        }
        if (!signedInDevices.ids(sender.username()).contains(receiver)) {
            throw Refused.noDevice();
        }
        if (!signedInDevices.takesHeldFiles(sender.username(), receiver)) {
            throw Refused.cannotTake();
        }
        return add(parcel);
    }

    /** For whoever has the link, so often and for so long after it is ready. */
    public synchronized Announced announceLink(Device sender, String id, String note, long plainBytes, int seconds,
            int downloads) {
        tidy(sender.username());
        HeldParcel parcel = HeldParcel.announced(id, HeldParcel.LINK, sender.username(), sender.id(), null, note,
                plainBytes, seconds, downloads, whenUnusedEnds());
        Announced before = announcedBefore(parcel);
        return before == null ? add(parcel) : before;
    }

    /** From somebody without an account, for the device that made this inbox. */
    synchronized Announced announceFromVisitor(String inboxId, String id, String note, long plainBytes) {
        HeldInbox inbox = openInbox(inboxId);
        tidy(inbox.username());
        inbox = openInbox(inboxId); // Its device may just have been signed out.
        HeldParcel parcel = HeldParcel.announced(id, HeldParcel.INBOX, inbox.username(), inbox.id(), inbox.device(), note,
                plainBytes, 0, 0, whenUnusedEnds());
        Announced before = announcedBefore(parcel);
        if (before != null) {
            return before;
        }
        List<HeldParcel> there = findAll(inbox.username()).stream()
                .filter(one -> one.isKept() && one.isFromVisitor() && one.sender().equals(inboxId)).toList();
        if (there.size() >= MOST_IN_AN_INBOX || there.stream().filter(one -> one.state().equals(HeldParcel.COMING))
                .count() >= MOST_COMING_TO_AN_INBOX) {
            throw Refused.tooMany();
        }
        if (plainBytes > inbox.mostBytes() || usedBytes(inbox, there) + parcel.heldBytes() > inbox.mostBytes()) {
            throw Refused.full();
        }
        return add(parcel);
    }

    private long whenUnusedEnds() {
        return clock.millis() + UNUSED.toMillis();
    }

    /** Null when the id is free. */
    private Announced announcedBefore(HeldParcel parcel) {
        HeldParcel there = find(parcel.id());
        // Without a row it was deleted, but a request for it is still running.
        if (there == null ? written.contains(parcel.id()) : !there.isKept() || !there.isRepeatedBy(parcel)) {
            throw Refused.exists();
        }
        return there == null ? null : new Announced(false, there.received(), there.records());
    }

    private Announced add(HeldParcel parcel) {
        refuseWithoutRoom(parcel);
        try {
            folder.create(parcel.id());
        } catch (FileAlreadyExistsException e) {
            throw Refused.exists();
        } catch (IOException e) {
            throw diskFailed(parcel.id(), e);
        }
        database.update("INSERT INTO held_parcels (id, kind, username, sender, receiver, note, plain_bytes, received, state, "
                + "ends_at, seconds, downloads, taken) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", parcel.id(),
                parcel.kind(), parcel.username(), parcel.sender(), parcel.receiver(), parcel.note(), parcel.plainBytes(),
                parcel.received(), parcel.state(), parcel.endsAt(), parcel.seconds(), parcel.downloads(), parcel.taken());
        return new Announced(true, 0, parcel.records());
    }

    /** All of a parcel has its room from now on, here and on the disk. */
    private void refuseWithoutRoom(HeldParcel parcel) {
        boolean isFromVisitor = parcel.isFromVisitor();
        long most = parcel.isLink() ? linkBytes() : accountBytes;
        if (parcel.plainBytes() > most || parcel.heldBytes() > most) {
            throw Refused.tooLarge();
        }
        List<HeldParcel> kept = database.query(KEPT_ONES, PARCEL);
        List<HeldParcel> own = kept.stream().filter(one -> one.username().equals(parcel.username())).toList();
        // What comes from visitors has its own limits, and never keeps the account from sending.
        if (!isFromVisitor && own.stream().filter(one -> !one.isFromVisitor()).count() >= MOST_PARCELS) {
            throw Refused.tooMany();
        }
        if (parcel.heldBytes() > (isFromVisitor ? roomForVisitors(own) : accountBytes - usedBytes(own))) {
            throw isFromVisitor ? Refused.full() : Refused.full(usedBytes(own));
        }
        refuseWithoutTraffic(parcel.username(), isFromVisitor, parcel.heldBytes());
        long stillComing = kept.stream().mapToLong(HeldParcel::bytesToCome).sum();
        if (usedBytes(kept) + parcel.heldBytes() > totalBytes || stillComing + parcel.heldBytes() > folder.room()) {
            throw Refused.serverFull();
        }
    }

    /** A quarter of the room is always the owner's. own: all parcels of the account. */
    private long roomForVisitors(List<HeldParcel> own) {
        return Math.min(accountBytes - usedBytes(own),
                inboxBytes() - usedBytes(own.stream().filter(HeldParcel::isFromVisitor).toList()));
    }

    public static long usedBytes(List<HeldParcel> parcels) {
        return parcels.stream().filter(HeldParcel::isKept).mapToLong(HeldParcel::heldBytes).sum();
    }

    /** What is on its way counts only when it has come or gone, but nothing else may use the same traffic meanwhile. */
    private void refuseWithoutTraffic(String username, boolean isForVisitor, long bytes) {
        List<Running> own = running.stream().filter(one -> one.device().username().equals(username)).toList();
        String usedUp = usedUp(username, own.stream().mapToLong(Running::bytes).sum() + bytes);
        if (usedUp == null && isForVisitor) {
            usedUp = usedUpForVisitors(username,
                    own.stream().filter(one -> one.device().isVisitor()).mapToLong(Running::bytes).sum() + bytes);
        }
        if (usedUp != null) {
            throw Refused.usedUp(usedUp);
        }
    }

    private void refuseWithoutTraffic(Device device, long bytes) {
        refuseWithoutTraffic(device.username(), device.isVisitor(), bytes);
    }

    private void count(Device device, long bytes) {
        if (device.isVisitor()) {
            budget.countForVisitors(device.username(), bytes);
        } else {
            budget.count(TrafficBudget.account(device.username()), bytes);
        }
    }

    private static Refused diskFailed(String id, IOException e) {
        logger.warn("The disk did not take parcel {} ({})", id, e.getClass().getSimpleName());
        return Refused.serverFull();
    }

    /** Puts records behind those that are there, all of the body or nothing. Answers with how many there are now. */
    public int append(Device sender, String id, int from, long length, InputStream body) throws CloseNowException {
        Running request = new Running(sender, length);
        HeldParcel parcel = startWriting(request, id, from);
        AtomicLong came = new AtomicLong();
        try {
            long until = clock.millis() + LONGEST_REQUEST.toMillis();
            folder.append(id, parcel.offset(from), length, body, bytes -> {
                came.addAndGet(bytes);
                return clock.millis() < until;
            });
            return finishWriting(parcel, from + wholeRecords(parcel, from, length));
        } catch (CloseNowException e) {
            throw e;
        } catch (NoSuchFileException e) {
            throw Refused.gone(); // Deleted a moment ago.
        } catch (IOException e) {
            throw diskFailed(id, e);
        } finally {
            stopWriting(request, id, came.get());
        }
    }

    /** Whether the next record would be taken now. Answers with how many there are. */
    synchronized int received(Device sender, String id) {
        tidy(sender.username());
        HeldParcel parcel = find(id);
        if (parcel == null || !isFrom(sender, parcel) || !parcel.isKept()) {
            throw Refused.gone();
        }
        long length = parcel.offset(parcel.received() + 1) - parcel.offset(parcel.received());
        refuseWithoutRoom(parcel, length);
        refuseWithoutTraffic(sender, length);
        return parcel.received();
    }

    private void refuseWithoutRoom(HeldParcel parcel, long length) {
        if (length > folder.room()) {
            throw Refused.serverFull();
        }
        if (parcel.isFromVisitor()) { // Whoever breaks off again and again only gets so far.
            HeldInbox inbox = findInbox(parcel.sender());
            if (inbox == null || inbox.cameBytes() + length > 2 * inbox.mostBytes()) {
                throw Refused.full();
            }
        }
    }

    private synchronized HeldParcel startWriting(Running request, String id, int from) {
        Device sender = request.device();
        long length = request.bytes();
        tidy(sender.username());
        HeldParcel parcel = find(id);
        if (parcel == null || !isFrom(sender, parcel) || !parcel.isKept()) {
            throw Refused.gone();
        }
        if (from != parcel.received() || from == parcel.records()) {
            throw Refused.other(parcel.received());
        }
        if (wholeRecords(parcel, from, length) == 0) {
            throw Refused.form();
        }
        if (written.contains(id) || isBusy(sender)) {
            throw Refused.busy();
        }
        refuseWithoutRoom(parcel, length);
        refuseWithoutTraffic(sender, length);
        written.add(id);
        running.add(request);
        return parcel;
    }

    /** How many whole records from this one on make up so many bytes. 0 when none do. */
    private static int wholeRecords(HeldParcel parcel, int from, long length) {
        for (int count = 1; count <= MOST_RECORDS_AT_ONCE && from + count <= parcel.records(); count++) {
            if (parcel.offset(from + count) - parcel.offset(from) == length) {
                return count;
            }
        }
        return 0;
    }

    private synchronized int finishWriting(HeldParcel parcel, int received) {
        tidy(parcel.username());
        if (database.update("UPDATE held_parcels SET received = ?, ends_at = ? WHERE id = ? AND state = ?", received,
                clock.millis() + UNFINISHED.toMillis(), parcel.id(), HeldParcel.COMING) == 0) {
            throw Refused.gone();
        }
        return received;
    }

    private synchronized void stopWriting(Running request, String id, long came) {
        Device sender = request.device();
        written.remove(id);
        running.remove(request);
        count(sender, came);
        if (sender.isVisitor()) {
            database.update("UPDATE held_inboxes SET came_bytes = came_bytes + ? WHERE id = ?", came, sender.id());
        }
    }

    public synchronized void ready(Device sender, String id) {
        tidy(sender.username());
        HeldParcel parcel = find(id);
        if (parcel == null || !isFrom(sender, parcel) || parcel.state().equals(HeldParcel.SIGNED_OUT)) {
            throw Refused.gone();
        }
        if (!parcel.state().equals(HeldParcel.COMING)) {
            return; // Said before.
        }
        if (parcel.received() < parcel.records()) {
            throw Refused.other(parcel.received());
        }
        change(parcel, HeldParcel.READY);
        if (!parcel.isLink()) {
            connections.tellHeld(parcel.username(), parcel.receiver());
        }
    }

    /** Nothing happens when it is not there, or not from this device. A link belongs to all devices of the account. */
    public synchronized void delete(Device sender, String id) {
        tidy(sender.username());
        HeldParcel parcel = find(id);
        if (parcel != null && (isFrom(sender, parcel) || parcel.isLink() && sender.username().equals(parcel.username()))) {
            remove(parcel);
        }
    }

    /* ---- Links ---- */

    /** Only looks, and does the same for every id, so that nobody learns why there is no such link. */
    HeldParcel openLink(String id) {
        HeldParcel parcel = find(id);
        if (parcel == null || !parcel.isLink() || !isReadyNow(parcel) || !parcel.hasDownloadsLeft()) {
            throw Refused.gone();
        }
        return parcel;
    }

    /** One download fewer. After the last one it is kept for as long as that may take. */
    synchronized HeldParcel takeDownload(String id) {
        HeldParcel parcel = openLink(id);
        refuseWithoutTraffic(parcel.username(), true, parcel.heldBytes());
        boolean isLast = parcel.taken() + 1 == parcel.downloads();
        database.update("UPDATE held_parcels SET taken = taken + 1, ends_at = ? WHERE id = ?",
                isLast ? Math.min(parcel.endsAt(), clock.millis() + LAST_DOWNLOAD.toMillis()) : parcel.endsAt(), id);
        return parcel;
    }

    /** Nobody is downloading it any more. */
    synchronized void isDownloaded(String id) {
        HeldParcel parcel = find(id);
        if (parcel != null && parcel.state().equals(HeldParcel.READY) && !parcel.hasDownloadsLeft()) {
            end(parcel, HeldParcel.USED_UP);
        }
    }

    /** False when the same was made before. */
    public synchronized boolean makeInbox(Device device, String id, int seconds, long mostBytes) {
        tidy(device.username());
        HeldInbox there = findInbox(id);
        if (there != null) {
            if (!there.username().equals(device.username()) || !there.device().equals(device.id())
                    || there.mostBytes() != mostBytes) {
                throw Refused.exists();
            }
            return false;
        }
        if (mostBytes > inboxBytes()) {
            throw Refused.tooLarge();
        }
        if (findInboxes(device.username()).size() >= MOST_INBOXES) {
            throw Refused.tooMany();
        }
        database.update("INSERT INTO held_inboxes (id, username, device, most_bytes, came_bytes, ends_at) VALUES (?, ?, ?, ?, 0, ?)",
                id, device.username(), device.id(), mostBytes, clock.millis() + 1000L * seconds);
        return true;
    }

    /** With all that came through it and was not taken. Nothing happens when it is not one of this account. */
    public synchronized void deleteInbox(Device device, String id) {
        tidy(device.username());
        HeldInbox inbox = findInbox(id);
        if (inbox != null && inbox.username().equals(device.username())) {
            remove(inbox);
        }
    }

    /** All of an account. One whose time is over stays for as long as something waits in it. */
    public synchronized List<HeldInbox> inboxes(String username) {
        tidy(username);
        return findInboxes(username);
    }

    /** Only looks, as openLink does. */
    HeldInbox openInbox(String id) {
        HeldInbox inbox = findInbox(id);
        if (inbox == null || inbox.endsAt() <= clock.millis()) {
            throw Refused.gone();
        }
        return inbox;
    }

    /** How much could still come through it now. */
    synchronized long bytesLeft(HeldInbox inbox) {
        List<HeldParcel> parcels = findAll(inbox.username());
        return Math.max(0, Math.min(inbox.mostBytes() - usedBytes(inbox, parcels), roomForVisitors(parcels)));
    }

    /** What has come through it, and what is announced. parcels: at least all that are in it. */
    public static long usedBytes(HeldInbox inbox, List<HeldParcel> parcels) {
        return inbox.cameBytes() + parcels.stream().filter(parcel -> isIn(inbox, parcel)).mapToLong(HeldParcel::bytesToCome).sum();
    }

    /** Whether it lies in this inbox, or is on its way there. */
    public static boolean isIn(HeldInbox inbox, HeldParcel parcel) {
        return parcel.isKept() && parcel.isFromVisitor() && parcel.sender().equals(inbox.id());
    }

    /** "day" or "month" when so much can only come or go for this account after that, else null. */
    public String usedUp(String username, long bytes) {
        return word(budget.tooLittleFor(TrafficBudget.account(username), bytes));
    }

    /** The same for what people without an account may still use of it. */
    public String usedUpForVisitors(String username, long bytes) {
        String usedUp = usedUp(username, bytes);
        return usedUp != null ? usedUp : word(budget.tooLittleFor(TrafficBudget.visitors(username), bytes));
    }

    private static String word(TrafficBudget.UsedUp usedUp) {
        return usedUp == null ? null : usedUp.word();
    }

    /** The account has another name now. Only its links are still there, everything else has ended with its logins. */
    void renamed(String oldUsername, String newUsername) {
        database.update("UPDATE held_parcels SET username = ? WHERE username = ?", newUsername, oldUsername);
    }

    /* ---- Receiving ---- */

    /** So many records, or as many as there are. They have to be closed. */
    public synchronized Records read(Device receiver, String id, int from, int count) {
        tidy(receiver.username());
        HeldParcel parcel = find(id);
        if (parcel == null || !isFor(receiver, parcel) || !parcel.state().equals(HeldParcel.READY)) {
            throw Refused.gone();
        }
        if (from >= parcel.records()) {
            throw Refused.form();
        }
        if (isBusy(receiver)) {
            throw Refused.busy();
        }
        long length = parcel.offset(from + count) - parcel.offset(from);
        if (parcel.isLink() || fetched.getOrDefault(id, 0L) + length > PAID_FOR * parcel.heldBytes()) {
            refuseWithoutTraffic(receiver, length);
        }
        FileChannel file;
        try {
            file = folder.open(id, StandardOpenOption.READ);
        } catch (IOException e) {
            logger.warn("The file of parcel {} cannot be read ({})", id, e.getClass().getSimpleName());
            throw Refused.gone();
        }
        Running request = new Running(receiver, length);
        running.add(request);
        fetched.putIfAbsent(id, 0L);
        return new Records(request, id, file, parcel.offset(from));
    }

    /** Some records on their way to the receiver. */
    public final class Records implements Closeable {
        private final Running request;
        private final String id;
        private final FileChannel file;
        private final long at;
        private final long until = clock.millis() + LONGEST_REQUEST.toMillis();
        private long left;

        private Records(Running request, String id, FileChannel file, long at) {
            this.request = request;
            this.id = id;
            this.file = file;
            this.at = at;
            left = request.bytes();
        }

        public long length() {
            return request.bytes();
        }

        public void sendTo(OutputStream out) throws IOException {
            file.position(at);
            byte[] chunk = new byte[(int) Math.min(HeldFolder.CHUNK_BYTES, left)];
            while (left > 0) {
                int got = isStillReady(id) && clock.millis() < until
                        ? file.read(ByteBuffer.wrap(chunk, 0, (int) Math.min(chunk.length, left))) : -1;
                if (got < 0) {
                    throw new CloseNowException(); // The only way left to say that this is not all.
                }
                out.write(chunk, 0, got);
                left -= got;
            }
        }

        @Override
        public void close() throws IOException {
            synchronized (HeldFiles.this) {
                running.remove(request);
                long went = request.bytes() - left;
                count(request.device(), went);
                fetched.computeIfPresent(id, (one, before) -> before + went); // Unless it is gone.
            }
            file.close();
        }
    }

    private boolean isStillReady(String id) {
        HeldParcel parcel = find(id);
        return parcel != null && isReadyNow(parcel);
    }

    private boolean isReadyNow(HeldParcel parcel) {
        return parcel.state().equals(HeldParcel.READY) && clock.millis() < parcel.endsAt();
    }

    /** What has become of it. The content is not needed any more. */
    public synchronized void taken(Device receiver, String id, String result) {
        tidy(receiver.username());
        HeldParcel parcel = find(id);
        if (parcel == null || !isFor(receiver, parcel) || parcel.state().equals(HeldParcel.COMING)) {
            throw Refused.gone();
        }
        // It may have been fetched to the end just when its time was over.
        if (parcel.state().equals(HeldParcel.READY) || parcel.state().equals(HeldParcel.EXPIRED)) {
            end(parcel, result);
        }
    }

    /* ---- What is there ---- */

    /** All of an account, whoever sent them. What ends first comes first. */
    public synchronized List<HeldParcel> parcels(String username) {
        tidy(username);
        return findAll(username);
    }

    public long secondsLeft(HeldParcel parcel) {
        return secondsUntil(parcel.endsAt());
    }

    public long secondsLeft(HeldInbox inbox) {
        return secondsUntil(inbox.endsAt());
    }

    private long secondsUntil(long time) {
        return Math.max(0, Math.ceilDiv(time - clock.millis(), 1000L));
    }

    HeldParcel find(String id) {
        return database.query("SELECT * FROM held_parcels WHERE id = ?", PARCEL, id).stream().findFirst().orElse(null);
    }

    private List<HeldParcel> findAll(String username) {
        return database.query("SELECT * FROM held_parcels WHERE username = ? ORDER BY ends_at, id", PARCEL, username);
    }

    private HeldInbox findInbox(String id) {
        return database.query("SELECT * FROM held_inboxes WHERE id = ?", INBOX, id).stream().findFirst().orElse(null);
    }

    private List<HeldInbox> findInboxes(String username) {
        return database.query("SELECT * FROM held_inboxes WHERE username = ? ORDER BY ends_at, id", INBOX, username);
    }

    private static boolean isFrom(Device sender, HeldParcel parcel) {
        return sender.username().equals(parcel.username()) && sender.id().equals(parcel.sender())
                && sender.isVisitor() == parcel.isFromVisitor();
    }

    private static boolean isFor(Device receiver, HeldParcel parcel) {
        return receiver.username().equals(parcel.username()) && receiver.isVisitor() == parcel.isLink()
                && receiver.id().equals(parcel.isLink() ? parcel.id() : parcel.receiver());
    }

    private boolean isBusy(Device device) {
        List<Device> asking = running.stream().map(Running::device).toList();
        long ofAccount = asking.stream().filter(one -> one.username().equals(device.username())
                && one.isVisitor() == device.isVisitor()).count();
        long ofDevice = asking.stream().filter(device::equals).count();
        return asking.size() >= REQUESTS
                || ofAccount >= (device.isVisitor() ? REQUESTS_FOR_ALL_LINKS_OF_AN_ACCOUNT : REQUESTS_OF_AN_ACCOUNT)
                || ofDevice >= (device.isVisitor() ? REQUESTS_FOR_A_LINK : REQUESTS_OF_A_DEVICE);
    }

    /* ---- Ending ---- */

    @Scheduled(fixedDelay = 60_000, initialDelay = 60_000)
    public synchronized void tidy() {
        database.queryForList("SELECT username FROM held_parcels UNION SELECT username FROM held_inboxes", String.class)
                .forEach(this::tidy);
        try {
            Map<String, Long> files = folder.sizes();
            for (HeldParcel parcel : database.query(KEPT_ONES, PARCEL)) {
                Long size = files.remove(parcel.id());
                if (size == null || size < parcel.offset(parcel.received())) {
                    logger.warn("The file of parcel {} is missing or too short", parcel.id());
                    remove(parcel);
                }
            }
            files.keySet().forEach(folder::delete);
        } catch (IOException e) {
            logger.warn("Could not look into the folder of CC_HELD_FILES_DIR ({})", e.getClass().getSimpleName());
        }
    }

    /**
     * Ends what is over, by the time or because a login has ended. Done before every answer, because sessions in
     * the database also end without telling anybody.
     */
    public synchronized void tidy(String username) {
        List<HeldInbox> inboxes = findInboxes(username);
        List<HeldParcel> parcels = findAll(username);
        if (inboxes.isEmpty() && parcels.isEmpty()) {
            return;
        }
        Set<String> signedIn = signedInDevices.ids(username);
        for (HeldInbox inbox : inboxes) {
            if (!signedIn.contains(inbox.device())
                    || inbox.endsAt() <= clock.millis() && parcels.stream().noneMatch(parcel -> isIn(inbox, parcel))) {
                remove(inbox);
            }
        }
        if (parcels.stream().anyMatch(HeldParcel::isLink) && !isInUse(username)) {
            parcels.stream().filter(HeldParcel::isLink).forEach(this::remove);
        }
        for (HeldParcel parcel : findAll(username)) {
            boolean isReady = parcel.state().equals(HeldParcel.READY);
            boolean isOver = parcel.endsAt() <= clock.millis();
            // An inbox takes its parcels along, and a link that is ready belongs to the account.
            boolean hasSender = parcel.isFromVisitor() || signedIn.contains(parcel.sender())
                    || parcel.isLink() && !parcel.state().equals(HeldParcel.COMING);
            String end = parcel.isKept() && !parcel.isLink() && !signedIn.contains(parcel.receiver()) ? HeldParcel.SIGNED_OUT
                    : isReady && isOver ? (parcel.hasDownloadsLeft() ? HeldParcel.EXPIRED : HeldParcel.USED_UP) : null;
            if (!hasSender && !(isReady && end == null) || isOver && !isReady) {
                remove(parcel); // Nobody is there to be told, or it was never whole, or it was told for long enough.
            } else if (end != null) {
                end(parcel, end);
            }
        }
    }

    /**
     * Another login, or a new password, has signed these out. What they sent goes too when nobody has taken it, or a
     * stolen phone could leave files that still arrive. The receiver is told nothing.
     */
    synchronized void signedOut(String username, Set<String> loginIds) {
        Set<String> devices = loginIds.stream().map(SignedInDevices::idOf).collect(Collectors.toSet());
        findAll(username).stream().filter(parcel -> parcel.kind().equals(HeldParcel.DEVICE) && parcel.isKept()
                && devices.contains(parcel.sender())).forEach(this::remove);
        tidy(username);
    }

    /** A link needs no login that would end when the account is deleted or locked. */
    private boolean isInUse(String username) {
        return database.queryForObject("SELECT COUNT(*) FROM users WHERE username = ? AND enabled", Integer.class, username) > 0;
    }

    /** The sender still hears of it. */
    private void end(HeldParcel parcel, String state) {
        change(parcel, state);
        // Those of visitors apart, or anybody with a link could push out what the devices still have to hear.
        database.update("DELETE FROM held_parcels WHERE id IN (SELECT id FROM held_parcels WHERE username = ? "
                + "AND state NOT IN ('coming', 'ready') AND kind " + (parcel.isFromVisitor() ? "=" : "<>") + " 'inbox' "
                + "ORDER BY ends_at DESC, id OFFSET " + MOST_PARCELS + " ROWS)", parcel.username());
        dropContent(parcel);
        logger.info("Parcel {}: {}", parcel.id(), state);
        connections.tellHeld(parcel.username(), parcel.sender());
    }

    private void change(HeldParcel parcel, String state) {
        Duration time = !state.equals(HeldParcel.READY) ? KEPT
                : parcel.isLink() ? Duration.ofSeconds(parcel.seconds())
                : parcel.isFromVisitor() ? KEPT_FROM_VISITORS : KEPT;
        database.update("UPDATE held_parcels SET state = ?, ends_at = ? WHERE id = ?", state,
                clock.millis() + time.toMillis(), parcel.id());
        if (isWrittenLater) {
            database.execute("CHECKPOINT SYNC");
        }
    }

    private void remove(HeldInbox inbox) {
        findAll(inbox.username()).stream().filter(parcel -> parcel.isFromVisitor() && parcel.sender().equals(inbox.id()))
                .forEach(this::remove);
        database.update("DELETE FROM held_inboxes WHERE id = ?", inbox.id());
    }

    private void remove(HeldParcel parcel) {
        database.update("DELETE FROM held_parcels WHERE id = ?", parcel.id());
        dropContent(parcel);
    }

    private void dropContent(HeldParcel parcel) {
        fetched.remove(parcel.id());
        folder.delete(parcel.id());
    }
}
