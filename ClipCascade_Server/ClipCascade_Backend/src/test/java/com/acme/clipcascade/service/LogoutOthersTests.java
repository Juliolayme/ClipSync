package com.acme.clipcascade.service;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import java.util.List;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.support.StaticListableBeanFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.core.session.SessionRegistryImpl;
import org.springframework.security.core.userdetails.User;
import org.springframework.session.jdbc.JdbcIndexedSessionRepository;

import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.config.ShareWebSocketHandler;

class LogoutOthersTests {

    /** Between looking up the logins and ending the codes, a phone could finish and keep a login that nobody ends. */
    @Test
    void theLoginsAreLookedUpWhileNoPhoneCanFinish() {
        DeviceLinkService links = new DeviceLinkService();
        boolean[] locked = { false };
        SessionRegistryImpl logins = new SessionRegistryImpl() {
            @Override
            public List<Object> getAllPrincipals() {
                locked[0] = Thread.holdsLock(links);
                return super.getAllPrincipals();
            }
        };
        User lan = new User("lan", "x", List.of());
        logins.registerNewSession("kept", lan);
        logins.registerNewSession("other", lan);
        String code = links.create("lan", "kept", "kept", new byte[32], "box");
        LiveWebSocketService sockets = mock(LiveWebSocketService.class);
        HeldFiles held = mock(HeldFiles.class);
        SessionService sessions = new SessionService(logins, mock(UserService.class),
                new StaticListableBeanFactory().getBeanProvider(JdbcIndexedSessionRepository.class), mock(JdbcTemplate.class),
                sockets, links, mock(FileShareWebSocketHandler.class), mock(ShareWebSocketHandler.class),
                held);

        sessions.logoutOthers("lan", "kept");

        assertTrue(locked[0]);
        assertFalse(logins.getSessionInformation("kept").isExpired());
        assertTrue(logins.getSessionInformation("other").isExpired());
        assertEquals(DeviceLinkService.State.GONE, links.status(code, "kept").state());
        verify(sockets).disconnectLogins(java.util.Set.of("other"));
        verify(held).signedOut("lan", java.util.Set.of("other"));
    }
}
