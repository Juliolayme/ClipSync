package com.acme.clipcascade.config;

import java.io.IOException;

import org.springframework.security.authentication.LockedException;
import org.springframework.security.core.AuthenticationException;
import org.springframework.security.web.authentication.SimpleUrlAuthenticationFailureHandler;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;

import com.acme.clipcascade.service.BruteForceProtectionService;

import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

/**
 * Sends a refused sign-in back to the sign-in page. While the brute force protection blocks the name,
 * the page also says for how many minutes. Names without an account are counted and blocked the same
 * way (see MyUserDetailsService), so this answer does not tell which accounts exist, and the block is
 * checked before the password, so it does not tell whether the password was right.
 */
public class SignInFailureHandler extends SimpleUrlAuthenticationFailureHandler {

    private static final String FAILURE_URL = "/login?error";

    private final BruteForceProtectionService bruteForceProtectionService;

    public SignInFailureHandler(BruteForceProtectionService bruteForceProtectionService) {
        super(FAILURE_URL);
        this.bruteForceProtectionService = bruteForceProtectionService;
    }

    @Override
    public void onAuthenticationFailure(
            HttpServletRequest request,
            HttpServletResponse response,
            AuthenticationException exception) throws IOException, ServletException {

        if (exception instanceof LockedException) {
            String username = request.getParameter(
                    UsernamePasswordAuthenticationFilter.SPRING_SECURITY_FORM_USERNAME_KEY);
            long seconds = bruteForceProtectionService.secondsUntilUnlocked(username == null ? "" : username.trim());
            if (seconds > 0) {
                saveException(request, exception);
                getRedirectStrategy().sendRedirect(
                        request, response, FAILURE_URL + "&locked=" + Math.ceilDiv(seconds, 60));
                return;
            }
        }
        super.onAuthenticationFailure(request, response, exception);
    }
}
