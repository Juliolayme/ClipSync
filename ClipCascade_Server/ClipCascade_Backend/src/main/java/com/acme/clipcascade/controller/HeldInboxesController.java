package com.acme.clipcascade.controller;

import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.HeldFiles.Device;
import com.acme.clipcascade.service.HeldLinks;
import com.acme.clipcascade.service.SignedInDevices;
import com.acme.clipcascade.utils.KeyForms;
import com.fasterxml.jackson.databind.JsonNode;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;

/**
 * Links with which other people can send files to one device, for the account that they belong to, see
 * docs/v1/HELD.md, section 6. GET /held has what is there.
 */
@RestController
@RequestMapping("/inboxes")
public class HeldInboxesController {

    private final HeldFiles held;
    private final HeldLinks links;

    public HeldInboxesController(HeldFiles held, HeldLinks links) {
        this.held = held;
        this.links = links;
    }

    @PostMapping
    public ResponseEntity<Void> make(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            HttpServletRequest request) {
        links.refuseWhenOff();
        JsonNode body = HeldFilesController.read(request);
        String id = body.path("id").textValue();
        long mostBytes = HeldFilesController.count(body.path("mostBytes"));
        if (!KeyForms.isId(id) || mostBytes < 1) {
            throw Refused.form();
        }
        boolean isNew = held.makeInbox(device(user, login), id, HeldFilesController.secondsOfALink(body), mostBytes);
        return ResponseEntity.status(isNew ? HttpStatus.CREATED : HttpStatus.OK).cacheControl(CacheControl.noStore()).build();
    }

    /** Also when links have been switched off meanwhile. */
    @DeleteMapping("/{id}")
    public ResponseEntity<Void> delete(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            @PathVariable String id) {
        if (KeyForms.isId(id)) {
            held.deleteInbox(device(user, login), id);
        }
        return ResponseEntity.noContent().build();
    }

    private static Device device(UserPrincipal user, HttpSession login) {
        return new Device(user.getUsername(), SignedInDevices.idOf(login.getId()));
    }
}
