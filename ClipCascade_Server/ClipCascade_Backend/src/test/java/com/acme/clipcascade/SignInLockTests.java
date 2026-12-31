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
import java.util.ArrayList;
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
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.AccountKeys;
import com.acme.clipcascade.service.BruteForceProtectionService;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.UserService;
import com.acme.clipcascade.utils.HashingUtility;
import com.acme.clipcascade.utils.KeyForms.Settings;

/**
 * After too many wrong tries the page says how long to wait. It must say so for names that do not
 * exist as well, or the answer would tell which accounts exist.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "CC_P2P_ENABLED=false",
        "CC_BFA_CACHE_ENABLED=false",
        "CC_LOG_BRUTE_FORCE_TRACKER_ENABLED=false",
        "CC_DONATIONS_ENABLED=false",
        "CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026",
        "CC_MAX_ATTEMPTS_PER_IP=3",
        "CC_LOCK_TIMEOUT_SECONDS=300",
        "spring.datasource.url=jdbc:h2:mem:sign_in_lock_test;DB_CLOSE_DELAY=-1"
})
class SignInLockTests {

    private static final Pattern CSRF = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"");
    private static final Pattern LOCK = Pattern.compile("data-lock-minutes=\"(\\d+)\"");
    private static final String RIGHT = "Right-Password-1";

    @LocalServerPort
    private int port;

    @Autowired
    private MessageDigest shaPasswordEncoder;

    @Autowired
    private UserService userService;

    @Autowired
    private FacadeUserService facadeUserService;

    @Autowired
    private AccountKeys accountKeys;

    @Autowired
    private BruteForceProtectionService bruteForceProtectionService;

    @BeforeEach
    void setUp() {
        for (String name : List.of("lan", "minh")) {
            if (!userService.userExists(name)) {
                assertNotNull(facadeUserService.registerUser(new Users(name, hash(RIGHT), RoleConstants.USER)));
            }
            bruteForceProtectionService.removeUser(name);
        }
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, shaPasswordEncoder);
    }

    private HttpResponse<String> signIn(String username, String password) throws Exception {
        return send(username, hash(password));
    }

    private HttpResponse<String> send(String username, String form) throws Exception {
        HttpClient browser = HttpClient.newBuilder().cookieHandler(new CookieManager())
                .followRedirects(HttpClient.Redirect.ALWAYS).build();
        URI login = URI.create("http://localhost:" + port + "/login");
        Matcher csrf = CSRF.matcher(browser.send(HttpRequest.newBuilder(login).build(),
                HttpResponse.BodyHandlers.ofString()).body());
        assertTrue(csrf.find());
        String fields = "username=" + URLEncoder.encode(username, StandardCharsets.UTF_8)
                + "&password=" + form
                + "&_csrf=" + URLEncoder.encode(csrf.group(1), StandardCharsets.UTF_8);
        return browser.send(HttpRequest.newBuilder(login)
                .header("Content-Type", "application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString(fields)).build(), HttpResponse.BodyHandlers.ofString());
    }

    /** What an outsider can compare: the status, the address and the page without its random token. */
    private static String answer(HttpResponse<String> response) {
        return response.statusCode() + " " + response.uri().getRawQuery() + "\n"
                + CSRF.matcher(response.body()).replaceAll("");
    }

    private static boolean locked(HttpResponse<String> response) {
        return LOCK.matcher(response.body()).find();
    }

    @Test
    void aLockedAccountSaysHowLongToWaitAndOldAppsStillSeeARefusal() throws Exception {
        for (int attempt = 1; attempt <= 3; attempt++) {
            assertFalse(locked(signIn("lan", "wrong")), "attempt " + attempt + " is an ordinary refusal");
        }
        HttpResponse<String> refused = signIn("lan", "wrong");
        Matcher lock = LOCK.matcher(refused.body());
        assertTrue(lock.find(), "the page must say that sign-in is blocked for a while");
        // 300 seconds times the scaling factor 2.
        assertEquals("10", lock.group(1));
        assertEquals(200, refused.statusCode());
        assertEquals("/login", refused.uri().getPath());
        assertTrue(refused.body().toLowerCase(Locale.ROOT).contains("bad credentials"), "older apps look for this");
        assertTrue(CSRF.matcher(refused.body()).find());
        // The lock must not become a way to test passwords.
        assertEquals(answer(refused), answer(signIn("lan", RIGHT)));
    }

    @Test
    void namesWithoutAnAccountGetTheSameAnswersAtTheSameTime() throws Exception {
        // As one with a key of its own, because that is what /sign-in-parameters says about a name that nobody has.
        assertTrue(accountKeys.move(accountKeys.find("minh"), new Settings("AAECAwQFBgcICQoLDA0ODw", 1_000_000),
                "v2." + "A".repeat(43), "Nwix7FSfz74", "A".repeat(80)));
        // An older app sends what can never be right. Nothing is guessed with it, so it does not count.
        for (int attempt = 1; attempt <= 6; attempt++) {
            HttpResponse<String> older = signIn("minh", RIGHT);
            assertFalse(locked(older));
            assertEquals(answer(older), answer(signIn("khong.co.ai", RIGHT)));
        }
        String wrong = "v2." + "B".repeat(42) + "A";
        List<String> known = new ArrayList<>();
        List<String> unknown = new ArrayList<>();
        for (int attempt = 1; attempt <= 6; attempt++) {
            known.add(answer(send("minh", wrong)));
            unknown.add(answer(send("khong.co.ai", wrong)));
        }
        assertEquals(known, unknown);
        assertNotEquals(known.get(0), known.get(5), "the lock never showed");
        assertFalse(bruteForceProtectionService.getTracker().containsKey("khong.co.ai"),
                "the administrator's list must not fill up with names nobody has");
    }

    @Test
    void aSuccessfulSignInStartsTheCountAgain() throws Exception {
        signIn("lan", "wrong");
        signIn("lan", "wrong");
        assertEquals("/", signIn("lan", RIGHT).uri().getPath());
        for (int attempt = 1; attempt <= 3; attempt++) {
            assertFalse(locked(signIn("lan", "wrong")));
        }
        assertTrue(locked(signIn("lan", RIGHT)));
    }

    @Test
    void anEmptyNameIsOnlyAnOrdinaryRefusal() throws Exception {
        for (int attempt = 1; attempt <= 5; attempt++) {
            HttpResponse<String> refused = signIn("", "wrong");
            assertFalse(locked(refused));
            assertTrue(refused.body().contains("Bad credentials"));
        }
    }

    @Test
    void madeUpNamesCannotFillTheMemory() {
        for (int attempt = 1; attempt <= 4; attempt++) {
            bruteForceProtectionService.recordAndValidateUnknownName("first");
        }
        assertTrue(bruteForceProtectionService.secondsUntilUnlocked("first") > 0);
        for (int number = 0; number < 10_000; number++) {
            bruteForceProtectionService.recordAndValidateUnknownName("name" + number);
        }
        assertEquals(0, bruteForceProtectionService.secondsUntilUnlocked("first"), "the oldest name is forgotten");
    }
}
