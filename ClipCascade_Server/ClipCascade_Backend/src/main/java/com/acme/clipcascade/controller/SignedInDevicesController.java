package com.acme.clipcascade.controller;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.SessionService;
import com.acme.clipcascade.service.SignedInDevices;
import com.acme.clipcascade.service.SignedInDevices.Device;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;

/** The devices that are signed in to one's own account, and signing them out, see docs/v1/DEVICES_PROPOSAL.md. */
@RestController
@RequestMapping("/my-devices")
public class SignedInDevicesController {

    private final SignedInDevices signedInDevices;
    private final SessionService sessionService;

    public SignedInDevicesController(SignedInDevices signedInDevices, SessionService sessionService) {
        this.signedInDevices = signedInDevices;
        this.sessionService = sessionService;
    }

    @GetMapping
    public ResponseEntity<Map<String, Object>> list(@AuthenticationPrincipal UserPrincipal user,
            HttpServletRequest request) {
        signedInDevices.describeIfUnknown(request);
        List<Map<String, Object>> devices = signedInDevices.list(user.getUsername(), request.getSession()).stream()
                .map(SignedInDevicesController::row).toList();
        // With the time here, so that a device whose clock is wrong can still say how long ago something was.
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(Map.of("version", 1, "now", System.currentTimeMillis(), "devices", devices));
    }

    private static Map<String, Object> row(Device device) {
        Map<String, Object> row = new HashMap<>(device.description().toMap());
        row.put("id", device.id());
        row.put("signedInAt", device.signedInAt());
        row.put("lastUsedAt", device.lastUsedAt());
        row.put("connected", device.connected());
        row.put("current", device.current());
        if (device.takesHeldFiles()) {
            row.put("held", true);
        }
        return row;
    }

    /** 404 for a device that is signed out already, that is not one's own, or that never was. */
    @DeleteMapping("/{id}")
    public ResponseEntity<Void> signOut(@PathVariable String id, @AuthenticationPrincipal UserPrincipal user,
            HttpSession login) {
        Set<String> found = signedInDevices.list(user.getUsername(), login).stream()
                .filter(device -> device.id().equals(id)).map(Device::loginId).collect(Collectors.toSet());
        if (found.isEmpty()) {
            return ResponseEntity.notFound().build();
        }
        sessionService.endLogins(user.getUsername(), found);
        return ResponseEntity.noContent().build();
    }

    /** All but the one that asks. */
    @DeleteMapping
    public ResponseEntity<Void> signOutOthers(@AuthenticationPrincipal UserPrincipal user, HttpSession login) {
        sessionService.endLogins(user.getUsername(), signedInDevices.list(user.getUsername(), login).stream()
                .filter(device -> !device.current()).map(Device::loginId).collect(Collectors.toSet()));
        return ResponseEntity.noContent().build();
    }
}
