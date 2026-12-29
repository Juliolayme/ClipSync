package com.acme.clipcascade.controller;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.FileShareWebSocketHandler;

/** Tells apps that this server can help them send files to each other, and how much it passes on itself. */
@RestController
public class FileShareController {

    public record FileSharing(int version, long relayLimitBytes) {
    }

    private final ClipCascadeProperties clipCascadeProperties;

    public FileShareController(ClipCascadeProperties clipCascadeProperties) {
        this.clipCascadeProperties = clipCascadeProperties;
    }

    @GetMapping("/file-sharing")
    public FileSharing fileSharing() {
        return new FileSharing(FileShareWebSocketHandler.VERSION, clipCascadeProperties.getFileRelayLimitInBytes());
    }
}
