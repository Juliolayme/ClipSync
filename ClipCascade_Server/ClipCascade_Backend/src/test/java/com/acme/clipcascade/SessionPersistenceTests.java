package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.WebSocket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.ObjectMapper;

/**
 * Sign-ins outlive a restart of the server without any setting, and still end when they should.
 * Also covers GET /connected-devices, which counts the live connections of these sign-ins.
 */
class SessionPersistenceTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final ObjectMapper MAPPER = new ObjectMapper();

    @TempDir
    Path folder;

    private ConfigurableApplicationContext server;

    @AfterEach
    void stop() {
        if (server != null) {
            server.close();
            server = null;
        }
    }

    /** Starts the server, again on the same database file. Only names settings a person would set. */
    private void start(String... settings) {
        stop();
        List<String> args = new ArrayList<>(List.of(
                "--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD,
                "--CC_SERVER_DB_URL=jdbc:h2:file:" + folder.resolve("clipcascade").toAbsolutePath()
                        + ";CIPHER=AES;MODE=PostgreSQL"));
        Arrays.stream(settings).map(setting -> "--" + setting).forEach(args::add);
        server = new SpringApplication(ClipCascadeApplication.class).run(args.toArray(String[]::new));
    }

    private String url(String path) {
        return "http://localhost:" + server.getEnvironment().getProperty("local.server.port") + path;
    }

    private JdbcTemplate database() {
        return server.getBean(JdbcTemplate.class);
    }

    private int rows(String condition) {
        return database().queryForObject("SELECT COUNT(*) FROM SPRING_SESSION WHERE " + condition, Integer.class);
    }

    private String newestSignIn() {
        return database().queryForObject("SELECT SESSION_ID FROM SPRING_SESSION WHERE PRINCIPAL_NAME = 'lan' "
                + "ORDER BY CREATION_TIME DESC FETCH FIRST 1 ROW ONLY", String.class);
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    private void addUser(String username) {
        assertNotNull(server.getBean(FacadeUserService.class)
                .registerUser(new Users(username, hash(PASSWORD), RoleConstants.USER)));
    }

    /** One browser or app with its own cookies, which it keeps when the server restarts. */
    private class Device {
        private final HttpClient client = HttpClient.newBuilder()
                .cookieHandler(new CookieManager(null, CookiePolicy.ACCEPT_ALL))
                .followRedirects(HttpClient.Redirect.NEVER).build();
        private final CompletableFuture<Integer> closed = new CompletableFuture<>();

        HttpResponse<String> get(String path) throws Exception {
            return client.send(HttpRequest.newBuilder(URI.create(url(path))).build(), HttpResponse.BodyHandlers.ofString());
        }

        Device signIn(String username) throws Exception {
            return signIn(username, PASSWORD);
        }

        Device signIn(String username, String password) throws Exception {
            Matcher csrf = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"").matcher(get("/login").body());
            assertTrue(csrf.find());
            String form = "username=" + username + "&password=" + hash(password)
                    + "&_csrf=" + URLEncoder.encode(csrf.group(1), StandardCharsets.UTF_8);
            HttpResponse<String> response = client.send(HttpRequest.newBuilder(URI.create(url("/login")))
                    .header("Content-Type", "application/x-www-form-urlencoded")
                    .POST(HttpRequest.BodyPublishers.ofString(form)).build(), HttpResponse.BodyHandlers.ofString());
            assertFalse(response.headers().firstValue("Location").orElse("?error").contains("error"));
            assertTrue(signedIn());
            return this;
        }

        boolean signedIn() throws Exception {
            HttpResponse<String> response = get("/whoami");
            if (response.statusCode() == 200) {
                return true;
            }
            assertEquals(302, response.statusCode(), "an ended sign-in leads to the sign-in page, not to an error");
            assertTrue(response.headers().firstValue("Location").orElse("").contains("/login"));
            return false;
        }

        int send(String method, String path, Map<String, String> body) throws Exception {
            var csrf = MAPPER.readTree(get("/csrf-token").body());
            return client.send(HttpRequest.newBuilder(URI.create(url(path)))
                    .header("Content-Type", "application/json")
                    .header(csrf.get("headerName").asText(), csrf.get("token").asText())
                    .method(method, HttpRequest.BodyPublishers.ofString(MAPPER.writeValueAsString(body)))
                    .build(), HttpResponse.BodyHandlers.ofString()).statusCode();
        }

        Device connect() {
            client.newWebSocketBuilder().buildAsync(URI.create(url("/clipsocket").replace("http", "ws")),
                    new WebSocket.Listener() {
                        @Override
                        public CompletableFuture<?> onClose(WebSocket socket, int code, String reason) {
                            closed.complete(code);
                            return null;
                        }
                    }).join().sendText("CONNECT\naccept-version:1.2\nheart-beat:0,0\n\n\0", true).join();
            return this;
        }

        /** Asks until the server has noticed what just happened. */
        void sees(int devices) throws Exception {
            String body = null;
            for (int i = 0; i < 50; i++) {
                body = get("/connected-devices").body();
                if (body.equals("{\"count\":" + devices + "}")) {
                    return;
                }
                Thread.sleep(100);
            }
            fail("expected " + devices + ", got " + body);
        }
    }

    @Test
    void signInsSurviveRestartsWithoutAnySettingAlsoAfterAnUpgrade() throws Exception {
        // As older versions ran by default: nothing about sessions in the database.
        start("CC_SESSION_PERSISTENCE_ENABLED=false");
        addUser("lan");
        assertEquals(0, database().queryForObject(
                "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE UPPER(TABLE_NAME) = 'SPRING_SESSION'", Integer.class));
        Device old = new Device().signIn("lan");

        start();
        assertFalse(old.signedIn(), "sessions that were only in memory are gone once");
        Device phone = new Device().signIn("lan");

        start();
        assertTrue(phone.signedIn());
        assertTrue(phone.get("/whoami").body().contains("\"lan\""));

        start("CC_SESSION_PERSISTENCE_ENABLED=false");
        assertFalse(phone.signedIn(), "the switch still turns it off");
        start();
        assertFalse(phone.signedIn(), "switching it off and on brings no old sign-in back");
    }

    @Test
    void savedSignInsEndOnRevokePasswordChangeAndSignOut() throws Exception {
        start();
        addUser("lan");
        addUser("minh");
        Device admin = new Device().signIn("admin");
        Device minh = new Device().signIn("minh").connect();

        Device phone = new Device().signIn("lan").connect();
        assertEquals(200, admin.send("DELETE", "/admin/logout-user-session", Map.of("username", "lan")));
        assertFalse(phone.signedIn());
        assertEquals(1008, phone.closed.get(10, TimeUnit.SECONDS));

        Device laptop = new Device().signIn("lan");
        phone = new Device().signIn("lan").connect();
        assertEquals(200, laptop.send("PUT", "/update-password",
                Map.of("currentPassword", hash(PASSWORD), "newPassword", hash("Another-Pass-2027"))));
        assertFalse(phone.signedIn());
        assertFalse(laptop.signedIn());
        assertEquals(1008, phone.closed.get(10, TimeUnit.SECONDS));

        phone = new Device().signIn("lan", "Another-Pass-2027");
        laptop = new Device().signIn("lan", "Another-Pass-2027");
        assertEquals(200, laptop.send("DELETE", "/logout-session", Map.of()));
        start();
        assertFalse(phone.signedIn(), "a revoked sign-in must not come back with a restart");
        assertTrue(minh.signedIn(), "nobody else is signed out");
        assertTrue(admin.signedIn());

        assertEquals(200, admin.send("DELETE", "/admin/logout-all-sessions", Map.of()));
        assertFalse(minh.signedIn());
        assertFalse(admin.signedIn());
    }

    @Test
    void expiredSignInsEndAndAreCleanedUp() throws Exception {
        start();
        addUser("lan");
        Device tablet = new Device().signIn("lan");
        String tabletRow = newestSignIn();
        Device phone = new Device().signIn("lan").connect();
        String phoneRow = newestSignIn();
        Device laptop = new Device().signIn("lan").connect();
        Device browser = new Device().signIn("lan");
        browser.sees(2);
        // Two of them were last used longer ago than they may stay signed in.
        long tooLong = 525960L * 60_000 + 1000;
        assertEquals(2, database().update("UPDATE SPRING_SESSION SET LAST_ACCESS_TIME = LAST_ACCESS_TIME - " + tooLong
                + ", EXPIRY_TIME = EXPIRY_TIME - " + tooLong + " WHERE SESSION_ID IN (?, ?)", tabletRow, phoneRow));

        assertFalse(tablet.signedIn(), "refused at once");
        assertEquals(1008, phone.closed.get(75, TimeUnit.SECONDS), "its open connection is cut within a minute");
        for (int i = 0; i < 700 && rows("SESSION_ID = '" + phoneRow + "'") > 0; i++) {
            Thread.sleep(100);
        }
        assertEquals(0, rows("SESSION_ID = '" + phoneRow + "'"), "the row is removed without anyone asking");
        assertFalse(phone.signedIn());
        assertTrue(laptop.signedIn());
        assertFalse(laptop.closed.isDone());
        browser.sees(1);
    }

    @Test
    void visitorsWhoDoNotSignInLeaveLittleBehind() throws Exception {
        start();
        for (String path : List.of("/health", "/ping", "/assets/css/app.css")) {
            HttpResponse<String> response = new Device().get(path);
            assertEquals(200, response.statusCode(), path);
            assertTrue(response.headers().firstValue("Set-Cookie").isEmpty(), path);
        }
        assertEquals(0, rows("1 = 1"));
        new Device().get("/login");
        assertEquals(1, rows("MAX_INACTIVE_INTERVAL = 86400"));
        new Device().signIn("admin");
        assertEquals(1, rows("MAX_INACTIVE_INTERVAL = 525960 * 60 AND PRINCIPAL_NAME = 'admin'"));
        assertEquals(1, rows("PRINCIPAL_NAME IS NULL"));
    }

    @Test
    void aSessionWithoutTimeLimitStaysAndCookieSettingsApply() throws Exception {
        start("CC_SESSION_TIMEOUT=0");
        Device phone = new Device().signIn("admin");
        assertTrue(phone.signedIn());
        assertEquals(1, rows("MAX_INACTIVE_INTERVAL < 0 AND PRINCIPAL_NAME = 'admin'"));

        start("server.servlet.session.cookie.secure=true");
        String cookie = new Device().get("/login").headers().firstValue("Set-Cookie").orElse("");
        assertTrue(cookie.startsWith("JSESSIONID=") && cookie.contains("; Secure") && cookie.contains("; HttpOnly"), cookie);
    }

    @Test
    void aSavedSessionThatCannotBeReadLeadsToTheSignInPage() throws Exception {
        start();
        Device phone = new Device().signIn("admin");
        database().update("UPDATE SPRING_SESSION_ATTRIBUTES SET ATTRIBUTE_BYTES = ?", (Object) new byte[] { 1, 2, 3 });
        assertFalse(phone.signedIn());
        phone.signIn("admin");
    }

    @Test
    void connectedDevicesCountsOnlyTheOtherConnectionsOfTheSameUser() throws Exception {
        start("CC_SESSION_PERSISTENCE_ENABLED=false");
        addUser("lan");
        addUser("minh");
        HttpResponse<String> refused = new Device().get("/connected-devices");
        assertEquals(302, refused.statusCode());

        Device browser = new Device().signIn("lan");
        browser.sees(0);
        new Device().signIn("lan").connect();
        new Device().signIn("lan").connect();
        new Device().signIn("minh").connect();
        browser.sees(2);
        browser.connect().sees(2); // Not itself.
        Device minh = new Device().signIn("minh");
        minh.sees(1);
        HttpResponse<String> answer = browser.get("/connected-devices");
        assertEquals("{\"count\":2}", answer.body());
        assertEquals("no-store", answer.headers().firstValue("Cache-Control").orElse(""));
        assertEquals(200, browser.send("DELETE", "/logout-session", Map.of()));
        new Device().signIn("lan").sees(0);
        minh.sees(1);
    }
}
