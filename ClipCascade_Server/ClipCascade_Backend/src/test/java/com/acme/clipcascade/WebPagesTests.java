package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.net.CookieManager;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.UserService;
import com.acme.clipcascade.utils.HashingUtility;

/**
 * The pages as served to people and scraped by the desktop and Android apps, which read the
 * _csrf field of /login and look for "bad credentials" in the page that follows a sign-in.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "CC_P2P_ENABLED=false",
        "CC_BFA_CACHE_ENABLED=false",
        "CC_LOG_BRUTE_FORCE_TRACKER_ENABLED=false",
        "CC_DONATIONS_ENABLED=false",
        "CC_SIGNUP_ENABLED=true",
        "CC_UPDATE_CHECK_ENABLED=false",
        "CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026",
        "spring.datasource.url=jdbc:h2:mem:web_pages_test;DB_CLOSE_DELAY=-1"
})
class WebPagesTests {

    private static final Pattern CSRF = Pattern.compile("<input[^>]*name=\"_csrf\"[^>]*value=\"([^\"]+)\"");
    private static final String MARKER = "bad credentials";
    private static final String USER = "page.user";

    @LocalServerPort
    private int port;

    @Autowired
    private MessageDigest shaPasswordEncoder;

    @Autowired
    private UserService userService;

    @Autowired
    private FacadeUserService facadeUserService;

    private HttpClient browser;

    @BeforeEach
    void setUp() {
        browser = HttpClient.newBuilder().cookieHandler(new CookieManager())
                .followRedirects(HttpClient.Redirect.ALWAYS).build();
        if (!userService.userExists(USER)) {
            assertNotNull(facadeUserService.registerUser(new Users(USER, hash("Page-User-1"), RoleConstants.USER)));
        }
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, shaPasswordEncoder);
    }

    private HttpResponse<String> get(String path) throws Exception {
        return browser.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + path)).GET().build(),
                HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> signIn(String username, String password) throws Exception {
        Matcher csrf = CSRF.matcher(get("/login").body());
        assertTrue(csrf.find(), "/login must carry the _csrf field");
        String form = "username=" + URLEncoder.encode(username, StandardCharsets.UTF_8)
                + "&password=" + hash(password)
                + "&_csrf=" + URLEncoder.encode(csrf.group(1), StandardCharsets.UTF_8);
        return browser.send(HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/login"))
                .header("Content-Type", "application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString(form)).build(), HttpResponse.BodyHandlers.ofString());
    }

    private static boolean hasMarker(HttpResponse<String> response) {
        return response.body().toLowerCase(Locale.ROOT).contains(MARKER);
    }

    @Test
    void failedSignInKeepsTheTextAndCsrfFieldThatTheAppsRead() throws Exception {
        HttpResponse<String> failed = signIn(USER, "wrong");
        assertEquals(200, failed.statusCode());
        assertEquals("/login", failed.uri().getPath());
        assertTrue(hasMarker(failed), "the apps detect a failed sign-in by this text");
        assertTrue(CSRF.matcher(failed.body()).find());
    }

    @Test
    void theFailureTextAppearsNowhereElse() throws Exception {
        for (String path : List.of("/login", "/login?logout", "/login?expired", "/login?registered",
                "/login?changed", "/login?renamed", "/login?everywhere", "/signup", "/logout")) {
            HttpResponse<String> page = get(path);
            assertEquals(200, page.statusCode(), path);
            assertFalse(hasMarker(page), path + " would look like a failed sign-in to the apps");
            assertTrue(CSRF.matcher(page.body()).find(), path + " needs the _csrf field");
        }
        HttpResponse<String> home = signIn(USER, "Page-User-1");
        assertEquals("/", home.uri().getPath());
        assertFalse(hasMarker(home), "a successful sign-in must not look like a failed one");
    }

    @Test
    void signInPageShowsOnlyTheNoticeItWasAskedFor() throws Exception {
        assertFalse(get("/login").body().contains("role=\"status\""));
        assertFalse(get("/login").body().contains("role=\"alert\""));
        assertTrue(get("/login?changed").body().contains("data-i18n=\"login.passwordChanged\""));
        assertFalse(get("/login?changed").body().contains("data-i18n=\"login.expired\""));
    }

    @Test
    void anonymousVisitorsGetTheSignInPageAndItsFiles() throws Exception {
        assertEquals("/login", get("/").uri().getPath());
        for (String file : List.of("css/app.css", "js/strings.js", "js/i18n.js", "js/theme.js", "js/ui.js",
                "js/login.js", "js/signup.js", "js/sha3.min.js", "images/icons.svg", "manifest.webmanifest", "fonts/be-vietnam-pro-vietnamese-400.woff2", "fonts/OFL.txt")) {
            HttpResponse<String> response = get("/assets/" + file);
            assertEquals(200, response.statusCode(), file);
            assertEquals("/assets/" + file, response.uri().getPath(), file);
        }
    }

    @Test
    void everyFileReferencedByThePagesExists() throws Exception {
        signIn(USER, "Page-User-1");
        Pattern reference = Pattern.compile("(?:src|href)=\"(/assets/[^\"#?]+)");
        for (String path : List.of("/", "/login", "/signup", "/logout")) {
            Matcher matcher = reference.matcher(get(path).body());
            int count = 0;
            while (matcher.find()) {
                assertEquals(200, get(matcher.group(1)).statusCode(), path + " -> " + matcher.group(1));
                count++;
            }
            assertTrue(count > 5, path);
        }
    }

    @Test
    void newVersionsAreForPeopleWithAnAccountAndCheckingNowForAdministrators() throws Exception {
        String path = "/latest-server-version";
        assertEquals("/login", get(path).uri().getPath());
        signIn(USER, "Page-User-1");
        HttpResponse<String> known = get(path);
        assertEquals("{\"enabled\":false,\"current\":\"" + ServerConstants.APP_VERSION + "\"}", known.body());
        assertTrue(known.headers().firstValue("Cache-Control").orElse("").contains("no-store"));
        assertEquals(400, get("/admin" + path).statusCode());
        assertEquals(403, post("/admin" + path, true).statusCode());

        setUp();
        signIn("admin", "TestAdminInitPass#2026");
        assertEquals(known.body(), get("/admin" + path).body());
        assertEquals(403, post("/admin" + path, false).statusCode(), "without the token of a page");
        assertEquals(known.body(), post("/admin" + path, true).body());
    }

    private HttpResponse<String> post(String path, boolean withToken) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path));
        if (withToken) {
            Matcher token = Pattern.compile("\"token\":\"([^\"]+)\"").matcher(get("/csrf-token").body());
            assertTrue(token.find());
            request.header("X-CSRF-TOKEN", token.group(1));
        }
        return browser.send(request.POST(HttpRequest.BodyPublishers.noBody()).build(), HttpResponse.BodyHandlers.ofString());
    }

    @Test
    void serverPageIsForAdministratorsOnly() throws Exception {
        signIn(USER, "Page-User-1");
        assertEquals(403, get("/admin/advance/fragment").statusCode());

        setUp();
        signIn("admin", "TestAdminInitPass#2026");
        HttpResponse<String> fragment = get("/admin/advance/fragment");
        assertEquals(200, fragment.statusCode());
        for (String id : List.of("online-users", "user-details", "bfa-snapshot", "unlock-user-form", "update-card",
                "relay-usage-output", "server-time-output", "websocket-stats-output")) {
            assertTrue(fragment.body().contains("id=\"" + id + "\""), id);
        }
        // As after a plain java -jar: all of them are off, and the page says how to switch them on.
        for (String needed : List.of("data-i18n=\"server.offShare\"", "CC_SHARE_ENABLED=true",
                "data-i18n=\"server.offLinks\"", "CC_LINKS_ENABLED=true", "data-i18n=\"server.offFinding\"",
                "CC_DISCOVERY_ENABLED=true", "start-server.bat")) {
            assertTrue(fragment.body().contains(needed), needed);
        }
        for (String other : List.of("offHeld", "offFindingProxy", "offFindingHere", "offFindingFailed")) {
            assertFalse(fragment.body().contains(other), other);
        }
        assertTrue(fragment.body().contains("signupEnabled="), "server settings must be shown");
        assertFalse(fragment.body().contains("TestAdminInitPass"), "server settings must not show passwords");
    }
}
