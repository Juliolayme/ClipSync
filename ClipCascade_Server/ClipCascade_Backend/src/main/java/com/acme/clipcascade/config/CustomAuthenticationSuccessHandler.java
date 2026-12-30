package com.acme.clipcascade.config;

import java.io.IOException;
import java.time.Duration;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.springframework.security.core.Authentication;
import org.springframework.security.web.authentication.AuthenticationSuccessHandler;

import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.model.IpAttemptDetails;
import com.acme.clipcascade.service.BruteForceProtectionService;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.SignedInDevices;

public class CustomAuthenticationSuccessHandler implements AuthenticationSuccessHandler {

    private final BruteForceProtectionService bruteForceProtectionService;
    private final FacadeUserService facadeUserService;
    private final SignedInDevices signedInDevices;
    private final int sessionSeconds;

    public CustomAuthenticationSuccessHandler(
            BruteForceProtectionService bruteForceProtectionService,
            FacadeUserService facadeUserService,
            SignedInDevices signedInDevices,
            Duration sessionTimeout) {

        this.bruteForceProtectionService = bruteForceProtectionService;
        this.facadeUserService = facadeUserService;
        this.signedInDevices = signedInDevices;
        this.sessionSeconds = sessionSeconds(sessionTimeout);
    }

    /** As for the server's own sessions, zero or less means no limit. */
    static int sessionSeconds(Duration sessionTimeout) {
        return sessionTimeout.isPositive()
                ? (int) Math.min(Integer.MAX_VALUE, Math.max(1, sessionTimeout.toSeconds()))
                : -1;
    }

    @Override
    public void onAuthenticationSuccess(
            HttpServletRequest request,
            HttpServletResponse response,
            Authentication authentication) throws IOException {

        // Remove current user ip from the brute force tracker
        IpAttemptDetails ipDetails = bruteForceProtectionService.removeIpDetails(authentication.getName());

        // save ip details to the database
        facadeUserService.setLoginDetails(authentication.getName(), ipDetails);

        // Sessions in the database are short until someone signs in.
        request.getSession().setMaxInactiveInterval(sessionSeconds);
        request.getSession().removeAttribute(ServerConstants.DEFAULT_PASSWORD_PROMPT_SHOWN);
        signedInDevices.signedIn(request);

        // Redirect to the home page
        response.sendRedirect("/");
    }
}
