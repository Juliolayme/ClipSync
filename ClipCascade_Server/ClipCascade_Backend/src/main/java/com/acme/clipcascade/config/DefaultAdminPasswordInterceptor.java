package com.acme.clipcascade.config;

import java.io.IOException;

import org.springframework.context.annotation.Configuration;
import org.springframework.lang.NonNull;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.UserService;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

/**
 * Blocks /admin/** endpoints (except /admin/default-password-status so the UI banner can warn the admin)
 * while an existing legacy installation is still using the default admin123 password.
 * Clipboard sync and /update-password remain accessible so users are not disrupted and the admin can rotate immediately.
 *
 * This is an interceptor and not a servlet filter on purpose: Spring MVC then decides whether a request is
 * for /admin/** with the same decoded path it uses to pick the controller. A filter that compares the raw
 * address misses other spellings of it, such as /%61dmin/register-user.
 */
@Configuration
public class DefaultAdminPasswordInterceptor implements HandlerInterceptor, WebMvcConfigurer {

    private final UserService userService;

    public DefaultAdminPasswordInterceptor(UserService userService) {
        this.userService = userService;
    }

    @Override
    public void addInterceptors(@NonNull InterceptorRegistry registry) {
        registry.addInterceptor(this)
                .addPathPatterns("/admin/**")
                .excludePathPatterns("/admin/default-password-status");
    }

    @Override
    public boolean preHandle(
            @NonNull HttpServletRequest request,
            @NonNull HttpServletResponse response,
            @NonNull Object handler) throws IOException {

        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth != null && auth.isAuthenticated() && auth.getPrincipal() instanceof UserPrincipal up
                && up.isAdmin() && userService.usesDefaultAdminPassword(up.getUsername())) {
            response.setStatus(HttpServletResponse.SC_FORBIDDEN);
            response.setContentType("text/plain;charset=UTF-8");
            response.getWriter().write(
                    "Admin endpoints are blocked while the default admin password is active. "
                            + "Change the admin password via /update-password first.");
            return false;
        }
        return true;
    }
}
