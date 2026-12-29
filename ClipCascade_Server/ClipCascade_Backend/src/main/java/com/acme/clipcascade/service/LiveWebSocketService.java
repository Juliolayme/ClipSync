package com.acme.clipcascade.service;

import static org.springframework.web.socket.server.support.HttpSessionHandshakeInterceptor.HTTP_SESSION_ID_ATTR_NAME;

import java.io.IOException;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.BiConsumer;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.session.jdbc.JdbcIndexedSessionRepository;
import org.springframework.stereotype.Service;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.WebSocketHandler;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.handler.WebSocketHandlerDecorator;
import org.springframework.web.socket.server.support.HttpSessionHandshakeInterceptor;

/** Tracks local transports so ending a login also disconnects its live sockets. */
@Service
public class LiveWebSocketService {
    private static final Logger logger = LoggerFactory.getLogger(LiveWebSocketService.class);
    private final Map<String, WebSocketSession> sessions = new ConcurrentHashMap<>();
    // How to close the sockets that are not a device's clipboard connection.
    private final Map<String, BiConsumer<WebSocketSession, CloseStatus>> uncounted = new ConcurrentHashMap<>();
    private final JdbcIndexedSessionRepository persistentSessions;
    private final JdbcTemplate jdbc;

    public LiveWebSocketService(ObjectProvider<JdbcIndexedSessionRepository> repositories, JdbcTemplate jdbc) {
        this.persistentSessions = repositories.getIfAvailable();
        this.jdbc = jdbc;
    }

    /** Open connections of a user, without those that belong to the given login (the asking browser). */
    public long countOtherConnections(String username, String loginId) {
        return sessions.values().stream()
                .filter(session -> session.isOpen() && !uncounted.containsKey(session.getId())
                        && session.getPrincipal() != null
                        && username.equals(session.getPrincipal().getName())
                        && !loginId.equals(session.getAttributes().get(HTTP_SESSION_ID_ATTR_NAME)))
                .count();
    }

    /** Tomcat closes the sockets of a login that times out in memory. It does not know the ones in the database. */
    @Scheduled(fixedDelay = 60_000, initialDelay = 60_000)
    public void disconnectExpiredLogins() {
        // Taken before the query, so that a login made meanwhile is not mistaken for an expired one.
        List<WebSocketSession> open = List.copyOf(sessions.values());
        if (persistentSessions == null || open.isEmpty()) {
            return;
        }
        Set<String> valid = new HashSet<>(jdbc.queryForList(
                "SELECT SESSION_ID FROM SPRING_SESSION WHERE PRINCIPAL_NAME IS NOT NULL AND EXPIRY_TIME > ?",
                String.class, System.currentTimeMillis()));
        open.stream()
                .filter(session -> !(session.getAttributes().get(HTTP_SESSION_ID_ATTR_NAME) instanceof String loginId
                        && valid.contains(loginId)))
                .forEach(this::disconnect);
    }

    public HttpSessionHandshakeInterceptor sessionHandshakeInterceptor() {
        return new HttpSessionHandshakeInterceptor(List.of());
    }

    /**
     * For sockets that end with their login like the others but are not a device of their own.
     * The closer must not wait for a slow connection.
     */
    public WebSocketHandler decorateUncounted(WebSocketHandler handler,
            BiConsumer<WebSocketSession, CloseStatus> closer) {
        return new WebSocketHandlerDecorator(decorate(handler)) {
            @Override
            public void afterConnectionEstablished(WebSocketSession session) throws Exception {
                uncounted.put(session.getId(), closer);
                super.afterConnectionEstablished(session);
                if (!session.isOpen()) {
                    uncounted.remove(session.getId());
                }
            }

            @Override
            public void afterConnectionClosed(WebSocketSession session, CloseStatus status) throws Exception {
                super.afterConnectionClosed(session, status);
                uncounted.remove(session.getId());
            }
        };
    }

    public WebSocketHandler decorate(WebSocketHandler handler) {
        return new WebSocketHandlerDecorator(handler) {
            @Override
            public void afterConnectionEstablished(WebSocketSession session) throws Exception {
                sessions.put(session.getId(), session);
                try {
                    super.afterConnectionEstablished(session);
                    // Catch upgrades that passed HTTP authentication just before JDBC logout.
                    if (persistentSessions != null && session.isOpen()) {
                        String loginId = (String) session.getAttributes().get(HTTP_SESSION_ID_ATTR_NAME);
                        if (loginId == null || persistentSessions.findById(loginId) == null) {
                            disconnect(session);
                        }
                    }
                } catch (Exception ex) {
                    sessions.remove(session.getId(), session);
                    throw ex;
                } finally {
                    if (!session.isOpen()) {
                        sessions.remove(session.getId(), session);
                    }
                }
            }

            @Override
            public void afterConnectionClosed(WebSocketSession session, CloseStatus status) throws Exception {
                sessions.remove(session.getId(), session);
                super.afterConnectionClosed(session, status);
            }
        };
    }

    public void disconnectUser(String username) {
        sessions.values().stream()
                .filter(session -> session.getPrincipal() != null
                        && username.equals(session.getPrincipal().getName()))
                .forEach(this::disconnect);
    }

    public void disconnectLogin(String loginId) {
        sessions.values().stream()
                .filter(session -> loginId.equals(session.getAttributes().get(HTTP_SESSION_ID_ATTR_NAME)))
                .forEach(this::disconnect);
    }

    public void disconnectAll() {
        sessions.values().forEach(this::disconnect);
    }

    private void disconnect(WebSocketSession session) {
        CloseStatus revoked = new CloseStatus(1008, "Session revoked");
        BiConsumer<WebSocketSession, CloseStatus> closer = uncounted.get(session.getId());
        if (closer != null) {
            closer.accept(session, revoked);
            return;
        }
        try {
            session.close(revoked);
        } catch (IOException ex) {
            logger.warn("Could not close a revoked WebSocket connection", ex);
        }
    }
}
