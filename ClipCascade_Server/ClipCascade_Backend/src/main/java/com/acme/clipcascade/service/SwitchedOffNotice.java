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
    private final HeldFiles heldFiles;
    private final HeldLinks heldLinks;

    public SwitchedOffNotice(ClipCascadeProperties properties, DiscoveryService discoveryService, HeldFiles heldFiles,
            HeldLinks heldLinks) {
        this.properties = properties;
        this.discoveryService = discoveryService;
        this.heldFiles = heldFiles;
        this.heldLinks = heldLinks;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void say() {
        if (!properties.isShareEnabled()) {
            log.info("Share is off. To switch it on, start the server with start-server.bat, or set CC_SHARE_ENABLED=true and start it again.");
        }
        if (properties.getHeldFilesAccountLimitInBytes() == 0) { // A folder that cannot be written has a warning of its own.
            log.info("The server keeps no files for devices that are off, and there are no links, because CC_HELD_FILES_ACCOUNT_MiB, "
                    + "CC_HELD_FILES_TOTAL_GiB or CC_FILE_RELAY_DAILY_MiB is 0.");
        } else if (heldFiles.accountBytes() > 0 && !heldLinks.isOn()) {
            log.info("Links to download files and to send some are off. To switch them on, start the server with start-server.bat, "
                    + "or set CC_LINKS_ENABLED=true and start it again.");
        }
        // Behind a proxy it has to be off, so there is nothing to do.
        if (discoveryService.state() == DiscoveryService.State.OFF) {
            log.info("Apps cannot find this server by themselves, because that is off. For a server in your home network, "
                    + "start it with start-server.bat, or set CC_DISCOVERY_ENABLED=true and start it again.");
        }
    }
}
