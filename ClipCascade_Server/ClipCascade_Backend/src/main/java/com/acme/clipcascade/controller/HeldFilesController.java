package com.acme.clipcascade.controller;

import java.io.IOException;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

import org.apache.catalina.connector.ClientAbortException;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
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
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.HeldFiles.Announced;
import com.acme.clipcascade.service.HeldFiles.Device;
import com.acme.clipcascade.service.SignedInDevices;
import com.acme.clipcascade.utils.KeyForms;
import com.fasterxml.jackson.databind.JsonNode;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;

/** Files for a device that is switched off, see docs/v1/HELD.md, section 4. */
@RestController
@RequestMapping("/held")
public class HeldFilesController {

    private static final Pattern NUMBER = Pattern.compile("[0-9]{1,9}");
    private static final Pattern NOTE = Pattern.compile("[A-Za-z0-9_-]+");
    private static final int LEAST_NOTE_BYTES = 29; // Nonce, tag, and something in between.
    private static final int MOST_NOTE_BYTES = 2_900;
    private static final Set<String> RESULTS = Set.of("saved", "unreadable", "damaged", "declined");

    private final HeldFiles held;

    public HeldFilesController(HeldFiles held) {
        this.held = held;
    }

    @PostMapping
    public ResponseEntity<Map<String, Object>> announce(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            HttpServletRequest request) {
        Device sender = device(user, login);
        JsonNode body = read(request);
        String id = body.path("id").textValue(); // Null for everything but a string.
        String receiver = body.path("to").textValue();
        String note = body.path("note").textValue();
        JsonNode plainBytes = body.path("plainBytes");
        if (!KeyForms.isId(id) || !HeldParcel.DEVICE.equals(body.path("kind").textValue()) || !KeyForms.isId(receiver)
                || !isNote(note) || !plainBytes.isIntegralNumber() || !plainBytes.canConvertToLong()
                || plainBytes.longValue() < 1) {
            throw Refused.form();
        }
        Announced announced = held.announce(sender, id, receiver, note, plainBytes.longValue());
        return ResponseEntity.status(announced.isNew() ? HttpStatus.CREATED : HttpStatus.OK)
                .cacheControl(CacheControl.noStore())
                .body(Map.of("received", announced.received(), "records", announced.records()));
    }

    private static boolean isNote(String text) {
        // The last letter can hold more bits than are left. Then it is not what a device would write.
        return text != null && text.length() % 4 != 1 && NOTE.matcher(text).matches()
                && text.length() * 3 / 4 >= LEAST_NOTE_BYTES && text.length() * 3 / 4 <= MOST_NOTE_BYTES
                && KeyForms.b64u(KeyForms.bytes(text)).equals(text);
    }

    @PutMapping(path = "/{id}/records/{number}", consumes = MediaType.APPLICATION_OCTET_STREAM_VALUE)
    public ResponseEntity<Map<String, Object>> append(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            @PathVariable String id, @PathVariable String number, HttpServletRequest request, HttpServletResponse response)
            throws IOException {
        try {
            int received = held.append(device(user, login), id(id), number(number), request.getContentLengthLong(),
                    request.getInputStream());
            return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(Map.of("received", received));
        } catch (ClientAbortException e) {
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
        List<HeldParcel> parcels = held.parcels(user.getUsername());
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(Map.of(
                "forMe", parcels.stream().filter(parcel -> parcel.receiver().equals(device.id())
                        && parcel.state().equals(HeldParcel.READY)).map(this::row).toList(),
                "mine", parcels.stream().filter(parcel -> parcel.sender().equals(device.id())).map(this::ownRow).toList(),
                "inboxes", List.of(),
                "usedBytes", HeldFiles.usedBytes(parcels),
                "accountBytes", held.accountBytes()));
    }

    private Map<String, Object> row(HeldParcel parcel) {
        return Map.of("id", parcel.id(), "kind", parcel.kind(), "note", parcel.note(), "plainBytes", parcel.plainBytes(),
                "secondsLeft", held.secondsLeft(parcel));
    }

    private Map<String, Object> ownRow(HeldParcel parcel) {
        Map<String, Object> row = new HashMap<>(row(parcel));
        row.put("to", parcel.receiver());
        row.put("received", parcel.received());
        row.put("state", parcel.state());
        return row;
    }

    @GetMapping("/{id}/records/{number}")
    public void read(@AuthenticationPrincipal UserPrincipal user, HttpSession login, @PathVariable String id,
            @PathVariable String number, @RequestParam(defaultValue = "1") String count, HttpServletResponse response)
            throws IOException {
        Device receiver = device(user, login);
        int records = number(count);
        if (records < 1 || records > HeldFiles.MOST_RECORDS_AT_ONCE) {
            throw Refused.form();
        }
        try (HeldFiles.Records found = held.read(receiver, id(id), number(number), records)) {
            response.setContentType(MediaType.APPLICATION_OCTET_STREAM_VALUE);
            response.setContentLengthLong(found.length());
            response.setHeader(HttpHeaders.CONTENT_DISPOSITION, "attachment");
            response.setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
            found.sendTo(response.getOutputStream()); // Spring Security adds nosniff.
        }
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

    private static int number(String text) {
        if (!NUMBER.matcher(text).matches()) {
            throw Refused.form();
        }
        return Integer.parseInt(text);
    }

    private static JsonNode read(HttpServletRequest request) {
        try {
            return SmallBody.read(request);
        } catch (IOException e) {
            throw Refused.form();
        }
    }
}
