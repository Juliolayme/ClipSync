package com.acme.clipcascade.config;

import java.io.IOException;

import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.filter.OncePerRequestFilter;

import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.UserService;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

/**
 * Blocks /admin/** endpoints (except /admin/default-password-status so the UI banner can warn the admin)
 * while an existing legacy installation is still using the default admin123 password.
 * Clipboard sync and /update-password remain accessible so users are not disrupted and the admin can rotate immediately.
 */
public class DefaultAdminPasswordFilter extends OncePerRequestFilter {

    private final UserService userService;

    public DefaultAdminPasswordFilter(UserService userService) {
        this.userService = userService;
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain) throws ServletException, IOException {

        String uri = request.getRequestURI();
        String contextPath = request.getContextPath();
        String relPath = (contextPath != null && !contextPath.isEmpty() && uri.startsWith(contextPath))
                ? uri.substring(contextPath.length())
                : uri;

        if ((relPath.equals("/admin") || relPath.startsWith("/admin/"))
                && !relPath.equals("/admin/default-password-status")) {
            Authentication auth = SecurityContextHolder.getContext().getAuthentication();
            if (auth != null && auth.isAuthenticated() && auth.getPrincipal() instanceof UserPrincipal up) {
                if (up.isAdmin() && userService.usesDefaultAdminPassword(up.getUsername())) {
                    response.setStatus(HttpServletResponse.SC_FORBIDDEN);
                    response.setContentType("text/plain;charset=UTF-8");
                    response.getWriter().write(
                            "Admin endpoints are blocked while the default admin password is active. "
                                    + "Change the admin password via /update-password first.");
                    return;
                }
            }
        }

        filterChain.doFilter(request, response);
    }
}
