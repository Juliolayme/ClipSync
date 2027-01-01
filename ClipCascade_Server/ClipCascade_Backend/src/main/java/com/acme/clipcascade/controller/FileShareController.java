package com.acme.clipcascade.controller;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.HeldLinks;

/** Tells apps that this server can help them send files to each other, and how much it passes on or keeps itself. */
@RestController
public class FileShareController {

    public record FileSharing(int version, long relayLimitBytes, Held held) {
    }

    /** What the server keeps for devices that are off, and whether it has links, see docs/v1/HELD.md, section 3. */
    public record Held(long accountBytes, long linkBytes, long inboxBytes, int hours, boolean links) {
    }

    private final ClipCascadeProperties clipCascadeProperties;
    private final HeldFiles heldFiles;
    private final HeldLinks heldLinks;

    public FileShareController(ClipCascadeProperties clipCascadeProperties, HeldFiles heldFiles, HeldLinks heldLinks) {
        this.clipCascadeProperties = clipCascadeProperties;
        this.heldFiles = heldFiles;
        this.heldLinks = heldLinks;
    }

    @GetMapping("/file-sharing")
    public FileSharing fileSharing() {
        return new FileSharing(FileShareWebSocketHandler.VERSION, clipCascadeProperties.getFileRelayLimitInBytes(),
                new Held(heldFiles.accountBytes(), heldFiles.linkBytes(), heldFiles.inboxBytes(), HeldFiles.HOURS,
                        heldLinks.isOn()));
    }
}
