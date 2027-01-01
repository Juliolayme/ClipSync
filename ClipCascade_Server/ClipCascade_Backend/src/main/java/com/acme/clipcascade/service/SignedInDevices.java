package com.acme.clipcascade.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.Collection;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.stream.Collectors;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.context.event.EventListener;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.core.session.SessionInformation;
import org.springframework.security.core.session.SessionRegistry;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.web.session.HttpSessionDestroyedEvent;
import org.springframework.security.web.session.HttpSessionIdChangedEvent;
import org.springframework.session.Session;
import org.springframework.session.SessionRepository;
import org.springframework.session.jdbc.JdbcIndexedSessionRepository;
import org.springframework.stereotype.Service;

import com.acme.clipcascade.model.DeviceDescription;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;

/** Which devices of a user are signed in: one for each login, wherever the server keeps its sessions. */
@Service
public class SignedInDevices {

    // Apart from the description, of which older servers know every part. "yes" or not there.
    private static final String TAKES_HELD_FILES = "clipcascade.held";

    private static final Logger logger = LoggerFactory.getLogger(SignedInDevices.class);

    /** One login. Its own id must never leave the server, because whoever has it is signed in. */
    public record Device(String loginId, DeviceDescription description, long signedInAt, long lastUsedAt,
            boolean connected, boolean current, boolean takesHeldFiles) {

        public String id() {
            return idOf(loginId);
        }

        @Override
        public String toString() {
            return "Device[" + id() + "]";
        }
    }

    private final SessionRegistry sessionRegistry;
    private final LiveWebSocketService liveWebSockets;
    private final JdbcIndexedSessionRepository persistentSessions;
    private final JdbcTemplate jdbc;
    // The sessions of logins, when they are not in the database. By their own id.
    private final Map<String, HttpSession> sessionsInMemory = new ConcurrentHashMap<>();

    public SignedInDevices(SessionRegistry sessionRegistry, LiveWebSocketService liveWebSockets,
            ObjectProvider<JdbcIndexedSessionRepository> repositories, JdbcTemplate jdbc) {
        this.sessionRegistry = sessionRegistry;
        this.liveWebSockets = liveWebSockets;
        this.persistentSessions = repositories.getIfAvailable();
        this.jdbc = jdbc;
    }

    /**
     * What other places call the device with this login. It stays the same until the device signs in again,
     * needs no place of its own, and leads nowhere: a login id is random, 122 bits or more, so it cannot be
     * found from this.
     */
    public static String idOf(String loginId) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(("clipcascade signed-in device v1\n" + loginId).getBytes(StandardCharsets.UTF_8));
            return Base64.getUrlEncoder().withoutPadding().encodeToString(Arrays.copyOf(digest, 16));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    /* ---- What is known about them ---- */

    /** Somebody has just signed in with this request. */
    public void signedIn(HttpServletRequest request) {
        describe(request.getSession(),
                DeviceDescription.fromUserAgent(request.getHeader("User-Agent"), System.currentTimeMillis()));
    }

    /** The same for a phone that was let in with a code and has said its name. */
    public void signedIn(HttpServletRequest request, String name, String kind) {
        describe(request.getSession(),
                new DeviceDescription(System.currentTimeMillis(), "", "", "").introduced(name, kind));
    }

    private void describe(HttpSession login, DeviceDescription description) {
        login.setAttribute(DeviceDescription.SESSION_ATTRIBUTE, description.write());
        if (persistentSessions == null) {
            sessionsInMemory.put(login.getId(), login);
        }
    }

    /** A login from before this list is described when it is first seen here. Later calls change nothing. */
    public void describeIfUnknown(HttpServletRequest request) {
        HttpSession login = request.getSession();
        if (login.getAttribute(DeviceDescription.SESSION_ATTRIBUTE) == null) {
            describe(login, DeviceDescription.fromUserAgent(request.getHeader("User-Agent"), login.getCreationTime()));
        }
    }

    /**
     * An app has said its name on a connection of this login, and perhaps that it can take files which the
     * server kept for it. That stays for as long as the login. Writes only when something is new.
     */
    public void introduced(String loginId, String name, String kind, boolean takesHeldFiles) {
        try {
            if (persistentSessions != null) {
                introduce(persistentSessions, loginId, name, kind, takesHeldFiles);
                return;
            }
            HttpSession login = sessionsInMemory.get(loginId);
            if (login != null) {
                Object before = login.getAttribute(DeviceDescription.SESSION_ATTRIBUTE);
                login.setAttribute(DeviceDescription.SESSION_ATTRIBUTE,
                        DeviceDescription.read(before).introduced(name, kind).write());
                if (takesHeldFiles) {
                    login.setAttribute(TAKES_HELD_FILES, "yes");
                }
            }
        } catch (RuntimeException e) {
            // The login has just ended, or two connections of it said it at the same time.
            logger.debug("Could not note the name of a device ({})", e.getClass().getSimpleName());
        }
    }

    private static <S extends Session> void introduce(SessionRepository<S> sessions, String loginId, String name,
            String kind, boolean takesHeldFiles) {
        S login = sessions.findById(loginId);
        if (login == null) {
            return;
        }
        Object before = login.getAttribute(DeviceDescription.SESSION_ATTRIBUTE);
        String now = DeviceDescription.read(before).introduced(name, kind).write();
        boolean isNewThere = takesHeldFiles && login.getAttribute(TAKES_HELD_FILES) == null;
        if (isNewThere) {
            login.setAttribute(TAKES_HELD_FILES, "yes");
        }
        if (!now.equals(before)) {
            login.setAttribute(DeviceDescription.SESSION_ATTRIBUTE, now);
        }
        if (isNewThere || !now.equals(before)) {
            sessions.save(login);
        }
    }

    @EventListener
    public void ended(HttpSessionDestroyedEvent event) {
        sessionsInMemory.remove(event.getSession().getId());
    }

    @EventListener
    public void renamed(HttpSessionIdChangedEvent event) {
        sessionsInMemory.remove(event.getOldSessionId()); // Someone is signing in on it. signedIn() follows.
    }

    /* ---- The list ---- */

    /** The one that asks comes first, then those that are connected, then the others, the last used first. */
    public List<Device> list(String username, HttpSession current) {
        Map<String, Boolean> connected = liveWebSockets.connectedLogins(username);
        List<Device> devices = new ArrayList<>();
        // Asked for on its own: what this request has changed in it is stored only at its end.
        devices.add(device(current.getId(), current::getAttribute, current.getCreationTime(), System.currentTimeMillis(),
                connected, true));
        if (persistentSessions != null) {
            Map<String, ? extends Session> logins = persistentSessions.findByPrincipalName(username);
            for (Session login : logins.values()) {
                if (!login.isExpired() && !login.getId().equals(current.getId())) {
                    devices.add(device(login.getId(), login::getAttribute, login.getCreationTime().toEpochMilli(),
                            login.getLastAccessedTime().toEpochMilli(), connected, false));
                }
            }
        } else {
            for (HttpSession login : sessionsInMemory.values()) {
                try {
                    if (isSignedIn(login.getId(), username) && !login.getId().equals(current.getId())) {
                        devices.add(device(login.getId(), login::getAttribute, login.getCreationTime(),
                                login.getLastAccessedTime(), connected, false));
                    }
                } catch (IllegalStateException e) {
                    logger.debug("A login ended while it was being listed");
                }
            }
        }
        devices.sort(Comparator.comparing(Device::current).thenComparing(Device::connected)
                .thenComparingLong(Device::lastUsedAt).reversed());
        return devices;
    }

    private Device device(String loginId, Function<String, Object> attributes, long createdAt, long lastRequestAt,
            Map<String, Boolean> connected, boolean current) {
        DeviceDescription description = DeviceDescription.read(attributes.apply(DeviceDescription.SESSION_ATTRIBUTE));
        // A device that syncs makes no requests for as long as it stays connected.
        long lastUsedAt = Math.max(lastRequestAt, liveWebSockets.lastConnectedAt(loginId));
        // A computer that went to sleep or left its network closes nothing. Its connection for files is known to be
        // dead after two minutes, the one for the clipboard perhaps after a quarter of an hour.
        boolean takesHeldFiles = attributes.apply(TAKES_HELD_FILES) != null;
        boolean isThere = takesHeldFiles ? connected.getOrDefault(loginId, false) : connected.containsKey(loginId);
        return new Device(loginId, description, description.signedInAt() > 0 ? description.signedInAt() : createdAt,
                lastUsedAt, isThere, current, takesHeldFiles);
    }

    /** Only the ids of the devices, for somebody who asks often. */
    public Set<String> ids(String username) {
        return loginIds(username).stream().map(SignedInDevices::idOf).collect(Collectors.toSet());
    }

    /** Whether the device with this id, one of this user, is one that takes files which the server kept for it. */
    public boolean takesHeldFiles(String username, String id) {
        String loginId = loginIds(username).stream().filter(one -> idOf(one).equals(id)).findFirst().orElse(null);
        if (loginId == null) {
            return false;
        }
        if (persistentSessions != null) {
            Session login = persistentSessions.findById(loginId);
            return login != null && login.getAttribute(TAKES_HELD_FILES) != null;
        }
        try {
            HttpSession login = sessionsInMemory.get(loginId);
            return login != null && login.getAttribute(TAKES_HELD_FILES) != null;
        } catch (IllegalStateException e) {
            return false; // It has just ended.
        }
    }

    private Collection<String> loginIds(String username) {
        if (persistentSessions != null) {
            return jdbc.queryForList("SELECT SESSION_ID FROM SPRING_SESSION WHERE PRINCIPAL_NAME = ? AND EXPIRY_TIME > ?",
                    String.class, username, System.currentTimeMillis());
        }
        return sessionsInMemory.keySet().stream().filter(loginId -> isSignedIn(loginId, username)).toList();
    }

    private boolean isSignedIn(String loginId, String username) {
        SessionInformation login = sessionRegistry.getSessionInformation(loginId);
        return login != null && !login.isExpired() && login.getPrincipal() instanceof UserDetails user
                && user.getUsername().equals(username);
    }
}
