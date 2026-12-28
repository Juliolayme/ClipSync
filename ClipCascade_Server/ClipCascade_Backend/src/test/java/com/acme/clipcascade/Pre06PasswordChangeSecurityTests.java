package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;

import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.PasswordChangeRateLimiter;
import com.acme.clipcascade.service.SessionService;
import com.acme.clipcascade.service.UserService;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/**
 * Gate 2 PRE-06 regression and security tests:
 * 1. PUT /update-password requires valid currentPassword.
 * 2. PUT /admin/update-user-password rejects self-password-change (case-insensitive).
 * 3. Independent atomic rate limiter: 5 attempts in 15 minutes -> 429, separated from login BFA,
 *    and concurrent requests cannot race past 5 verifyPassword() calls.
 * 4. Changing password invalidates ALL existing sessions and rejects login with the old password.
 * 5. index.html loads main.js with a version query parameter and password-type change dialog.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "CC_P2P_ENABLED=false",
        "CC_BFA_CACHE_ENABLED=false",
        "CC_LOG_BRUTE_FORCE_TRACKER_ENABLED=false",
        "CC_DONATIONS_ENABLED=false",
        "CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026",
        "spring.datasource.url=jdbc:h2:mem:pre06_test;DB_CLOSE_DELAY=-1"
})
public class Pre06PasswordChangeSecurityTests {

    @LocalServerPort
    private int port;

    @Autowired
    private MessageDigest shaPasswordEncoder;

    @MockitoSpyBean
    private UserService userService;

    @Autowired
    private FacadeUserService facadeUserService;

    @Autowired
    private SessionService sessionService;

    @Autowired
    private PasswordChangeRateLimiter passwordChangeRateLimiter;

    @Autowired
    private ObjectMapper objectMapper;

    private String baseUrl;
    private String defaultAdminPreHash;

    @BeforeEach
    void setUp() {
        baseUrl = "http://localhost:" + port;
        defaultAdminPreHash = HashingUtility.preHashPassword(
                "TestAdminInitPass#2026", shaPasswordEncoder);
        passwordChangeRateLimiter.setClock(Clock.systemUTC());
        passwordChangeRateLimiter.clear();
        userService.updatePassword("admin", defaultAdminPreHash);
        Mockito.clearInvocations(userService);
    }

    @AfterEach
    void tearDown() {
        passwordChangeRateLimiter.setClock(Clock.systemUTC());
        passwordChangeRateLimiter.clear();
        userService.updatePassword("admin", defaultAdminPreHash);
    }

    private record AuthSession(HttpClient client, String csrfHeader, String csrfToken) {}

    private HttpResponse<String> attemptLogin(HttpClient client, String username, String preHashedPassword) throws Exception {
        HttpResponse<String> loginPage = client.send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/login")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, loginPage.statusCode());
        Matcher m = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"").matcher(loginPage.body());
        assertTrue(m.find(), "CSRF token must be present in /login");
        String loginCsrf = m.group(1);

        String form = "username=" + URLEncoder.encode(username, StandardCharsets.UTF_8)
                + "&password=" + URLEncoder.encode(preHashedPassword, StandardCharsets.UTF_8)
                + "&_csrf=" + URLEncoder.encode(loginCsrf, StandardCharsets.UTF_8);
        return client.send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/login"))
                        .header("Content-Type", "application/x-www-form-urlencoded")
                        .POST(HttpRequest.BodyPublishers.ofString(form))
                        .build(),
                HttpResponse.BodyHandlers.ofString());
    }

    private AuthSession login(String username, String preHashedPassword) throws Exception {
        CookieManager cookies = new CookieManager(null, CookiePolicy.ACCEPT_ALL);
        HttpClient client = HttpClient.newBuilder()
                .cookieHandler(cookies)
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();

        HttpResponse<String> loginResp = attemptLogin(client, username, preHashedPassword);
        assertEquals(302, loginResp.statusCode());
        String location = loginResp.headers().firstValue("Location").orElse("");
        assertFalse(location.contains("error"), "Expected login success, redirected to: " + location);

        HttpResponse<String> csrfResp = client.send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/csrf-token")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, csrfResp.statusCode());
        JsonNode csrfJson = objectMapper.readTree(csrfResp.body());
        return new AuthSession(client, csrfJson.get("headerName").asText(), csrfJson.get("token").asText());
    }

    private HttpResponse<String> putJson(AuthSession session, String path, Map<String, String> body) throws Exception {
        String json = objectMapper.writeValueAsString(body);
        return session.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + path))
                        .header("Content-Type", "application/json")
                        .header(session.csrfHeader(), session.csrfToken())
                        .PUT(HttpRequest.BodyPublishers.ofString(json))
                        .build(),
                HttpResponse.BodyHandlers.ofString());
    }

    @Test
    void updatePasswordRejectsMissingAndWrongCurrentPasswordWithoutChangingState() throws Exception {
        AuthSession session = login("admin", defaultAdminPreHash);
        String newPreHash = HashingUtility.preHashPassword("BrandNewPass#2026", shaPasswordEncoder);

        // 1. Missing currentPassword -> 400
        HttpResponse<String> missingResp = putJson(session, "/update-password", Map.of("newPassword", newPreHash));
        assertEquals(400, missingResp.statusCode());
        assertTrue(userService.verifyPassword("admin", defaultAdminPreHash), "Password must remain unchanged");

        // 2. Wrong currentPassword -> 400
        String wrongPreHash = HashingUtility.preHashPassword("TotallyWrongPassword", shaPasswordEncoder);
        HttpResponse<String> wrongResp = putJson(session, "/update-password", Map.of(
                "currentPassword", wrongPreHash,
                "newPassword", newPreHash));
        assertEquals(400, wrongResp.statusCode());
        assertTrue(userService.verifyPassword("admin", defaultAdminPreHash), "Password must remain unchanged");

        // Session must still be valid
        HttpResponse<String> validateResp = session.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/validate-session")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, validateResp.statusCode());
    }

    @Test
    void updatePasswordSucceedsWithValidCurrentPasswordAndInvalidatesAllOldSessions() throws Exception {
        // Log in two independent sessions for the same user
        AuthSession session1 = login("admin", defaultAdminPreHash);
        AuthSession session2 = login("admin", defaultAdminPreHash);

        assertEquals(200, session1.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/validate-session")).GET().build(),
                HttpResponse.BodyHandlers.ofString()).statusCode());
        assertEquals(200, session2.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/validate-session")).GET().build(),
                HttpResponse.BodyHandlers.ofString()).statusCode());

        String newPreHash = HashingUtility.preHashPassword("RotatedStrongPass#2026", shaPasswordEncoder);
        HttpResponse<String> resp = putJson(session1, "/update-password", Map.of(
                "currentPassword", defaultAdminPreHash,
                "newPassword", newPreHash));
        assertEquals(200, resp.statusCode());

        // BOTH old sessions must be rejected at /validate-session
        HttpResponse<String> s1After = session1.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/validate-session")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        HttpResponse<String> s2After = session2.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/validate-session")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertNotEquals(200, s1After.statusCode(), "Session 1 must be invalidated after password change");
        assertNotEquals(200, s2After.statusCode(), "Session 2 must be invalidated after password change");

        // Logging in with the OLD password must fail
        HttpClient oldLoginClient = HttpClient.newBuilder()
                .cookieHandler(new CookieManager(null, CookiePolicy.ACCEPT_ALL))
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();
        HttpResponse<String> oldLoginResp = attemptLogin(oldLoginClient, "admin", defaultAdminPreHash);
        String oldLocation = oldLoginResp.headers().firstValue("Location").orElse("");
        assertTrue(oldLocation.contains("error"),
                "Login with old password must fail with error redirect, got status="
                        + oldLoginResp.statusCode() + " location=" + oldLocation);

        // Fresh login with NEW password must succeed
        AuthSession newSession = login("admin", newPreHash);
        HttpResponse<String> checkNew = newSession.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/validate-session")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, checkNew.statusCode());
    }

    @Test
    void updatePasswordRateLimitsAfterFiveFailuresIn15MinutesIndependentlyOfLogin() throws Exception {
        Instant t0 = Instant.parse("2026-12-28T12:00:00Z");
        passwordChangeRateLimiter.setClock(Clock.fixed(t0, ZoneOffset.UTC));

        AuthSession session = login("admin", defaultAdminPreHash);
        String wrongPreHash = HashingUtility.preHashPassword("WrongAttemptPass", shaPasswordEncoder);
        String newPreHash = HashingUtility.preHashPassword("AfterWindowPass#2026", shaPasswordEncoder);

        for (int i = 1; i <= 4; i++) {
            HttpResponse<String> r = putJson(session, "/update-password", Map.of(
                    "currentPassword", wrongPreHash,
                    "newPassword", newPreHash));
            assertEquals(400, r.statusCode(), "Attempt " + i + " should return 400");
        }

        HttpResponse<String> r5 = putJson(session, "/update-password", Map.of(
                "currentPassword", wrongPreHash,
                "newPassword", newPreHash));
        assertEquals(429, r5.statusCode(), "5th failed attempt within 15m must return 429");

        HttpResponse<String> r6 = putJson(session, "/update-password", Map.of(
                "currentPassword", defaultAdminPreHash,
                "newPassword", newPreHash));
        assertEquals(429, r6.statusCode(), "Subsequent attempt during 15m lockout must return 429");
        assertTrue(userService.verifyPassword("admin", defaultAdminPreHash), "Password must not change while rate-limited");

        // Login brute-force counter MUST remain completely separate
        AuthSession freshLogin = login("admin", defaultAdminPreHash);
        HttpResponse<String> whoami = freshLogin.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/whoami")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, whoami.statusCode(), "Login must not be locked out by /update-password rate limit");

        // After 15 minutes + 1 second, password change is allowed again
        passwordChangeRateLimiter.setClock(Clock.fixed(t0.plusSeconds(15 * 60 + 1), ZoneOffset.UTC));
        HttpResponse<String> afterWindow = putJson(freshLogin, "/update-password", Map.of(
                "currentPassword", defaultAdminPreHash,
                "newPassword", newPreHash));
        assertEquals(200, afterWindow.statusCode(), "Password change must succeed after 15m window expires");
    }

    @Test
    void updatePasswordConcurrentRequestsCannotExceedFiveVerifyPasswordCalls() throws Exception {
        Instant t0 = Instant.parse("2026-12-28T13:00:00Z");
        passwordChangeRateLimiter.setClock(Clock.fixed(t0, ZoneOffset.UTC));
        Mockito.clearInvocations(userService);

        AuthSession session = login("admin", defaultAdminPreHash);
        String wrongPreHash = HashingUtility.preHashPassword("ConcurrentWrongPass", shaPasswordEncoder);
        String newPreHash = HashingUtility.preHashPassword("ConcurrentNewPass#2026", shaPasswordEncoder);

        // 4 sequential failed attempts -> 4 verifyPassword() calls
        for (int i = 1; i <= 4; i++) {
            HttpResponse<String> r = putJson(session, "/update-password", Map.of(
                    "currentPassword", wrongPreHash,
                    "newPassword", newPreHash));
            assertEquals(400, r.statusCode());
        }

        // Launch 8 concurrent requests simultaneously on the 5th slot
        int burst = 8;
        CountDownLatch ready = new CountDownLatch(burst);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(burst);
        List<Future<Integer>> futures = new ArrayList<>();
        try {
            for (int i = 0; i < burst; i++) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    assertTrue(start.await(10, TimeUnit.SECONDS));
                    return putJson(session, "/update-password", Map.of(
                            "currentPassword", wrongPreHash,
                            "newPassword", newPreHash)).statusCode();
                }));
            }
            assertTrue(ready.await(10, TimeUnit.SECONDS));
            start.countDown();

            for (Future<Integer> f : futures) {
                int status = f.get(15, TimeUnit.SECONDS);
                assertEquals(429, status, "All burst responses once 5th slot fails must be 429");
            }
        } finally {
            pool.shutdownNow();
        }

        // Total verifyPassword("admin", ...) calls across 4 + 8 = 12 requests MUST NOT exceed 5!
        Mockito.verify(userService, Mockito.atMost(5)).verifyPassword(eq("admin"), anyString());
    }

    @Test
    void adminUpdateUserPasswordRejectsSelfCaseInsensitivelyButAllowsOtherUsers() throws Exception {
        AuthSession session = login("admin", defaultAdminPreHash);
        String newPreHash = HashingUtility.preHashPassword("AdminBypassAttempt#1", shaPasswordEncoder);

        for (String selfVariant : new String[] { "admin", "ADMIN", "AdMiN", " admin " }) {
            HttpResponse<String> resp = putJson(session, "/admin/update-user-password", Map.of(
                    "username", selfVariant,
                    "newPassword", newPreHash));
            assertEquals(400, resp.statusCode(),
                    "/admin/update-user-password must reject self username variant: " + selfVariant);
        }
        assertTrue(userService.verifyPassword("admin", defaultAdminPreHash),
                "Admin password must remain unchanged after rejected self-update");

        String otherUser = "alice_pre06";
        if (!userService.userExists(otherUser)) {
            String aliceInit = HashingUtility.preHashPassword("AliceInit#2026", shaPasswordEncoder);
            facadeUserService.registerUser(new Users(otherUser, aliceInit, RoleConstants.USER));
        }
        try {
            String aliceNew = HashingUtility.preHashPassword("AliceReset#2026", shaPasswordEncoder);
            HttpResponse<String> resetResp = putJson(session, "/admin/update-user-password", Map.of(
                    "username", otherUser,
                    "newPassword", aliceNew));
            assertEquals(200, resetResp.statusCode(), "Admin must still be able to reset another user's password");
            assertTrue(userService.verifyPassword(otherUser, aliceNew));
        } finally {
            facadeUserService.deleteUser(otherUser, sessionService);
        }
    }

    @Test
    void indexHtmlLoadsVersionedMainJsAndPasswordChangeDialog() throws Exception {
        AuthSession session = login("admin", defaultAdminPreHash);
        HttpResponse<String> indexResp = session.client().send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/index.html")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, indexResp.statusCode());
        String html = indexResp.body();
        assertTrue(
                Pattern.compile("<script\\s+src=\"/assets/js/main\\.js\\?v=[^\"]+\"").matcher(html).find(),
                "index.html must include a versioned query parameter on /assets/js/main.js");
        assertTrue(html.contains("id=\"change-password-dialog\""), "index.html must include change-password-dialog");
        assertTrue(html.contains("id=\"change-password-confirm\""), "change-password-dialog must include confirm password input");
    }
}
