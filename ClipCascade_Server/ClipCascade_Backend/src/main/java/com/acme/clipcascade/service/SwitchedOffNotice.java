package com.acme.clipcascade.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;

import com.acme.clipcascade.config.ClipCascadeProperties;

/**
 * Says once at the start which of the parts that are off by default stay off, and how to switch them on. Somebody who
 * starts the jar without start-server.bat would otherwise look for them in the apps. The page of the administrator
 * says the same, see advance.html.
 */
@Component
public class SwitchedOffNotice {

    private static final Logger log = LoggerFactory.getLogger(SwitchedOffNotice.class);

    private final ClipCascadeProperties properties;
    private final DiscoveryService discoveryService;

    public SwitchedOffNotice(ClipCascadeProperties properties, DiscoveryService discoveryService) {
        this.properties = properties;
        this.discoveryService = discoveryService;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void say() {
        if (!properties.isShareEnabled()) {
            log.info("Share is off. To switch it on, start the server with start-server.bat, or set CC_SHARE_ENABLED=true and start it again.");
        }
        // Behind a proxy it has to be off, so there is nothing to do.
        if (discoveryService.state() == DiscoveryService.State.OFF) {
            log.info("Apps cannot find this server by themselves, because that is off. For a server in your home network, "
                    + "start it with start-server.bat, or set CC_DISCOVERY_ENABLED=true and start it again.");
        }
    }
}
