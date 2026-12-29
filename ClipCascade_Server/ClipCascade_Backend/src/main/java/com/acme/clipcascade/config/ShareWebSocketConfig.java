package com.acme.clipcascade.config;

import org.springframework.context.annotation.Configuration;
import org.springframework.lang.NonNull;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.WebSocketHandler;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.config.annotation.EnableWebSocket;
import org.springframework.web.socket.config.annotation.WebSocketConfigurer;
import org.springframework.web.socket.config.annotation.WebSocketHandlerRegistry;

import com.acme.clipcascade.service.LiveWebSocketService;

/** The WebSocket of the Share page, the same in both server modes. It only exists when the page is switched on. */
@Configuration
@EnableWebSocket
public class ShareWebSocketConfig implements WebSocketConfigurer {

    private final ShareWebSocketHandler shareWebSocketHandler;
    private final ShareHandshake shareHandshake;
    private final LiveWebSocketService liveWebSockets;
    private final ClipCascadeProperties clipCascadeProperties;

    ShareWebSocketConfig(ShareWebSocketHandler shareWebSocketHandler, ShareHandshake shareHandshake,
            LiveWebSocketService liveWebSockets, ClipCascadeProperties clipCascadeProperties) {
        this.shareWebSocketHandler = shareWebSocketHandler;
        this.shareHandshake = shareHandshake;
        this.liveWebSockets = liveWebSockets;
        this.clipCascadeProperties = clipCascadeProperties;
    }

    @Override
    public void registerWebSocketHandlers(@NonNull WebSocketHandlerRegistry registry) {
        if (!clipCascadeProperties.isShareEnabled()) {
            return;
        }
        registry.addHandler(new ByLogin(shareWebSocketHandler,
                liveWebSockets.decorateUncounted(shareWebSocketHandler, shareWebSocketHandler::close)), "/sharing")
                .addInterceptors(liveWebSockets.sessionHandshakeInterceptor(), shareHandshake)
                // ShareHandshake has checked it already, more strictly than the setting for the other sockets.
                .setAllowedOrigins("*");
    }

    /** The socket of someone who is signed in ends with that login. A guest has none that could end. */
    private record ByLogin(WebSocketHandler guests, WebSocketHandler signedIn) implements WebSocketHandler {

        private WebSocketHandler of(WebSocketSession session) {
            return ShareHandshake.username(session) == null ? guests : signedIn;
        }

        @Override
        public void afterConnectionEstablished(@NonNull WebSocketSession session) throws Exception {
            of(session).afterConnectionEstablished(session);
        }

        @Override
        public void handleMessage(@NonNull WebSocketSession session, @NonNull WebSocketMessage<?> message)
                throws Exception {
            of(session).handleMessage(session, message);
        }

        @Override
        public void handleTransportError(@NonNull WebSocketSession session, @NonNull Throwable error)
                throws Exception {
            of(session).handleTransportError(session, error);
        }

        @Override
        public void afterConnectionClosed(@NonNull WebSocketSession session, @NonNull CloseStatus status)
                throws Exception {
            of(session).afterConnectionClosed(session, status);
        }

        @Override
        public boolean supportsPartialMessages() {
            return guests.supportsPartialMessages();
        }
    }
}
