package com.acme.clipcascade.controller;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.service.HeldFiles;

/** Tells apps that this server can help them send files to each other, and how much it passes on or keeps itself. */
@RestController
public class FileShareController {

    public record FileSharing(int version, long relayLimitBytes, Held held) {
    }

    /** What the server keeps for devices that are off, see docs/v1/HELD.md, section 3. */
    public record Held(long accountBytes, int hours, boolean links) {
    }

    private final ClipCascadeProperties clipCascadeProperties;
    private final HeldFiles heldFiles;

    public FileShareController(ClipCascadeProperties clipCascadeProperties, HeldFiles heldFiles) {
        this.clipCascadeProperties = clipCascadeProperties;
        this.heldFiles = heldFiles;
    }

    @GetMapping("/file-sharing")
    public FileSharing fileSharing() {
        return new FileSharing(FileShareWebSocketHandler.VERSION, clipCascadeProperties.getFileRelayLimitInBytes(),
                new Held(heldFiles.accountBytes(), HeldFiles.HOURS, false));
    }
}
