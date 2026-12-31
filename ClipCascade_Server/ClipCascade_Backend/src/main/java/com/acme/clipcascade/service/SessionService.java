package com.acme.clipcascade.service;

import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.stream.Collectors;

import org.springframework.beans.factory.ObjectProvider;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.session.jdbc.JdbcIndexedSessionRepository;

import org.springframework.security.core.session.SessionInformation;
import org.springframework.security.core.session.SessionRegistry;
import org.springframework.stereotype.Service;

import org.springframework.security.core.userdetails.UserDetails;
import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.config.ShareWebSocketHandler;
import com.acme.clipcascade.utils.UserValidator;

import jakarta.persistence.EntityNotFoundException;

@Service
public class SessionService {
    private final SessionRegistry sessionRegistry;
    private final UserService userService;
    private final JdbcIndexedSessionRepository persistentSessions;
    private final JdbcTemplate jdbc;
    private final LiveWebSocketService liveWebSockets;
    private final DeviceLinkService deviceLinks;
    private final FileShareWebSocketHandler fileShare;
    private final ShareWebSocketHandler share;
    private final HeldFiles heldFiles;

    public SessionService(
            SessionRegistry sessionRegistry,
            UserService userService,
            ObjectProvider<JdbcIndexedSessionRepository> repositories,
            JdbcTemplate jdbc, LiveWebSocketService liveWebSockets,
            DeviceLinkService deviceLinks, FileShareWebSocketHandler fileShare,
            ShareWebSocketHandler share, HeldFiles heldFiles) {

        this.sessionRegistry = sessionRegistry;
        this.userService = userService;
        this.persistentSessions = repositories.getIfAvailable();
        this.jdbc = jdbc;
        this.liveWebSockets = liveWebSockets;
        this.deviceLinks = deviceLinks;
        this.fileShare = fileShare;
        this.share = share;
        this.heldFiles = heldFiles;
    }

    public String logoutAllUsers() {
        deviceLinks.endAll(this::endAllSessions);
        liveWebSockets.disconnectAll();
        heldFiles.tidy();
        return "All users have been logged out of all active sessions.";
    }

    private void endAllSessions() {
        if (persistentSessions != null) {
            // Includes anonymous sessions and the administrator making the request.
            jdbc.update("DELETE FROM SPRING_SESSION");
        } else {
            for (Object principal : sessionRegistry.getAllPrincipals()) {
                sessionRegistry.getAllSessions(principal, false).forEach(SessionInformation::expireNow);
            }
        }
    }

    // logout all sessions for a specific user/username
    public String logoutAllSessions(String username) {
        if (!UserValidator.isValidUsername(username)) {
            throw new IllegalArgumentException("Invalid username");
        }

        // Check if user exists
        if (!userService.userExists(username)) {
            throw new EntityNotFoundException("User not found");
        }

        boolean foundUser = deviceLinks.endUser(username, () -> endSessions(username));
        liveWebSockets.disconnectUser(username);
        heldFiles.tidy(username);

        if (!foundUser) {
            return "No active sessions found for username: " + username;
        }

        return "User '" + username + "' has been logged out of all active sessions.";
    }

    /**
     * All logins of a user but this one, and every open code for a phone. The logins are looked up with the codes
     * locked, so that a phone that is just being let in is either among them or finds its code gone.
     */
    public void logoutOthers(String username, String keptLoginId) {
        Set<String> ended = deviceLinks.endUser(username, () -> {
            Set<String> others = new HashSet<>(loginIds(username));
            others.remove(keptLoginId);
            others.forEach(this::endSession);
            return others;
        });
        endConnections(ended);
        heldFiles.signedOut(username, ended);
    }

    private Set<String> loginIds(String username) {
        if (persistentSessions != null) {
            return persistentSessions.findByPrincipalName(username).keySet();
        }
        return sessionRegistry.getAllPrincipals().stream()
                .filter(principal -> principal instanceof UserDetails user && user.getUsername().equals(username))
                .flatMap(principal -> sessionRegistry.getAllSessions(principal, false).stream())
                .map(SessionInformation::getSessionId).collect(Collectors.toSet());
    }

    /** Links do not end with a login, so they go along to the new name. */
    public void renameLinks(String oldUsername, String newUsername) {
        heldFiles.renamed(oldUsername, newUsername);
    }

    /**
     * Signs single devices of a user out, here and now: their sessions, the codes they were showing, every
     * connection, the places kept for them in Share, and the files that wait for them or that they have sent.
     * Nothing they still have leads back to the account.
     */
    public void endLogins(String username, Set<String> loginIds) {
        deviceLinks.endLogins(loginIds, () -> loginIds.forEach(this::endSession));
        endConnections(loginIds);
        heldFiles.signedOut(username, loginIds);
    }

    private void endConnections(Set<String> loginIds) {
        for (String loginId : loginIds) {
            fileShare.endLogin(loginId, LiveWebSocketService.REVOKED);
            share.endLogin(loginId, LiveWebSocketService.REVOKED);
        }
        liveWebSockets.disconnectLogins(loginIds);
    }

    private void endSession(String loginId) {
        if (persistentSessions != null) {
            persistentSessions.deleteById(loginId);
            return;
        }
        SessionInformation login = sessionRegistry.getSessionInformation(loginId);
        if (login != null) {
            login.expireNow();
        }
    }

    private boolean endSessions(String username) {
        if (persistentSessions != null) {
            var sessions = persistentSessions.findByPrincipalName(username);
            sessions.keySet().forEach(persistentSessions::deleteById);
            return !sessions.isEmpty();
        }

        // Iterate over all principals in the SessionRegistry
        List<Object> principals = sessionRegistry.getAllPrincipals();
        boolean foundUser = false;

        for (Object principal : principals) {
            if (principal instanceof UserDetails userDetails) { // <- Spring Security UserDetails
                if (userDetails.getUsername().equals(username)) {
                    foundUser = true;
                    // Get all active sessions for this principal
                    List<SessionInformation> sessions = sessionRegistry.getAllSessions(principal, false);
                    // Expire each session to effectively force logout
                    for (SessionInformation sessionInfo : sessions) {
                        sessionInfo.expireNow(); // mark it as expired
                    }
                }
            }
        }
        return foundUser;
    }
}
