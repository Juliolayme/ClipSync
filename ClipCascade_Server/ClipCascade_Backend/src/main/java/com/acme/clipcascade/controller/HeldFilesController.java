package com.acme.clipcascade.controller;

import java.io.IOException;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

import org.apache.coyote.CloseNowException;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestMethod;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.model.HeldInbox;
import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.HeldFiles.Announced;
import com.acme.clipcascade.service.HeldFiles.Device;
import com.acme.clipcascade.service.HeldLinks;
import com.acme.clipcascade.service.SignedInDevices;
import com.acme.clipcascade.utils.KeyForms;
import com.fasterxml.jackson.databind.JsonNode;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;

/** Files for a device that is switched off, and what a device does with links, see docs/v1/HELD.md, section 4. */
@RestController
@RequestMapping("/held")
public class HeldFilesController {

    private static final Pattern NUMBER = Pattern.compile("[0-9]{1,9}");
    private static final Pattern NOTE = Pattern.compile("[A-Za-z0-9_-]+");
    static final int LEAST_NOTE_BYTES = 29; // Nonce, tag, and something in between.
    private static final int MOST_NOTE_BYTES = 2_900;
    private static final Set<String> RESULTS = Set.of("saved", "unreadable", "damaged", "declined");
    private static final Set<Long> SECONDS_OF_A_LINK = Set.of(3_600L, 86_400L, 604_800L);
    private static final int MOST_DOWNLOADS = 100;

    private final HeldFiles held;
    private final HeldLinks links;

    public HeldFilesController(HeldFiles held, HeldLinks links) {
        this.held = held;
        this.links = links;
    }

    @PostMapping
    public ResponseEntity<Map<String, Object>> announce(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            HttpServletRequest request) {
        Device sender = device(user, login);
        JsonNode body = read(request);
        String id = body.path("id").textValue(); // Null for everything but a string.
        String note = body.path("note").textValue();
        long plainBytes = count(body.path("plainBytes"));
        if (!KeyForms.isId(id) || !isNote(note, LEAST_NOTE_BYTES) || plainBytes < 1) {
            throw Refused.form();
        }
        Announced announced = switch (body.path("kind").asText()) {
            case HeldParcel.DEVICE -> {
                String receiver = body.path("to").textValue();
                if (!KeyForms.isId(receiver)) {
                    throw Refused.form();
                }
                yield held.announce(sender, id, receiver, note, plainBytes);
            }
            case HeldParcel.LINK -> {
                long downloads = count(body.path("downloads"));
                if (downloads < 0 || downloads > MOST_DOWNLOADS) {
                    throw Refused.form();
                }
                int seconds = secondsOfALink(body);
                links.refuseWhenOff();
                yield held.announceLink(sender, id, note, plainBytes, seconds, (int) downloads);
            }
            default -> throw Refused.form();
        };
        return ResponseEntity.status(announced.isNew() ? HttpStatus.CREATED : HttpStatus.OK)
                .cacheControl(CacheControl.noStore())
                .body(Map.of("received", announced.received(), "records", announced.records()));
    }

    /** -1 for everything but a whole number from 0 on. */
    static long count(JsonNode number) {
        return number.isIntegralNumber() && number.canConvertToLong() ? Math.max(-1, number.longValue()) : -1;
    }

    static int secondsOfALink(JsonNode body) {
        long seconds = count(body.path("seconds"));
        if (!SECONDS_OF_A_LINK.contains(seconds)) {
            throw Refused.form();
        }
        return (int) seconds;
    }

    static boolean isNote(String text, int leastBytes) {
        // The last letter can hold more bits than are left. Then it is not what a device would write.
        return text != null && text.length() % 4 != 1 && NOTE.matcher(text).matches()
                && text.length() * 3 / 4 >= leastBytes && text.length() * 3 / 4 <= MOST_NOTE_BYTES
                && KeyForms.b64u(KeyForms.bytes(text)).equals(text);
    }

    @PutMapping(path = "/{id}/records/{number}", consumes = MediaType.APPLICATION_OCTET_STREAM_VALUE)
    public ResponseEntity<Map<String, Object>> append(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            @PathVariable String id, @PathVariable String number, HttpServletRequest request, HttpServletResponse response)
            throws IOException {
        Device sender = device(user, login);
        return appended(response, () -> held.append(sender, id(id), number(number), request.getContentLengthLong(),
                request.getInputStream()));
    }

    interface Appending {
        int run() throws IOException;
    }

    static ResponseEntity<Map<String, Object>> appended(HttpServletResponse response, Appending appending) throws IOException {
        try {
            return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(Map.of("received", appending.run()));
        } catch (CloseNowException e) {
            // Once an answer has begun, Tomcat cuts the connection. Before that it would still wait for the rest.
            response.setStatus(HttpStatus.REQUEST_TIMEOUT.value());
            response.flushBuffer();
            throw e;
        }
    }

    @PostMapping("/{id}/ready")
    public ResponseEntity<Void> ready(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            @PathVariable String id) {
        held.ready(device(user, login), id(id));
        return ResponseEntity.noContent().build();
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> delete(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            @PathVariable String id) {
        Device sender = device(user, login);
        if (KeyForms.isId(id)) {
            held.delete(sender, id);
        }
        return ResponseEntity.noContent().build();
    }

    @GetMapping
    public ResponseEntity<Map<String, Object>> list(@AuthenticationPrincipal UserPrincipal user, HttpSession login) {
        Device device = device(user, login);
        List<HeldInbox> inboxes = held.inboxes(user.getUsername());
        List<HeldParcel> parcels = held.parcels(user.getUsername());
        Map<String, Object> list = new HashMap<>(Map.of(
                "forMe", parcels.stream().filter(parcel -> device.id().equals(parcel.receiver())
                        && parcel.state().equals(HeldParcel.READY)).map(this::row).toList(),
                "mine", parcels.stream().filter(parcel -> parcel.isLink() || !parcel.isFromVisitor()
                        && parcel.sender().equals(device.id())).map(this::ownRow).toList(),
                "inboxes", inboxes.stream().map(inbox -> inboxRow(inbox, device, parcels)).toList(),
                "usedBytes", HeldFiles.usedBytes(parcels),
                "accountBytes", held.accountBytes()));
        String usedUp = held.usedUp(user.getUsername(), HeldParcel.RECORD_BYTES);
        if (usedUp != null) {
            list.put("usedUp", usedUp);
        }
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(list);
    }

    private Map<String, Object> row(HeldParcel parcel) {
        Map<String, Object> row = new HashMap<>(Map.of("id", parcel.id(), "kind", parcel.kind(), "note", parcel.note(),
                "plainBytes", parcel.plainBytes(), "secondsLeft", held.secondsLeft(parcel)));
        if (parcel.isFromVisitor()) {
            row.put("inbox", parcel.sender());
        }
        return row;
    }

    private Map<String, Object> ownRow(HeldParcel parcel) {
        Map<String, Object> row = row(parcel);
        row.put("received", parcel.received());
        row.put("state", parcel.state());
        if (!parcel.isLink()) {
            row.put("to", parcel.receiver());
        } else {
            row.put("downloads", parcel.downloads());
            if (parcel.downloads() > 0) {
                row.put("downloadsLeft", parcel.downloads() - parcel.taken());
            }
        }
        return row;
    }

    private Map<String, Object> inboxRow(HeldInbox inbox, Device device, List<HeldParcel> parcels) {
        return Map.of("id", inbox.id(), "mine", inbox.device().equals(device.id()), "secondsLeft", held.secondsLeft(inbox),
                "mostBytes", inbox.mostBytes(), "usedBytes", Math.min(inbox.mostBytes(), HeldFiles.usedBytes(inbox, parcels)),
                "waiting", parcels.stream().filter(parcel -> parcel.state().equals(HeldParcel.READY)
                        && HeldFiles.isIn(inbox, parcel)).count());
    }

    @GetMapping("/{id}/records/{number}")
    public void read(@AuthenticationPrincipal UserPrincipal user, HttpSession login, @PathVariable String id,
            @PathVariable String number, @RequestParam(defaultValue = "1") String count, HttpServletResponse response)
            throws IOException {
        Device receiver = device(user, login);
        try (HeldFiles.Records found = held.read(receiver, id(id), number(number), numberOfRecords(count))) {
            send(found, response);
        }
    }

    /** Spring would fetch everything for this and send nothing. */
    @RequestMapping(path = "/{id}/records/{number}", method = RequestMethod.HEAD)
    public ResponseEntity<Void> onlyTheHead() {
        return ResponseEntity.status(HttpStatus.METHOD_NOT_ALLOWED).allow(HttpMethod.GET, HttpMethod.PUT).build();
    }

    static int numberOfRecords(String count) {
        int records = number(count);
        if (records < 1 || records > HeldFiles.MOST_RECORDS_AT_ONCE) {
            throw Refused.form();
        }
        return records;
    }

    static void send(HeldFiles.Records found, HttpServletResponse response) throws IOException {
        response.setContentType(MediaType.APPLICATION_OCTET_STREAM_VALUE);
        response.setContentLengthLong(found.length());
        response.setHeader(HttpHeaders.CONTENT_DISPOSITION, "attachment");
        response.setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
        found.sendTo(response.getOutputStream()); // Spring Security adds nosniff.
    }

    @PostMapping("/{id}/taken")
    public ResponseEntity<Void> taken(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            @PathVariable String id, HttpServletRequest request) {
        Device receiver = device(user, login);
        String result = read(request).path("result").asText();
        if (!RESULTS.contains(result)) {
            throw Refused.form();
        }
        held.taken(receiver, id(id), result);
        return ResponseEntity.noContent().build();
    }

    /* ---- */

    private Device device(UserPrincipal user, HttpSession login) {
        if (held.accountBytes() == 0) {
            throw Refused.off();
        }
        return new Device(user.getUsername(), SignedInDevices.idOf(login.getId()));
    }

    private static String id(String text) {
        if (!KeyForms.isId(text)) {
            throw Refused.gone();
        }
        return text;
    }

    static int number(String text) {
        if (!NUMBER.matcher(text).matches()) {
            throw Refused.form();
        }
        return Integer.parseInt(text);
    }

    static JsonNode read(HttpServletRequest request) {
        try {
            return SmallBody.read(request);
        } catch (IOException e) {
            throw Refused.form();
        }
    }
}
