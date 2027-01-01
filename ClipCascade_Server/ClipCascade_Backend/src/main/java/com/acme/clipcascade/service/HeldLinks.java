package com.acme.clipcascade.service;

import java.io.Closeable;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.function.LongSupplier;

import org.apache.coyote.CloseNowException;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import com.acme.clipcascade.config.Allowance;
import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.model.HeldInbox;
import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.service.HeldFiles.Announced;
import com.acme.clipcascade.service.HeldFiles.Device;
import com.acme.clipcascade.service.HeldFiles.Records;
import com.acme.clipcascade.utils.KeyForms;

/**
 * What people without an account may do with links, see docs/v1/HELD.md, section 6. Everybody on the Internet can ask
 * here, so nobody gets a thread for longer than a moment without a link that works, and with one only a few.
 *
 * Whoever has begun a download or an upload has a ticket for it. Tickets are only in memory.
 */
@Service
public class HeldLinks {

    private static final Duration TICKET = HeldFiles.LAST_DOWNLOAD;
    /** Those of one link. After that the one that was used least lately goes. */
    static final int TICKETS_OF_A_LINK = 500;
    /** What a ticket gives out, in times the size of the parcel. */
    private static final int MOST_TIMES = 2;
    /** Downloads and uploads that one address begins, and as many again in this time. */
    static final int BEGINNINGS = 60;
    private static final Duration BEGINNINGS_AGAIN_AFTER = Duration.ofMinutes(10);
    /** Requests at a time with which a thread may have to wait for somebody. */
    static final int PLACES_OF_AN_ADDRESS = 4;
    static final int PLACES = 32;

    /** Given back when it is closed. */
    public interface Place extends Closeable {
        @Override
        void close();
    }

    /** What somebody needs who begins an upload, or who goes on with one after the ticket was lost. */
    public record Upload(String ticket, Announced announced) {
    }

    private static final class Ticket {
        private final byte[] value;
        private final long until;
        private long bytes; // Given out so far.

        private Ticket(byte[] value, long until) {
            this.value = value;
            this.until = until;
        }
    }

    private final boolean isEnabled;
    private final HeldFiles held;
    private final LongSupplier milliseconds; // Of a clock that nobody sets.
    private final Allowance beginnings;
    private final Map<String, Integer> places = new HashMap<>(); // By address.
    private int placesTaken;
    private final Map<String, List<Ticket>> tickets = new HashMap<>(); // By parcel, the one used last at the end.
    private final SecureRandom random = new SecureRandom();

    @Autowired
    public HeldLinks(ClipCascadeProperties properties, HeldFiles held) {
        this(properties.isLinksEnabled(), held, () -> System.nanoTime() / 1_000_000);
    }

    /** For tests, with a clock of their own. */
    HeldLinks(boolean isEnabled, HeldFiles held, LongSupplier milliseconds) {
        this.isEnabled = isEnabled;
        this.held = held;
        this.milliseconds = milliseconds;
        beginnings = new Allowance(BEGINNINGS, BEGINNINGS_AGAIN_AFTER, milliseconds);
    }

    /** Whether links can be made and used here. */
    public boolean isOn() {
        return isEnabled && held.accountBytes() > 0;
    }

    /** Links that were made while this was on stay until their time is over, but do nothing. */
    public void refuseWhenOff() {
        if (!isOn()) {
            throw Refused.off();
        }
    }

    /* ---- Who asks too much ---- */

    /** Somebody at this address begins a download or an upload, or tries to. */
    public void begins(String address) {
        refuseWhenOff();
        if (beginnings.left(address, 1) < 1) {
            throw Refused.waitFor(beginnings.minutesUntil(address, 1, 1));
        }
        beginnings.spend(address, 1, 1);
    }

    /** Taken for as long as a thread may have to wait for somebody at this address. */
    public synchronized Place enter(String address) {
        int taken = places.getOrDefault(address, 0);
        if (taken >= PLACES_OF_AN_ADDRESS || placesTaken >= PLACES) {
            throw Refused.busy();
        }
        places.put(address, taken + 1);
        placesTaken++;
        return () -> leave(address);
    }

    private synchronized void leave(String address) {
        places.computeIfPresent(address, (one, taken) -> taken == 1 ? null : taken - 1);
        placesTaken--;
    }

    /* ---- Tickets ---- */

    private synchronized String newTicket(String parcel, int most) {
        byte[] bytes = new byte[16];
        random.nextBytes(bytes);
        String value = KeyForms.b64u(bytes);
        List<Ticket> own = tickets.computeIfAbsent(parcel, one -> new ArrayList<>());
        while (own.size() >= most) {
            own.removeFirst();
        }
        own.add(new Ticket(value.getBytes(StandardCharsets.US_ASCII), milliseconds.getAsLong() + TICKET.toMillis()));
        return value;
    }

    /** Before anybody waits for whoever asks. */
    public void refuseWithoutTicket(String id, String ticket) {
        refuseWhenOff();
        admit(id, ticket);
    }

    /** The parcel for which somebody has this ticket. Looks for both in any case. */
    private synchronized HeldParcel admit(String id, String value) {
        HeldParcel parcel = find(id);
        if (ticket(id, value) == null || parcel == null) {
            throw Refused.gone();
        }
        return parcel;
    }

    private Ticket ticket(String parcel, String value) {
        byte[] given = value == null ? new byte[0] : value.getBytes(StandardCharsets.US_ASCII);
        long now = milliseconds.getAsLong();
        List<Ticket> own = tickets.getOrDefault(parcel, List.of());
        Ticket found = null;
        for (Ticket ticket : own) {
            if (MessageDigest.isEqual(ticket.value, given) && now < ticket.until) {
                found = ticket;
            }
        }
        if (found != null) {
            own.remove(found);
            own.add(found);
        }
        return found;
    }

    /** What does not look like an id is looked for all the same, under one that nobody has. */
    private HeldParcel find(String id) {
        return held.find(wellFormed(id));
    }

    private static String wellFormed(String id) {
        return KeyForms.isId(id) ? id : "";
    }

    @Scheduled(fixedDelay = 60_000, initialDelay = 60_000)
    synchronized void tidy() {
        long now = milliseconds.getAsLong();
        for (Iterator<List<Ticket>> all = tickets.values().iterator(); all.hasNext();) {
            List<Ticket> own = all.next();
            own.removeIf(ticket -> now >= ticket.until);
            if (own.isEmpty()) {
                all.remove();
            }
        }
    }

    /* ---- Links to download ---- */

    public HeldParcel link(String id) {
        refuseWhenOff();
        return held.openLink(wellFormed(id));
    }

    /** Takes one of the downloads. Answers with the ticket for it. */
    public String download(String id) {
        refuseWhenOff();
        synchronized (this) { // Or somebody who is done in this moment ends the link before the ticket is there.
            return newTicket(held.takeDownload(wellFormed(id)).id(), TICKETS_OF_A_LINK);
        }
    }

    /** So many records, or as many as there are. They have to be closed. */
    public Records read(String id, String ticket, int from, int count) {
        refuseWhenOff();
        HeldParcel parcel = admit(id, ticket);
        if (!parcel.isLink()) {
            throw Refused.gone();
        }
        long length = parcel.offset(from + count) - parcel.offset(from);
        Ticket own;
        synchronized (this) {
            own = ticket(id, ticket);
            if (own == null || own.bytes + length > MOST_TIMES * parcel.heldBytes()) {
                throw Refused.gone();
            }
            own.bytes += length;
        }
        try {
            return held.read(new Device(parcel.username(), id, true), id, from, count);
        } catch (Refused refused) {
            synchronized (this) {
                own.bytes -= length; // Whoever has to wait for their turn has got nothing yet.
            }
            throw refused;
        }
    }

    /** Whoever has the ticket needs nothing more. The content of a link goes with the last one. */
    public void done(String id, String ticket) {
        refuseWhenOff();
        synchronized (this) {
            admit(id, ticket);
            List<Ticket> own = tickets.get(id);
            own.remove(ticket(id, ticket));
            if (own.isEmpty()) {
                tickets.remove(id);
                held.isDownloaded(id);
            }
        }
    }

    /* ---- Links to send files with ---- */

    public HeldInbox inbox(String id) {
        refuseWhenOff();
        return held.openInbox(wellFormed(id));
    }

    /** How much could still be sent through it now. */
    public long bytesLeft(HeldInbox inbox) {
        return held.bytesLeft(inbox);
    }

    /** Begins an upload. The same again gives another ticket and says how much is there. */
    public Upload upload(String inbox, String id, String note, long plainBytes) {
        refuseWhenOff();
        Announced announced = held.announceFromVisitor(wellFormed(inbox), id, note, plainBytes);
        return new Upload(newTicket(id, 1), announced);
    }

    /** How many records are there. Refuses what the next one would be refused for. */
    public int received(String inbox, String id, String ticket) {
        return held.received(visitorWhoSends(inbox, id, ticket), id);
    }

    /** Puts records behind those that are there, all of the body or nothing. */
    public int append(String inbox, String id, String ticket, int from, long length, InputStream body)
            throws CloseNowException {
        return held.append(visitorWhoSends(inbox, id, ticket), id, from, length, body);
    }

    /** From now on the visitor can only say this again. */
    public void ready(String inbox, String id, String ticket) {
        refuseWhenOff();
        held.ready(visitor(inbox, admit(id, ticket)), id);
    }

    public void delete(String inbox, String id, String ticket) {
        held.delete(visitorWhoSends(inbox, id, ticket), id);
        synchronized (this) {
            tickets.remove(id);
        }
    }

    private Device visitorWhoSends(String inbox, String id, String ticket) {
        refuseWhenOff();
        HeldParcel parcel = admit(id, ticket);
        Device visitor = visitor(inbox, parcel);
        if (!parcel.state().equals(HeldParcel.COMING)) {
            throw Refused.gone();
        }
        return visitor;
    }

    private static Device visitor(String inbox, HeldParcel parcel) {
        if (!parcel.isFromVisitor() || !parcel.sender().equals(inbox)) {
            throw Refused.gone();
        }
        return new Device(parcel.username(), inbox, true);
    }
}
