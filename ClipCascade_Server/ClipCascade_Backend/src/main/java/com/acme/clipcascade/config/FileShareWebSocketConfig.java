package com.acme.clipcascade.config;

import org.springframework.context.annotation.Configuration;
import org.springframework.lang.NonNull;
import org.springframework.web.socket.config.annotation.EnableWebSocket;
import org.springframework.web.socket.config.annotation.WebSocketConfigurer;
import org.springframework.web.socket.config.annotation.WebSocketHandlerRegistry;

import com.acme.clipcascade.service.LiveWebSocketService;

/** Sending files works the same in both server modes. */
@Configuration
@EnableWebSocket
public class FileShareWebSocketConfig implements WebSocketConfigurer {

    private final FileShareWebSocketHandler fileShareWebSocketHandler;
    private final ClipCascadeProperties clipCascadeProperties;
    private final LiveWebSocketService liveWebSockets;

    public FileShareWebSocketConfig(
            FileShareWebSocketHandler fileShareWebSocketHandler,
            ClipCascadeProperties clipCascadeProperties,
            LiveWebSocketService liveWebSockets) {

        this.fileShareWebSocketHandler = fileShareWebSocketHandler;
        this.clipCascadeProperties = clipCascadeProperties;
        this.liveWebSockets = liveWebSockets;
    }

    @Override
    public void registerWebSocketHandlers(@NonNull WebSocketHandlerRegistry registry) {
        registry.addHandler(
                liveWebSockets.decorateUncounted(fileShareWebSocketHandler, fileShareWebSocketHandler::close),
                "/filesharing")
                .addInterceptors(liveWebSockets.sessionHandshakeInterceptor())
                .setAllowedOrigins(clipCascadeProperties.getAllowedOrigins());
    }
}
