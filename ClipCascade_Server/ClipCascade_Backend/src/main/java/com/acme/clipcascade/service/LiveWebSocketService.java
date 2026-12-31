package com.acme.clipcascade.service;

import static org.springframework.web.socket.server.support.HttpSessionHandshakeInterceptor.HTTP_SESSION_ID_ATTR_NAME;

import java.io.IOException;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.BiConsumer;
import java.util.stream.Collectors;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.security.core.session.SessionInformation;
import org.springframework.security.core.session.SessionRegistry;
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
    /** How a connection ends when its login does. */
    public static final CloseStatus REVOKED = new CloseStatus(1008, "Session revoked");

    private static final int REMEMBERED_LOGINS = 10_000;
    private static final Logger logger = LoggerFactory.getLogger(LiveWebSocketService.class);
    private final Map<String, WebSocketSession> sessions = new ConcurrentHashMap<>();
    // How to close the sockets that are not a device's clipboard connection.
    private final Map<String, BiConsumer<WebSocketSession, CloseStatus>> uncounted = new ConcurrentHashMap<>();
    // When a connection of a login ended last. In memory: after a restart the time of its last request has to do.
    private final Map<String, Long> lastConnected = Collections.synchronizedMap(new LinkedHashMap<>(16, 0.75f, true) {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, Long> eldest) {
            return size() > REMEMBERED_LOGINS;
        }
    });
    private final JdbcIndexedSessionRepository persistentSessions;
    private final ObjectProvider<SessionRegistry> sessionRegistry; // Only there once everything has started.
    private final JdbcTemplate jdbc;

    public LiveWebSocketService(ObjectProvider<JdbcIndexedSessionRepository> repositories,
            ObjectProvider<SessionRegistry> sessionRegistry, JdbcTemplate jdbc) {
        this.persistentSessions = repositories.getIfAvailable();
        this.sessionRegistry = sessionRegistry;
        this.jdbc = jdbc;
    }

    /** The logins of a user that have a connection of any kind right now, and whether one of these is for files. */
    public Map<String, Boolean> connectedLogins(String username) {
        return sessions.values().stream()
                .filter(session -> session.isOpen() && session.getPrincipal() != null
                        && username.equals(session.getPrincipal().getName()) && loginId(session) != null)
                .collect(Collectors.toMap(LiveWebSocketService::loginId, LiveWebSocketService::isForFiles, Boolean::logicalOr));
    }

    private static boolean isForFiles(WebSocketSession session) {
        return session.getUri() != null && session.getUri().getPath().endsWith("/filesharing");
    }

    /** When the last connection of this login ended, 0 when that is not known. */
    public long lastConnectedAt(String loginId) {
        return lastConnected.getOrDefault(loginId, 0L);
    }

    private static String loginId(WebSocketSession session) {
        return session.getAttributes().get(HTTP_SESSION_ID_ATTR_NAME) instanceof String loginId ? loginId : null;
    }

    private boolean isOver(String loginId) {
        if (loginId == null) {
            return true;
        }
        if (persistentSessions != null) {
            return persistentSessions.findById(loginId) == null;
        }
        SessionInformation login = sessionRegistry.getObject().getSessionInformation(loginId);
        return login == null || login.isExpired();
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
                    // Catch upgrades that passed HTTP authentication just before their login ended.
                    if (session.isOpen() && isOver(loginId(session))) {
                        disconnect(session);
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
                String loginId = loginId(session);
                if (loginId != null) {
                    lastConnected.put(loginId, System.currentTimeMillis());
                }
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
        disconnectLogins(Set.of(loginId));
    }

    public void disconnectLogins(Set<String> loginIds) {
        sessions.values().stream()
                .filter(session -> loginId(session) instanceof String loginId && loginIds.contains(loginId))
                .forEach(this::disconnect);
    }

    public void disconnectAll() {
        sessions.values().forEach(this::disconnect);
    }

    private void disconnect(WebSocketSession session) {
        BiConsumer<WebSocketSession, CloseStatus> closer = uncounted.get(session.getId());
        if (closer != null) {
            closer.accept(session, REVOKED);
            return;
        }
        try {
            session.close(REVOKED);
        } catch (IOException ex) {
            logger.warn("Could not close a revoked WebSocket connection", ex);
        }
    }
}
