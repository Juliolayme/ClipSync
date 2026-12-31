package com.acme.clipcascade.config;

import java.io.IOException;

import org.springframework.http.HttpMethod;
import org.springframework.lang.NonNull;
import org.springframework.web.filter.OncePerRequestFilter;

import com.acme.clipcascade.service.AccountKeys;
import com.acme.clipcascade.service.AccountKeys.Account;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;

/**
 * Checking a password takes a good part of a second. When it is changed in that time, the other logins may have been
 * ended before this one is there. So once this one is stored, where ending the others finds it, the password is
 * compared with the one from before. Of the two sides, one always sees the other.
 */
class PasswordChangedMeanwhileFilter extends OncePerRequestFilter {

    private final AccountKeys accounts;

    PasswordChangedMeanwhileFilter(AccountKeys accounts) {
        this.accounts = accounts;
    }

    @Override
    protected void doFilterInternal(@NonNull HttpServletRequest request, @NonNull HttpServletResponse response,
            @NonNull FilterChain chain) throws ServletException, IOException {
        Account before = HttpMethod.POST.matches(request.getMethod()) && "/login".equals(request.getServletPath())
                ? accounts.find(OlderAppSignInFilter.name(request)) : null;
        chain.doFilter(request, response); // The answer of the sign-in is sent in here, and its session is stored.
        if (before == null) {
            return;
        }
        Account now = accounts.find(before.username());
        HttpSession login = request.getSession(false);
        if (login != null && (now == null || !now.password().equals(before.password()))) {
            login.invalidate();
        }
    }
}
