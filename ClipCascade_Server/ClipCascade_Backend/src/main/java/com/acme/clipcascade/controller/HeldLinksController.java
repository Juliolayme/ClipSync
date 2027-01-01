package com.acme.clipcascade.controller;

import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

import org.springframework.http.CacheControl;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestMethod;
import org.springframework.web.bind.annotation.RequestParam;

import com.acme.clipcascade.model.HeldInbox;
import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.HeldLinks;
import com.acme.clipcascade.utils.IpAddressResolver;
import com.acme.clipcascade.utils.KeyForms;
import com.fasterxml.jackson.databind.JsonNode;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

/**
 * The two pages for people without an account, and what these pages ask, see docs/v1/HELD.md, section 6. HeldLinksFilter
 * has let the request through, so it comes from one of our own pages or from no page at all.
 */
@Controller
public class HeldLinksController {

    private static final String TICKET = "X-Ticket";
    private static final int LEAST_NOTE_BYTES = 65 + HeldFilesController.LEAST_NOTE_BYTES; // With the key of the visitor.

    private final HeldFiles held;
    private final HeldLinks links;
    private final IpAddressResolver ipAddressResolver;

    public HeldLinksController(HeldFiles held, HeldLinks links, IpAddressResolver ipAddressResolver) {
        this.held = held;
        this.links = links;
        this.ipAddressResolver = ipAddressResolver;
    }

    /** The pages read what follows the # in their address. It never reaches the server. */
    @GetMapping("/get")
    public String get(Model model) {
        model.addAttribute("linksEnabled", links.isOn());
        return "get"; // get.html
    }

    @GetMapping("/give")
    public String give(Model model) {
        model.addAttribute("linksEnabled", links.isOn());
        return "give"; // give.html
    }

    /* ---- To download ---- */

    @GetMapping("/open/links/{id}")
    public ResponseEntity<Map<String, Object>> link(@PathVariable String id) {
        HeldParcel parcel = links.link(id);
        return answer(Map.of("note", parcel.note(), "plainBytes", parcel.plainBytes(), "secondsLeft", held.secondsLeft(parcel)),
                held.usedUpForVisitors(parcel.username(), parcel.heldBytes()));
    }

    @PostMapping("/open/links/{id}/downloads")
    public ResponseEntity<Map<String, Object>> download(@PathVariable String id, HttpServletRequest request) {
        links.begins(ipAddressResolver.limitKey(request));
        return answer(Map.of("ticket", links.download(id)), null);
    }

    @GetMapping("/open/links/{id}/records/{number}")
    public void read(@PathVariable String id, @PathVariable String number, @RequestParam(defaultValue = "1") String count,
            @RequestHeader(name = TICKET, required = false) String ticket, HttpServletRequest request,
            HttpServletResponse response) throws IOException {
        int from = HeldFilesController.number(number);
        int records = HeldFilesController.numberOfRecords(count);
        links.refuseWithoutTicket(id, ticket);
        try (HeldLinks.Place place = links.enter(ipAddressResolver.limitKey(request));
                HeldFiles.Records found = links.read(id, ticket, from, records)) {
            HeldFilesController.send(found, response);
        }
    }

    /** Spring would fetch everything for this and send nothing. */
    @RequestMapping(path = "/open/links/{id}/records/{number}", method = RequestMethod.HEAD)
    public ResponseEntity<Void> onlyTheHead() {
        return ResponseEntity.status(HttpStatus.METHOD_NOT_ALLOWED).allow(HttpMethod.GET).build();
    }

    @DeleteMapping("/open/links/{id}/downloads")
    public ResponseEntity<Void> done(@PathVariable String id, @RequestHeader(name = TICKET, required = false) String ticket) {
        links.done(id, ticket);
        return ResponseEntity.noContent().build();
    }

    /* ---- To send ---- */

    @GetMapping("/open/inboxes/{id}")
    public ResponseEntity<Map<String, Object>> inbox(@PathVariable String id) {
        HeldInbox inbox = links.inbox(id);
        return answer(Map.of("secondsLeft", held.secondsLeft(inbox), "bytesLeft", links.bytesLeft(inbox)),
                held.usedUpForVisitors(inbox.username(), HeldParcel.RECORD_BYTES));
    }

    @PostMapping("/open/inboxes/{inbox}/parcels")
    public ResponseEntity<Map<String, Object>> upload(@PathVariable String inbox, HttpServletRequest request) {
        String address = ipAddressResolver.limitKey(request);
        links.begins(address);
        links.inbox(inbox); // Nobody else is worth waiting for.
        try (HeldLinks.Place place = links.enter(address)) {
            JsonNode body = HeldFilesController.read(request);
            String id = body.path("id").textValue();
            String note = body.path("note").textValue();
            long plainBytes = HeldFilesController.count(body.path("plainBytes"));
            if (!KeyForms.isId(id) || !HeldFilesController.isNote(note, LEAST_NOTE_BYTES) || plainBytes < 1) {
                throw Refused.form();
            }
            HeldLinks.Upload upload = links.upload(inbox, id, note, plainBytes);
            return answer(Map.of("ticket", upload.ticket(), "received", upload.announced().received(), "records",
                    upload.announced().records()), null);
        }
    }

    @GetMapping("/open/inboxes/{inbox}/parcels/{id}")
    public ResponseEntity<Map<String, Object>> received(@PathVariable String inbox, @PathVariable String id,
            @RequestHeader(name = TICKET, required = false) String ticket) {
        return answer(Map.of("received", links.received(inbox, id, ticket)), null);
    }

    @PutMapping(path = "/open/inboxes/{inbox}/parcels/{id}/records/{number}", consumes = MediaType.APPLICATION_OCTET_STREAM_VALUE)
    public ResponseEntity<Map<String, Object>> append(@PathVariable String inbox, @PathVariable String id,
            @PathVariable String number, @RequestHeader(name = TICKET, required = false) String ticket,
            HttpServletRequest request, HttpServletResponse response) throws IOException {
        int from = HeldFilesController.number(number);
        links.refuseWithoutTicket(id, ticket);
        try (HeldLinks.Place place = links.enter(ipAddressResolver.limitKey(request))) {
            return HeldFilesController.appended(response, () -> links.append(inbox, id, ticket, from,
                    request.getContentLengthLong(), request.getInputStream()));
        }
    }

    @PostMapping("/open/inboxes/{inbox}/parcels/{id}/ready")
    public ResponseEntity<Void> ready(@PathVariable String inbox, @PathVariable String id,
            @RequestHeader(name = TICKET, required = false) String ticket) {
        links.ready(inbox, id, ticket);
        return ResponseEntity.noContent().build();
    }

    @DeleteMapping("/open/inboxes/{inbox}/parcels/{id}")
    public ResponseEntity<Void> delete(@PathVariable String inbox, @PathVariable String id,
            @RequestHeader(name = TICKET, required = false) String ticket) {
        links.delete(inbox, id, ticket);
        return ResponseEntity.noContent().build();
    }

    /** usedUp: when the traffic that this needs is there again, null when it is there now. */
    private static ResponseEntity<Map<String, Object>> answer(Map<String, Object> values, String usedUp) {
        Map<String, Object> body = new HashMap<>(values);
        if (usedUp != null) {
            body.put("usedUp", usedUp);
        }
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(body);
    }
}
