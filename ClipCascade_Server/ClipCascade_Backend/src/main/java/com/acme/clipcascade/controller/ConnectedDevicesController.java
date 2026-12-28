package com.acme.clipcascade.controller;

import java.util.Map;

import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.LiveWebSocketService;

import jakarta.servlet.http.HttpSession;

/** Lets the dashboard show how many devices are connected without connecting as one itself. */
@RestController
public class ConnectedDevicesController {

    private final LiveWebSocketService liveWebSockets;

    public ConnectedDevicesController(LiveWebSocketService liveWebSockets) {
        this.liveWebSockets = liveWebSockets;
    }

    /** Only a number, and only for the signed-in user. Connections of the asking browser are left out. */
    @GetMapping("/connected-devices")
    public ResponseEntity<Map<String, Long>> connectedDevices(
            @AuthenticationPrincipal UserPrincipal user, HttpSession login) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(Map.of("count", liveWebSockets.countOtherConnections(user.getUsername(), login.getId())));
    }
}
