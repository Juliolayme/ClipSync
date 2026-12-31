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
import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;

/**
 * Files that the server keeps for a while for a device that is switched off, see docs/v1/HELD.md, sections 3 and 4.
 * They are sealed. The rows of the database say what is there, and {@link HeldFolder} has the content.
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
    private static final Duration UNFINISHED = Duration.ofHours(1);
    private static final Duration LONGEST_REQUEST = Duration.ofSeconds(120);
    private static final int MOST_PARCELS = 100; // Of one account, and as many that have ended.
    private static final int REQUESTS_OF_A_DEVICE = 4;
    private static final int REQUESTS_OF_AN_ACCOUNT = 8;
    private static final int REQUESTS = 64;
    /** So often the receiver may fetch everything, whatever the budget says. */
    private static final int PAID_FOR = 2;

    private static final Logger logger = LoggerFactory.getLogger(HeldFiles.class);
    private static final RowMapper<HeldParcel> PARCEL = (row, number) -> new HeldParcel(row.getString("id"),
            row.getString("kind"), row.getString("username"), row.getString("sender"), row.getString("receiver"),
            row.getString("note"), row.getLong("plain_bytes"), row.getInt("received"), row.getString("state"),
            row.getLong("ends_at"));
    private static final String KEPT_ONES = "SELECT * FROM held_parcels WHERE state IN ('coming', 'ready')";

    /** A login that asks, by its id in /my-devices. */
    public record Device(String username, String id) {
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

    private final List<Device> running = new ArrayList<>(); // One for each request with records.
    private final Set<String> written = new HashSet<>(); // Parcels to which something is just being added.
    private final Map<String, Long> fetched = new HashMap<>(); // How many bytes the receiver has asked for.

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
        }
        tidy();
    }

    /** The most that may lie here for one account, 0 when nothing is kept. */
    public long accountBytes() {
        return accountBytes;
    }

    /* ---- Sending ---- */

    public synchronized Announced announce(Device sender, String id, String receiver, String note, long plainBytes) {
        tidy(sender.username());
        HeldParcel there = find(id);
        if (there != null) {
            if (!there.isKept() || !isFrom(sender, there) || !receiver.equals(there.receiver())
                    || !note.equals(there.note()) || plainBytes != there.plainBytes()) {
                throw Refused.exists();
            }
            return new Announced(false, there.received(), there.records());
        }
        if (written.contains(id)) { // Deleted, but a request for it is still running.
            throw Refused.exists();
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
        HeldParcel parcel = new HeldParcel(id, HeldParcel.DEVICE, sender.username(), sender.id(), receiver, note,
                plainBytes, 0, HeldParcel.COMING, clock.millis() + UNFINISHED.toMillis());
        refuseWithoutRoom(parcel);
        try {
            folder.create(id);
        } catch (FileAlreadyExistsException e) {
            throw Refused.exists();
        } catch (IOException e) {
            throw diskFailed(id, e);
        }
        database.update("INSERT INTO held_parcels (id, kind, username, sender, receiver, note, plain_bytes, received, state, "
                + "ends_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", parcel.id(), parcel.kind(), parcel.username(),
                parcel.sender(), parcel.receiver(), parcel.note(), parcel.plainBytes(), parcel.received(), parcel.state(),
                parcel.endsAt());
        return new Announced(true, 0, parcel.records());
    }

    /** All of a parcel has its room from now on, here and on the disk. */
    private void refuseWithoutRoom(HeldParcel parcel) {
        if (parcel.plainBytes() > accountBytes || parcel.heldBytes() > accountBytes) {
            throw Refused.tooLarge();
        }
        List<HeldParcel> kept = database.query(KEPT_ONES, PARCEL);
        List<HeldParcel> own = kept.stream().filter(one -> one.username().equals(parcel.username())).toList();
        if (own.size() >= MOST_PARCELS) {
            throw Refused.tooMany();
        }
        if (usedBytes(own) + parcel.heldBytes() > accountBytes) {
            throw Refused.full(usedBytes(own));
        }
        refuseWhenUsedUp(budget.tooLittleFor(TrafficBudget.account(parcel.username()), parcel.heldBytes()));
        long stillComing = kept.stream().mapToLong(one -> one.heldBytes() - one.offset(one.received())).sum();
        if (usedBytes(kept) + parcel.heldBytes() > totalBytes || stillComing + parcel.heldBytes() > folder.room()) {
            throw Refused.serverFull();
        }
    }

    public static long usedBytes(List<HeldParcel> parcels) {
        return parcels.stream().filter(HeldParcel::isKept).mapToLong(HeldParcel::heldBytes).sum();
    }

    private static void refuseWhenUsedUp(TrafficBudget.UsedUp usedUp) {
        if (usedUp != null) {
            throw Refused.usedUp(usedUp.word());
        }
    }

    private static Refused diskFailed(String id, IOException e) {
        logger.warn("The disk did not take parcel {} ({})", id, e.getClass().getSimpleName());
        return Refused.serverFull();
    }

    /** Puts records behind those that are there, all of the body or nothing. Answers with how many there are now. */
    public int append(Device sender, String id, int from, long length, InputStream body) throws CloseNowException {
        HeldParcel parcel = startWriting(sender, id, from, length);
        try {
            long until = clock.millis() + LONGEST_REQUEST.toMillis();
            folder.append(id, parcel.offset(from), length, body, () -> clock.millis() < until);
            return finishWriting(parcel, from + wholeRecords(parcel, from, length));
        } catch (CloseNowException e) {
            throw e;
        } catch (NoSuchFileException e) {
            throw Refused.gone(); // Deleted a moment ago.
        } catch (IOException e) {
            throw diskFailed(id, e);
        } finally {
            stopWriting(sender, id);
        }
    }

    private synchronized HeldParcel startWriting(Device sender, String id, int from, long length) {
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
        if (length > folder.room()) {
            throw Refused.serverFull();
        }
        refuseWhenUsedUp(budget.spend(TrafficBudget.account(sender.username()), length));
        written.add(id);
        running.add(sender);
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

    private synchronized void stopWriting(Device sender, String id) {
        written.remove(id);
        running.remove(sender);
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
        connections.tellHeld(parcel.username(), parcel.receiver());
    }

    /** Nothing happens when it is not there, or not from this device. */
    public synchronized void delete(Device sender, String id) {
        tidy(sender.username());
        HeldParcel parcel = find(id);
        if (parcel != null && isFrom(sender, parcel)) {
            remove(parcel);
        }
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
        long asked = fetched.getOrDefault(id, 0L) + length;
        String payer = TrafficBudget.account(receiver.username());
        if (asked > PAID_FOR * parcel.heldBytes()) {
            refuseWhenUsedUp(budget.tooLittleFor(payer, length));
        }
        FileChannel file;
        try {
            file = folder.open(id, StandardOpenOption.READ);
        } catch (IOException e) {
            logger.warn("The file of parcel {} cannot be read ({})", id, e.getClass().getSimpleName());
            throw Refused.gone();
        }
        budget.count(payer, length);
        fetched.put(id, asked);
        running.add(receiver);
        return new Records(receiver, id, file, parcel.offset(from), length);
    }

    /** Some records on their way to the receiver. */
    public final class Records implements Closeable {
        private final Device receiver;
        private final String id;
        private final FileChannel file;
        private final long at;
        private final long length;
        private final long until = clock.millis() + LONGEST_REQUEST.toMillis();

        private Records(Device receiver, String id, FileChannel file, long at, long length) {
            this.receiver = receiver;
            this.id = id;
            this.file = file;
            this.at = at;
            this.length = length;
        }

        public long length() {
            return length;
        }

        public void sendTo(OutputStream out) throws IOException {
            file.position(at);
            byte[] chunk = new byte[(int) Math.min(HeldFolder.CHUNK_BYTES, length)];
            for (long left = length; left > 0;) {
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
                running.remove(receiver);
            }
            file.close();
        }
    }

    private boolean isStillReady(String id) {
        HeldParcel parcel = find(id);
        return parcel != null && parcel.state().equals(HeldParcel.READY) && clock.millis() < parcel.endsAt();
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
        return Math.max(0, Math.ceilDiv(parcel.endsAt() - clock.millis(), 1000L));
    }

    private HeldParcel find(String id) {
        return database.query("SELECT * FROM held_parcels WHERE id = ?", PARCEL, id).stream().findFirst().orElse(null);
    }

    private List<HeldParcel> findAll(String username) {
        return database.query("SELECT * FROM held_parcels WHERE username = ? ORDER BY ends_at, id", PARCEL, username);
    }

    private static boolean isFrom(Device sender, HeldParcel parcel) {
        return sender.username().equals(parcel.username()) && sender.id().equals(parcel.sender());
    }

    private static boolean isFor(Device receiver, HeldParcel parcel) {
        return receiver.username().equals(parcel.username()) && receiver.id().equals(parcel.receiver());
    }

    private boolean isBusy(Device device) {
        return running.size() >= REQUESTS
                || running.stream().filter(one -> one.username().equals(device.username())).count() >= REQUESTS_OF_AN_ACCOUNT
                || running.stream().filter(device::equals).count() >= REQUESTS_OF_A_DEVICE;
    }

    /* ---- Ending ---- */

    @Scheduled(fixedDelay = 60_000, initialDelay = 60_000)
    public synchronized void tidy() {
        database.queryForList("SELECT DISTINCT username FROM held_parcels", String.class).forEach(this::tidy);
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
        List<HeldParcel> parcels = findAll(username);
        if (parcels.isEmpty()) {
            return;
        }
        Set<String> signedIn = signedInDevices.ids(username);
        for (HeldParcel parcel : parcels) {
            boolean isReady = parcel.state().equals(HeldParcel.READY);
            boolean isOver = parcel.endsAt() <= clock.millis();
            String end = parcel.isKept() && !signedIn.contains(parcel.receiver()) ? HeldParcel.SIGNED_OUT
                    : isReady && isOver ? HeldParcel.EXPIRED : null;
            if (!signedIn.contains(parcel.sender()) && !(isReady && end == null) || isOver && !isReady) {
                remove(parcel); // Nobody is there to be told, or it was never whole, or it was told for long enough.
            } else if (end != null) {
                end(parcel, end);
            }
        }
    }

    /** The sender still hears of it. */
    private void end(HeldParcel parcel, String state) {
        change(parcel, state);
        database.update("DELETE FROM held_parcels WHERE id IN (SELECT id FROM held_parcels WHERE username = ? "
                + "AND state NOT IN ('coming', 'ready') ORDER BY ends_at DESC, id OFFSET " + MOST_PARCELS + " ROWS)",
                parcel.username());
        dropContent(parcel);
        logger.info("Parcel {}: {}", parcel.id(), state);
        connections.tellHeld(parcel.username(), parcel.sender());
    }

    private void change(HeldParcel parcel, String state) {
        database.update("UPDATE held_parcels SET state = ?, ends_at = ? WHERE id = ?", state,
                clock.millis() + KEPT.toMillis(), parcel.id());
        if (isWrittenLater) {
            database.execute("CHECKPOINT SYNC");
        }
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
