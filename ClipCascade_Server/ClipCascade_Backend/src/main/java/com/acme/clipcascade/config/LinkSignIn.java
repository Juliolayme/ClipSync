package com.acme.clipcascade.config;

import java.time.Duration;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContext;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.core.session.SessionInformation;
import org.springframework.security.core.session.SessionRegistry;
import org.springframework.security.web.context.HttpSessionSecurityContextRepository;
import org.springframework.stereotype.Component;

import com.acme.clipcascade.model.IpAttemptDetails;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.repo.UserRepo;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.PasswordChangeRateLimiter;
import com.acme.clipcascade.service.SignedInDevices;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;

/** Signs in a phone that someone let in on their computer, with the same session as after the sign-in page. */
@Component
public class LinkSignIn {

    private final SessionRegistry sessionRegistry;
    private final UserRepo userRepo;
    private final FacadeUserService facadeUserService;
    private final SignedInDevices signedInDevices;
    private final int sessionSeconds;

    public LinkSignIn(SessionRegistry sessionRegistry, UserRepo userRepo, FacadeUserService facadeUserService,
            SignedInDevices signedInDevices, @Value("${server.servlet.session.timeout}") Duration sessionTimeout) {
        this.sessionRegistry = sessionRegistry;
        this.userRepo = userRepo;
        this.facadeUserService = facadeUserService;
        this.signedInDevices = signedInDevices;
        this.sessionSeconds = CustomAuthenticationSuccessHandler.sessionSeconds(sessionTimeout);
    }

    /**
     * The account as it is now, or null when the computer is signed out by now or the account may not
     * sign in. The block after wrong passwords does not count: nobody guesses a password here.
     */
    public UserPrincipal allowedUser(String username, String computerLoginId) {
        SessionInformation computer = sessionRegistry.getSessionInformation(computerLoginId);
        if (computer == null || computer.isExpired()) {
            return null;
        }
        return userRepo.findById(username).filter(Users::getEnabled)
                .map(user -> new UserPrincipal(user, null)).orElse(null);
    }

    /** The name and kind are what the phone says about itself. countsAs: see PasswordChangeRateLimiter. */
    public void signIn(HttpServletRequest request, HttpServletResponse response, UserPrincipal user, String name,
            String kind, String countsAs) {
        // Never a session that was there before, so that nobody else can know its id.
        HttpSession before = request.getSession(false);
        if (before != null) {
            before.invalidate();
        }
        HttpSession login = request.getSession();
        login.setMaxInactiveInterval(sessionSeconds);
        login.setAttribute(PasswordChangeRateLimiter.COUNTS_AS, countsAs);
        user.eraseCredentials();
        sessionRegistry.registerNewSession(login.getId(), user);
        signedInDevices.signedIn(request, name, kind);
        SecurityContext context = SecurityContextHolder.createEmptyContext();
        context.setAuthentication(UsernamePasswordAuthenticationToken.authenticated(user, null, user.getAuthorities()));
        new HttpSessionSecurityContextRepository().saveContext(context, request, response);
        // One attempt, this one, as after a sign-in that worked the first time.
        facadeUserService.setLoginDetails(user.getUsername(), new IpAttemptDetails(1, 0, 0));
    }
}
