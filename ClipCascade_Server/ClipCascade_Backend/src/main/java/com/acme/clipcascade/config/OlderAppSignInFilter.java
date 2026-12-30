package com.acme.clipcascade.config;

import java.io.IOException;

import org.springframework.http.HttpMethod;
import org.springframework.lang.NonNull;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.web.authentication.AuthenticationFailureHandler;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.web.filter.OncePerRequestFilter;

import com.acme.clipcascade.service.AccountKeys;
import com.acme.clipcascade.utils.KeyForms;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

/**
 * An app from before accounts had keys of their own sends its password in a form that can never be right for an
 * account that has one, see docs/v1/KEYS.md, section 4. It gets the answer for a wrong password, but no guess was
 * made, so it does not count: such an app tries again and again and would lock out the updated ones.
 *
 * A name that nobody has is treated the same, because /sign-in-parameters says the same about both.
 */
class OlderAppSignInFilter extends OncePerRequestFilter {

    private final AccountKeys accounts;
    private final AuthenticationFailureHandler refuse;

    OlderAppSignInFilter(AccountKeys accounts, AuthenticationFailureHandler refuse) {
        this.accounts = accounts;
        this.refuse = refuse;
    }

    @Override
    protected void doFilterInternal(@NonNull HttpServletRequest request, @NonNull HttpServletResponse response,
            @NonNull FilterChain chain) throws ServletException, IOException {
        if (HttpMethod.POST.matches(request.getMethod()) && "/login".equals(request.getServletPath())
                && KeyForms.isFastForm(request.getParameter(UsernamePasswordAuthenticationFilter.SPRING_SECURITY_FORM_PASSWORD_KEY))
                && accounts.settingsFor(name(request)) != null) {
            refuse.onAuthenticationFailure(request, response, new BadCredentialsException("A form of an older app"));
            return;
        }
        chain.doFilter(request, response);
    }

    private static String name(HttpServletRequest request) {
        String name = request.getParameter(UsernamePasswordAuthenticationFilter.SPRING_SECURITY_FORM_USERNAME_KEY);
        return name == null ? "" : name.trim();
    }
}
