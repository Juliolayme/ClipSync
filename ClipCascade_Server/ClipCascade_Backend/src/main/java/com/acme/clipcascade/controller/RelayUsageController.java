package com.acme.clipcascade.controller;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.config.TrafficBudget;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.utils.ResponseEntityUtil;

/** For the administrator: how much of what devices send each other has gone through this server this month. */
@RestController
public class RelayUsageController {

    private final TrafficBudget trafficBudget;

    public RelayUsageController(TrafficBudget trafficBudget) {
        this.trafficBudget = trafficBudget;
    }

    @GetMapping("/admin/relay-usage")
    public ResponseEntity<?> relayUsage(@AuthenticationPrincipal UserPrincipal userPrincipal) {
        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(trafficBudget::month),
                "Forbidden");
    }
}
