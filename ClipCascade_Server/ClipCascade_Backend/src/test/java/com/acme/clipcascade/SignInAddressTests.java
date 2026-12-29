package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.net.CookieManager;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse.BodyHandlers;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.BruteForceProtectionService;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.UserInfoService;
import com.acme.clipcascade.utils.HashingUtility;

/** Made-up addresses do not get anybody around the limit for wrong passwords, however the server is set up. */
class SignInAddressTests {

    private static final Pattern CSRF = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"");
    private static final String PASSWORD = "TestAdminInitPass#2026";

    private ConfigurableApplicationContext server;

    private String url() {
        return "http://127.0.0.1:" + server.getEnvironment().getProperty("local.server.port") + "/login";
    }

    private String signIn(String password, String... headers) throws Exception {
        HttpClient browser = HttpClient.newBuilder().cookieHandler(new CookieManager()).build();
        Matcher csrf = CSRF.matcher(browser.send(HttpRequest.newBuilder(URI.create(url())).build(), BodyHandlers.ofString()).body());
        assertTrue(csrf.find());
        String form = "username=lan&password=" + HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class))
                + "&_csrf=" + URLEncoder.encode(csrf.group(1), StandardCharsets.UTF_8);
        return browser.send(HttpRequest.newBuilder(URI.create(url()))
                .header("Content-Type", "application/x-www-form-urlencoded").headers(headers)
                .POST(HttpRequest.BodyPublishers.ofString(form)).build(), BodyHandlers.discarding())
                .headers().firstValue("Location").orElse("");
    }

    private Set<String> counted() {
        return server.getBean(BruteForceProtectionService.class).getTracker().get("lan").getIpAccessDetails().keySet();
    }

    /** The test calls from this computer, like a proxy that adds the visitor's address to what is there. */
    @ParameterizedTest
    @ValueSource(strings = { "none", "framework", "native" })
    void onlyTheAddressFromTheProxyCounts(String strategy) throws Exception {
        try (ConfigurableApplicationContext running = new SpringApplication(ClipCascadeApplication.class).run(
                "--server.port=0", "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD, "--CC_MAX_ATTEMPTS_PER_IP=4",
                "--server.forward-headers-strategy=" + strategy,
                "--CC_SERVER_DB_URL=jdbc:h2:mem:address" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL")) {
            server = running;
            FacadeUserService users = server.getBean(FacadeUserService.class);
            assertNotNull(users.registerUser(new Users("lan", HashingUtility.preHashPassword(PASSWORD,
                    server.getBean(MessageDigest.class)), RoleConstants.USER)));
            for (int i = 1; i <= 4; i++) {
                String madeUp = "198.51.100." + i;
                assertFalse(signIn("wrong", "X-Forwarded-For", madeUp + ", 203.0.113.9", "Proxy-Client-IP", madeUp,
                        "Forwarded", "for=" + madeUp, "X-Real-IP", madeUp).contains("locked="));
            }
            assertEquals(Set.of("203.0.113.9"), counted());
            assertTrue(signIn("wrong", "X-Forwarded-For", "198.51.100.99, 203.0.113.9").contains("locked="));

            // Somebody elsewhere is not locked out by that, also with IPv6.
            String elsewhere = signIn(PASSWORD, "X-Forwarded-For", "2001:db8:1:2::7");
            assertFalse(elsewhere.contains("error") || elsewhere.contains("locked"), elsewhere);
            assertEquals("2001:db8:1:2:0:0:0:7", server.getBean(UserInfoService.class).getUserDetails("lan").getLastLoginIp());
            signIn("wrong", "X-Forwarded-For", "2001:db8:1:2::8");
            signIn("wrong", "X-Forwarded-For", "2001:db8:1:2:9::9");
            assertEquals(Set.of("203.0.113.9", "2001:db8:1:2::/64"), counted());
        }
    }
}
