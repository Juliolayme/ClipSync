package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.HttpCookie;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.sql.Connection;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import javax.sql.DataSource;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;

/** Signing a phone in with a code from the computer, on a running server, see docs/v1/LINK.md. */
class DeviceLinkTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final String BOX = "Qm94".repeat(40);
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final SecureRandom RANDOM = new SecureRandom();

    private ConfigurableApplicationContext server;
    private boolean persistent;

    @AfterEach
    void stop() {
        if (server != null) {
            server.close();
        }
    }

    private void start(boolean persistent, String... settings) {
        this.persistent = persistent;
        List<String> args = new ArrayList<>(List.of(
                "--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD,
                "--CC_SESSION_PERSISTENCE_ENABLED=" + persistent,
                "--CC_SERVER_DB_URL=jdbc:h2:mem:links" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL"));
        Arrays.stream(settings).map(setting -> "--" + setting).forEach(args::add);
        server = new SpringApplication(ClipCascadeApplication.class).run(args.toArray(String[]::new));
        for (String username : List.of("lan", "minh")) {
            assertNotNull(server.getBean(FacadeUserService.class)
                    .registerUser(new Users(username, hash(PASSWORD), RoleConstants.USER)));
        }
    }

    private String url(String path) {
        return "http://localhost:" + server.getEnvironment().getProperty("local.server.port") + path;
    }

    private JdbcTemplate database() {
        return server.getBean(JdbcTemplate.class);
    }

    /** Stored sessions, always 0 when they are only in memory. */
    private int rows(String condition) {
        return !persistent ? 0
                : database().queryForObject("SELECT COUNT(*) FROM SPRING_SESSION WHERE " + condition, Integer.class);
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    private static String secret() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return b64u(bytes);
    }

    private static String b64u(byte[] bytes) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    private static String json(Object value) throws Exception {
        return MAPPER.writeValueAsString(value);
    }

    /** One computer, phone or browser with its own cookies. */
    private class App {
        private final CookieManager cookies = new CookieManager(null, CookiePolicy.ACCEPT_ALL);
        private final HttpClient client = HttpClient.newBuilder().cookieHandler(cookies)
                .version(HttpClient.Version.HTTP_1_1).followRedirects(HttpClient.Redirect.NEVER).build();

        HttpResponse<String> call(String method, String path, String body, String... headers) throws Exception {
            HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(url(path)))
                    .method(method, body == null ? HttpRequest.BodyPublishers.noBody() : HttpRequest.BodyPublishers.ofString(body));
            if (headers.length > 0) {
                request.headers(headers);
            }
            return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
        }

        HttpResponse<String> get(String path) throws Exception {
            return call("GET", path, null);
        }

        App signIn(String username) throws Exception {
            return signIn(username, PASSWORD);
        }

        App signIn(String username, String password) throws Exception {
            Matcher csrf = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"").matcher(get("/login").body());
            assertTrue(csrf.find());
            call("POST", "/login", "username=" + username + "&password=" + hash(password)
                    + "&_csrf=" + URLEncoder.encode(csrf.group(1), StandardCharsets.UTF_8),
                    "Content-Type", "application/x-www-form-urlencoded");
            assertTrue(signedIn());
            return this;
        }

        boolean signedIn() throws Exception {
            return get("/whoami").statusCode() == 200;
        }

        String[] csrf() throws Exception {
            JsonNode csrf = MAPPER.readTree(get("/csrf-token").body());
            return new String[] { "Content-Type", "application/json",
                    csrf.get("headerName").asText(), csrf.get("token").asText() };
        }

        /** As the apps do when they are signed in. */
        HttpResponse<String> send(String method, String path, Object body) throws Exception {
            return call(method, path, body == null ? null : json(body), csrf());
        }

        /** As a phone does that is not signed in yet. */
        HttpResponse<String> tell(String path, Object body) throws Exception {
            return call("POST", path, json(body), "Content-Type", "application/json", "X-ClipCascade-Link", "1");
        }

        String session() {
            return cookies.getCookieStore().getCookies().stream().filter(cookie -> cookie.getName().equals("JSESSIONID"))
                    .map(HttpCookie::getValue).findFirst().orElse(null);
        }
    }

    /** A code on a computer and the phone that scanned it. */
    private class Link {
        final App computer;
        final App phone = new App();
        final String claimKey = secret();
        final String verifier;
        final String ticket = secret();
        final String path;
        String number;

        Link(App computer) throws Exception {
            this.computer = computer;
            this.verifier = b64u(MessageDigest.getInstance("SHA-256").digest(Base64.getUrlDecoder().decode(claimKey)));
            HttpResponse<String> created = computer.send("POST", "/device-links", Map.of("verifier", verifier, "box", BOX));
            assertEquals(201, created.statusCode());
            JsonNode answer = MAPPER.readTree(created.body());
            assertEquals(120, answer.get("expiresInSeconds").asInt());
            assertTrue(answer.get("id").asText().matches("[A-Za-z0-9_-]{22}"));
            path = "/device-links/" + answer.get("id").asText();
        }

        Map<String, String> scan() {
            return Map.of("claimKey", claimKey, "ticket", ticket, "name", "RMX3301", "kind", "android");
        }

        Link claimed() throws Exception {
            HttpResponse<String> claimed = phone.tell(path + "/claim", scan());
            assertEquals(200, claimed.statusCode());
            number = MAPPER.readTree(claimed.body()).get("number").asText();
            assertEquals(60, MAPPER.readTree(claimed.body()).get("expiresInSeconds").asInt());
            return this;
        }

        Link approved() throws Exception {
            claimed();
            assertEquals(204, computer.send("POST", path + "/approve", Map.of("number", number)).statusCode());
            return this;
        }

        HttpResponse<String> finish() throws Exception {
            return phone.tell(path + "/finish", Map.of("ticket", ticket));
        }

        String state() throws Exception {
            return MAPPER.readTree(computer.get(path).body()).get("state").asText();
        }
    }

    private static void leavesNoSession(HttpResponse<?> response) {
        assertTrue(response.headers().firstValue("Set-Cookie").isEmpty(), response.uri() + " set a cookie");
        assertTrue(response.headers().firstValue("Location").isEmpty(), response.uri() + " redirected");
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void aPhoneSignsInAfterAYesOnTheComputer(boolean persistent) throws Exception {
        start(persistent);
        App computer = new App().signIn("lan");
        assertEquals(MAPPER.readTree("{\"version\":1,\"contents\":[1,2]}"), MAPPER.readTree(computer.get("/device-links").body()));
        Link link = new Link(computer);
        int before = rows("1 = 1");
        assertEquals("{\"state\":\"waiting\"}", computer.get(link.path).body());
        assertEquals(410, link.finish().statusCode(), "nobody claimed it yet");

        link.claimed();
        assertEquals(MAPPER.readTree("{\"state\":\"claimed\",\"name\":\"RMX3301\",\"kind\":\"android\",\"number\":\""
                + link.number + "\"}"), MAPPER.readTree(computer.get(link.path).body()));
        HttpResponse<String> waiting = link.finish();
        assertEquals(202, waiting.statusCode());
        assertEquals("{\"state\":\"waiting\"}", waiting.body());
        leavesNoSession(waiting);
        String wrong = link.number.equals("0000") ? "0001" : "0000";
        assertEquals(409, computer.send("POST", link.path + "/approve", Map.of("number", wrong)).statusCode());
        assertEquals(202, link.finish().statusCode());
        assertEquals(204, computer.send("POST", link.path + "/approve", Map.of("number", link.number)).statusCode());
        assertEquals("approved", link.state());
        assertEquals(before, rows("1 = 1"), "no session before the sign-in");

        database().update("UPDATE user_info SET last_login = 0, last_login_ip = NULL WHERE username = 'lan'");
        HttpResponse<String> finished = link.finish();
        assertEquals(200, finished.statusCode());
        assertEquals("application/json", finished.headers().firstValue("Content-Type").orElse(""));
        assertTrue(finished.headers().firstValue("Cache-Control").orElse("").contains("no-store"));
        assertEquals(MAPPER.readTree(json(Map.of("username", "lan", "box", BOX))), MAPPER.readTree(finished.body()));
        assertEquals(MAPPER.readTree("{\"username\":\"lan\",\"role\":\"USER\"}"),
                MAPPER.readTree(link.phone.get("/whoami").body()));
        assertNotEquals(computer.session(), link.phone.session());
        assertEquals("done", link.state());
        assertEquals(410, link.finish().statusCode(), "only once");
        assertTrue(link.phone.signedIn());
        assertEquals(1, database().queryForObject("SELECT COUNT(*) FROM user_info WHERE username = 'lan' "
                + "AND last_login > 0 AND last_login_ip IS NOT NULL AND failed_login_attempts = 0", Integer.class));
        assertEquals(before + (persistent ? 1 : 0), rows("1 = 1"));
        assertEquals(persistent ? 2 : 0, rows("PRINCIPAL_NAME = 'lan' AND MAX_INACTIVE_INTERVAL = 525960 * 60"),
                "stays signed in as long as after the sign-in page");

        // A login of its own in every way.
        assertEquals("gone", MAPPER.readTree(link.phone.get(link.path).body()).get("state").asText());
        assertEquals(302, computer.send("POST", "/logout", Map.of()).statusCode());
        assertTrue(link.phone.signedIn());
        assertEquals(200, new App().signIn("lan").send("DELETE", "/logout-session", null).statusCode());
        assertFalse(link.phone.signedIn(), "signing out everywhere finds it");
    }

    /** 65 bytes that begin with 4. To the server they are only letters. */
    private static String publicKey() {
        byte[] key = new byte[65];
        RANDOM.nextBytes(key);
        key[0] = 4;
        return b64u(key);
    }

    /** Content v 2: the box is made only after the yes, for the key of the phone that asked. */
    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void theBoxCanBeMadeAfterTheYes(boolean persistent) throws Exception {
        start(persistent);
        App computer = new App().signIn("lan");
        String claimKey = secret();
        String verifier = b64u(MessageDigest.getInstance("SHA-256").digest(Base64.getUrlDecoder().decode(claimKey)));
        for (Map<String, Object> bad : List.<Map<String, Object>>of(Map.of("v", 2, "verifier", verifier, "box", BOX),
                Map.of("v", 3, "verifier", verifier), Map.of("v", 1, "verifier", verifier), Map.of("v", 2))) {
            assertEquals(400, computer.send("POST", "/device-links", bad).statusCode(), bad.toString());
        }
        HttpResponse<String> created = computer.send("POST", "/device-links", Map.of("v", 2, "verifier", verifier));
        assertEquals(201, created.statusCode());
        String path = "/device-links/" + MAPPER.readTree(created.body()).get("id").asText();

        // An app that does not know this content says that it has to be updated. The code stays as it was.
        App phone = new App();
        String ticket = secret();
        Map<String, String> scan = Map.of("claimKey", claimKey, "ticket", ticket, "name", "RMX3301", "kind", "android");
        for (int attempt = 0; attempt < 7; attempt++) {
            assertEquals(403, phone.tell(path + "/claim", scan).statusCode());
        }
        assertEquals("{\"state\":\"waiting\"}", computer.get(path).body());
        Map<String, String> withKey = new HashMap<>(scan);
        for (String bad : List.of("", "B".repeat(86), publicKey().replaceFirst("B", "C"), publicKey() + "A")) {
            withKey.put("publicKey", bad);
            assertEquals(400, phone.tell(path + "/claim", withKey).statusCode());
        }
        String phoneKey = publicKey();
        withKey.put("publicKey", phoneKey);
        HttpResponse<String> claimed = phone.tell(path + "/claim", withKey);
        assertEquals(200, claimed.statusCode());
        assertEquals(claimed.body(), phone.tell(path + "/claim", withKey).body());
        String number = MAPPER.readTree(claimed.body()).get("number").asText();
        assertEquals(MAPPER.valueToTree(Map.of("state", "claimed", "name", "RMX3301", "kind", "android", "number", number,
                "publicKey", phoneKey)), MAPPER.readTree(computer.get(path).body()));

        String computerKey = publicKey();
        assertEquals(409, computer.send("POST", path + "/approve", Map.of("number", number)).statusCode(), "a yes without a box");
        assertEquals(400, computer.send("POST", path + "/approve", Map.of("number", number, "box", BOX)).statusCode());
        assertEquals(202, phone.tell(path + "/finish", Map.of("ticket", ticket)).statusCode());
        assertEquals(204, computer.send("POST", path + "/approve",
                Map.of("number", number, "publicKey", computerKey, "box", BOX)).statusCode());
        assertEquals(204, computer.send("POST", path + "/approve",
                Map.of("number", number, "publicKey", publicKey(), "box", BOX + "AAAA")).statusCode(), "a second yes");
        HttpResponse<String> finished = phone.tell(path + "/finish", Map.of("ticket", ticket));
        assertEquals(MAPPER.valueToTree(Map.of("username", "lan", "publicKey", computerKey, "box", BOX)),
                MAPPER.readTree(finished.body()));
        assertTrue(phone.signedIn());

        // A phone that knows both kinds and a code of the older kind.
        Link link = new Link(computer);
        Map<String, String> both = new HashMap<>(link.scan());
        both.put("publicKey", phoneKey);
        link.number = MAPPER.readTree(link.phone.tell(link.path + "/claim", both).body()).get("number").asText();
        assertFalse(computer.get(link.path).body().contains("publicKey"));
        assertEquals(409, computer.send("POST", link.path + "/approve",
                Map.of("number", link.number, "publicKey", computerKey, "box", BOX)).statusCode());
        assertEquals(204, computer.send("POST", link.path + "/approve", Map.of("number", link.number)).statusCode());
        assertEquals(MAPPER.valueToTree(Map.of("username", "lan", "box", BOX)), MAPPER.readTree(link.finish().body()));
    }

    @Test
    void thePhoneCanLeave() throws Exception {
        start(true);
        App computer = new App().signIn("lan");
        Link link = new Link(computer);
        Map<String, String> ticket = Map.of("ticket", link.ticket);
        assertEquals(410, link.phone.tell(link.path + "/leave", ticket).statusCode());
        assertEquals("waiting", link.state());
        link.claimed();
        assertEquals(410, link.phone.tell(link.path + "/leave", Map.of("ticket", secret())).statusCode());
        assertEquals("claimed", link.state());
        int before = rows("1 = 1");
        HttpResponse<String> left = link.phone.tell(link.path + "/leave", ticket);
        assertEquals(204, left.statusCode());
        leavesNoSession(left);
        assertEquals(MAPPER.readTree("{\"state\":\"gone\",\"reason\":\"left\"}"), MAPPER.readTree(computer.get(link.path).body()));
        assertEquals("{\"state\":\"gone\"}", new App().signIn("lan").get(link.path).body());
        assertEquals(409, computer.send("POST", link.path + "/approve", Map.of("number", link.number)).statusCode());
        assertEquals(410, link.finish().statusCode());
        assertEquals(204, link.phone.tell(link.path + "/leave", ticket).statusCode());

        link = new Link(computer).approved();
        assertEquals(204, link.phone.tell(link.path + "/leave", Map.of("ticket", link.ticket)).statusCode());
        assertEquals(410, link.finish().statusCode());
        link = new Link(computer).approved();
        assertEquals(200, link.finish().statusCode());
        assertEquals(410, link.phone.tell(link.path + "/leave", Map.of("ticket", link.ticket)).statusCode());
        assertEquals("done", link.state());
        assertTrue(link.phone.signedIn());
        assertEquals(before + 2, rows("1 = 1"), "the browser that looked and the last phone");
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void theNewSessionIsNeverOneThatWasThereBefore(boolean persistent) throws Exception {
        start(persistent);
        App computer = new App().signIn("lan");
        for (boolean signedIn : new boolean[] { false, true }) {
            Link link = new Link(computer).approved();
            if (signedIn) {
                link.phone.signIn("minh");
            } else {
                link.phone.get("/login");
            }
            String old = link.phone.session();
            assertNotNull(old);
            assertEquals(200, link.finish().statusCode());
            assertNotEquals(old, link.phone.session());
            assertTrue(link.phone.get("/whoami").body().contains("\"lan\""));
            HttpResponse<String> withOldCookie = new App().call("GET", "/whoami", null, "Cookie", "JSESSIONID=" + old);
            assertEquals(302, withOldCookie.statusCode());
        }
    }

    private interface Ending {
        HttpResponse<String> run(App computer) throws Exception;
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void aLinkEndsWithTheLoginThatMadeIt(boolean persistent) throws Exception {
        start(persistent);
        App admin = new App().signIn("admin");
        String newPassword = "Another-Pass-2027";
        Map<String, Ending> endings = new LinkedHashMap<>();
        endings.put("signed out", computer -> computer.send("POST", "/logout", Map.of()));
        endings.put("signed out everywhere", computer -> new App().signIn("lan").send("DELETE", "/logout-session", null));
        endings.put("signed out by the administrator",
                computer -> admin.send("DELETE", "/admin/logout-user-session", Map.of("username", "lan")));
        endings.put("switched off", computer -> {
            admin.send("PUT", "/admin/toggle-user-status", Map.of("username", "lan", "enabled", "false"));
            return admin.send("PUT", "/admin/toggle-user-status", Map.of("username", "lan", "enabled", "true"));
        });
        endings.put("password changed", computer -> {
            HttpResponse<String> changed = computer.send("PUT", "/update-password",
                    Map.of("currentPassword", hash(PASSWORD), "newPassword", hash(newPassword)));
            admin.send("PUT", "/admin/update-user-password", Map.of("username", "lan", "newPassword", hash(PASSWORD)));
            return changed;
        });
        endings.put("deleted", computer -> admin.send("DELETE", "/admin/delete-user", Map.of("username", "lan")));
        for (var ending : endings.entrySet()) {
            App computer = new App().signIn("lan");
            Link link = new Link(computer).approved();
            Link others = new Link(new App().signIn("minh")).approved();
            int status = ending.getValue().run(computer).statusCode();
            assertTrue(status == 200 || status == 302, ending.getKey() + ": " + status);
            HttpResponse<String> refused = link.finish();
            assertEquals(410, refused.statusCode(), ending.getKey());
            leavesNoSession(refused);
            assertEquals(410, link.phone.tell(link.path + "/claim", link.scan()).statusCode(), ending.getKey());
            assertEquals(0, rows("PRINCIPAL_NAME = 'lan'"), ending.getKey());
            assertEquals(200, others.finish().statusCode(), "nobody else loses a link");
        }

        Link link = new Link(new App().signIn("minh")).approved();
        assertEquals(200, admin.send("DELETE", "/admin/logout-all-sessions", null).statusCode());
        assertEquals(410, link.finish().statusCode());
        assertEquals(0, rows("PRINCIPAL_NAME IS NOT NULL"));
    }

    /** What the server is not told about, so that only the check at the last moment can notice it. */
    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void atTheLastMomentTheComputerMustBeSignedInAndTheAccountAllowed(boolean persistent) throws Exception {
        start(persistent);
        Link link = new Link(new App().signIn("lan")).approved();
        database().update("UPDATE users SET enabled = FALSE WHERE username = 'lan'");
        HttpResponse<String> refused = link.finish();
        assertEquals(410, refused.statusCode());
        leavesNoSession(refused);
        assertEquals("gone", link.state());
        database().update("UPDATE users SET enabled = TRUE WHERE username = 'lan'");
        assertEquals(410, link.finish().statusCode(), "it does not come back");

        if (persistent) {
            Link expired = new Link(new App().signIn("minh")).approved();
            assertEquals(1, database().update("UPDATE SPRING_SESSION SET LAST_ACCESS_TIME = 1, EXPIRY_TIME = 1 "
                    + "WHERE PRINCIPAL_NAME = 'minh'"));
            assertEquals(410, expired.finish().statusCode());
            assertEquals(0, rows("PRINCIPAL_NAME = 'minh' AND EXPIRY_TIME > 1"));
        }
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void signingOutEverywhereAlsoEndsASessionThatIsJustBeingMade(boolean persistent) throws Exception {
        start(persistent);
        App laptop = new App().signIn("lan");
        Link link = new Link(new App().signIn("lan")).approved();
        String[] csrf = laptop.csrf();
        // Without a change, such as in the second of the last sign-in, nothing would be written.
        database().update("UPDATE user_info SET last_login = 0 WHERE username = 'lan'");
        CompletableFuture<Integer> phone;
        try (Connection busy = server.getBean(DataSource.class).getConnection(); Statement statement = busy.createStatement()) {
            // The phone's sign-in now waits at its last step before the session is stored.
            busy.setAutoCommit(false);
            assertEquals(1, statement.executeUpdate("UPDATE user_info SET notes = 'busy' WHERE username = 'lan'"));
            phone = CompletableFuture.supplyAsync(() -> after(1, () -> link.finish().statusCode()));
            Thread.sleep(300);
            assertEquals("approved", link.state());
            assertEquals(200, laptop.call("DELETE", "/logout-session", null, csrf).statusCode());
            assertFalse(phone.isDone());
            busy.rollback();
            busy.setAutoCommit(true);
        }
        phone.get();
        assertFalse(link.phone.signedIn());
        assertEquals(0, rows("PRINCIPAL_NAME = 'lan'"));
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void noPhoneSlipsInWhileEverybodyIsSignedOut(boolean persistent) throws Exception {
        start(persistent);
        int letIn = 0;
        for (int round = 0; round < 40; round++) {
            App laptop = new App().signIn("lan");
            Link link = new Link(new App().signIn("lan")).approved();
            String[] csrf = laptop.csrf();
            CompletableFuture<Integer> phone = CompletableFuture.supplyAsync(() -> after(8, () -> link.finish().statusCode()));
            CompletableFuture<Integer> signOut = CompletableFuture.supplyAsync(
                    () -> after(8, () -> laptop.call("DELETE", "/logout-session", null, csrf).statusCode()));
            assertEquals(200, signOut.get());
            int status = phone.get();
            assertTrue(status == 200 || status == 410, "answered " + status);
            letIn += status == 200 ? 1 : 0;
            assertFalse(link.phone.signedIn(), "round " + round + ", answered " + status);
            assertEquals(0, rows("PRINCIPAL_NAME = 'lan'"));
        }
        LoggerFactory.getLogger(getClass()).info("{} of 40 phones were let in first", letIn);
    }

    private static int after(int upToMilliseconds, Callable<Integer> action) {
        try {
            TimeUnit.MICROSECONDS.sleep(ThreadLocalRandom.current().nextInt(upToMilliseconds * 1000));
            return action.call();
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    @Test
    void ofTwoPhonesOnlyOneIsLetInAndWrongKeysEndTheLink() throws Exception {
        start(true);
        Link link = new Link(new App().signIn("lan"));
        for (int round = 0; round < 20; round++) {
            Link raced = new Link(link.computer);
            Map<String, String> thief = new HashMap<>(raced.scan());
            thief.put("ticket", secret());
            CompletableFuture<Integer> second = CompletableFuture.supplyAsync(
                    () -> after(1, () -> new App().tell(raced.path + "/claim", thief).statusCode()));
            int first = after(1, () -> raced.phone.tell(raced.path + "/claim", raced.scan()).statusCode());
            assertEquals(List.of(200, 409), Stream.of(first, second.get()).sorted().toList());
        }
        assertEquals(410, link.phone.tell(link.path + "/claim", link.scan()).statusCode(), "replaced");

        Link guarded = new Link(link.computer).claimed();
        Map<String, String> guess = new HashMap<>(guarded.scan());
        guess.put("claimKey", secret());
        int before = rows("1 = 1");
        for (int i = 0; i < 5; i++) {
            HttpResponse<String> refused = new App().tell(guarded.path + "/claim", guess);
            assertEquals(403, refused.statusCode());
            leavesNoSession(refused);
        }
        assertEquals(410, new App().tell(guarded.path + "/claim", guess).statusCode());
        assertEquals(410, guarded.finish().statusCode());
        assertEquals("gone", guarded.state());
        assertEquals(before, rows("1 = 1"));
    }

    @Test
    void otherLoginsCannotTouchALinkAndTheComputerCanSayNo() throws Exception {
        start(true);
        Link link = new Link(new App().signIn("lan")).claimed();
        for (String username : List.of("lan", "minh", "admin")) {
            App other = new App().signIn(username);
            assertEquals("{\"state\":\"gone\"}", other.get(link.path).body());
            assertEquals(409, other.send("POST", link.path + "/approve", Map.of("number", link.number)).statusCode());
            assertEquals(204, other.send("DELETE", link.path, null).statusCode());
        }
        assertEquals("claimed", link.state());
        assertEquals("{\"state\":\"gone\"}", link.computer.get("/device-links/unknown").body());
        assertEquals(204, link.computer.send("DELETE", "/device-links/unknown", null).statusCode());

        assertEquals(204, link.computer.send("DELETE", link.path, null).statusCode());
        assertEquals("gone", link.state());
        HttpResponse<String> refused = link.finish();
        assertEquals(410, refused.statusCode());
        leavesNoSession(refused);
    }

    @Test
    void namesAreCleanedAndShownSafely() throws Exception {
        start(true);
        App computer = new App().signIn("lan");
        for (var expected : Map.of(
                "  Điện\\u0000 thoại\\n\\u0007của Lan ", "Điện thoạicủa Lan",
                "x".repeat(200), "x".repeat(64),
                "\\r\\n ", "android",
                "half \\ud83d", "half \ud83d",
                "<b>1</b>", "<b>1</b>").entrySet()) {
            Link link = new Link(computer);
            HttpResponse<String> claimed = link.phone.call("POST", link.path + "/claim",
                    "{\"claimKey\":\"" + link.claimKey + "\",\"ticket\":\"" + link.ticket + "\",\"kind\":\"android\",\"name\":\""
                            + expected.getKey() + "\"}",
                    "Content-Type", "application/json;charset=UTF-8", "X-ClipCascade-Link", "1");
            assertEquals(200, claimed.statusCode(), expected.getKey());
            HttpResponse<String> status = computer.get(link.path);
            assertEquals(expected.getValue(), MAPPER.readTree(status.body()).get("name").asText());
            assertTrue(status.headers().firstValue("Content-Type").orElse("").startsWith("application/json"));
        }
    }

    @Test
    void tooManyLinksOfOneUserAreRefused() throws Exception {
        start(true);
        List<App> computers = new ArrayList<>();
        for (int i = 0; i < 11; i++) {
            computers.add(new App().signIn("lan"));
        }
        for (App computer : computers.subList(0, 10)) {
            new Link(computer);
        }
        Map<String, String> body = Map.of("verifier", secret(), "box", BOX);
        assertEquals(429, computers.get(10).send("POST", "/device-links", body).statusCode());
        assertEquals(201, computers.get(3).send("POST", "/device-links", body).statusCode());
        assertEquals(201, new App().signIn("minh").send("POST", "/device-links", body).statusCode());
    }

    @Test
    void webPagesAndNonsenseGetNothingFromThePublicAddresses() throws Exception {
        start(true);
        Link link = new Link(new App().signIn("lan"));
        String good = json(link.scan());
        String[] asApp = { "Content-Type", "application/json", "X-ClipCascade-Link", "1" };
        int before = rows("1 = 1");
        List<HttpResponse<String>> refused = new ArrayList<>();
        String encoded = link.path.replace("/device-links/", "/%64evice-links/");
        for (String path : List.of(link.path + "/claim", encoded + "/claim", link.path + "/%63laim", link.path + "/finish",
                link.path + "/fini%73h", link.path + "/leave", encoded + "/l%65ave")) {
            App phone = new App();
            // What a form or a script of another site can send without asking first, and that question itself.
            for (HttpResponse<String> response : List.of(
                    phone.call("POST", path, good, "Content-Type", "application/json"),
                    phone.call("POST", path, good, "Content-Type", "text/plain"),
                    phone.call("POST", path, "a=b", "Content-Type", "application/x-www-form-urlencoded"),
                    phone.call("POST", path, good, "Content-Type", "application/json", "X-ClipCascade-Link", "yes"),
                    phone.call("POST", path, good, "Content-Type", "application/json", "X-ClipCascade-Link", "1",
                            "Sec-Fetch-Site", "same-origin"))) {
                assertEquals(400, response.statusCode(), path);
                refused.add(response);
            }
            HttpResponse<String> question = phone.call("OPTIONS", path, null, "Origin", "https://evil.example",
                    "Access-Control-Request-Method", "POST", "Access-Control-Request-Headers", "x-clipcascade-link,content-type");
            assertEquals(405, question.statusCode());
            refused.add(question);
            for (String method : List.of("GET", "HEAD", "PUT", "DELETE")) {
                HttpResponse<String> response = phone.call(method, path, null, asApp);
                assertEquals(405, response.statusCode(), method);
                refused.add(response);
            }
            for (String type : List.of("text/plain", "application/jsonp", "nonsense")) {
                HttpResponse<String> response = phone.call("POST", path, good, "Content-Type", type, "X-ClipCascade-Link", "1");
                assertEquals(415, response.statusCode(), type);
                refused.add(response);
            }
            HttpResponse<String> noType = phone.call("POST", path, good, "X-ClipCascade-Link", "1");
            assertEquals(415, noType.statusCode());
            refused.add(noType);
            for (String nonsense : List.of("", "null", "7", "[]", "{", "{\"ticket\":\"SECRET", "[".repeat(5_000), "{}",
                    "{\"claimKey\":1,\"ticket\":{}}", good.replace(link.ticket, "x"), good.replace(link.ticket, link.ticket + "="))) {
                HttpResponse<String> response = phone.call("POST", path, nonsense, asApp);
                assertEquals(400, response.statusCode(), nonsense);
                refused.add(response);
            }
            HttpResponse<String> long_ = phone.call("POST", path, good + " ".repeat(8193 - good.length()), asApp);
            assertEquals(413, long_.statusCode());
            refused.add(long_);
        }
        HttpResponse<String> strangeKind = new App().call("POST", link.path + "/claim", good.replace("android", "toaster"), asApp);
        assertEquals(400, strangeKind.statusCode());
        refused.add(strangeKind);
        refused.add(new App().tell("/device-links/" + "A".repeat(22) + "/claim", link.scan()));
        assertEquals(410, refused.get(refused.size() - 1).statusCode());
        refused.add(new App().tell("/device-links/%E1%BA%BF/finish", Map.of("ticket", link.ticket)));
        assertEquals(410, refused.get(refused.size() - 1).statusCode());
        for (HttpResponse<String> response : refused) {
            leavesNoSession(response);
            assertEquals("", response.body());
            assertTrue(response.headers().map().keySet().stream().noneMatch(name -> name.toLowerCase().startsWith("access-control")));
        }
        assertEquals(before, rows("1 = 1"), "nobody left a session behind");
        assertEquals("waiting", link.state(), "and the link still works");
        assertEquals(200, new App().call("POST", encoded + "/%63laim", good + " ".repeat(8192 - good.length()), asApp).statusCode());
    }

    @Test
    void everythingElseNeedsASignInAndAToken() throws Exception {
        start(true);
        Link link = new Link(new App().signIn("lan")).claimed();
        String[] asApp = { "Content-Type", "application/json", "X-ClipCascade-Link", "1" };
        String number = json(Map.of("number", link.number));
        for (String path : List.of("/device-links", "/%64evice-links", link.path, link.path + "/", link.path + "/claim/x",
                link.path + "/approve/claim/x", "/device-links/claim", "/link/x", "/link/device-links")) {
            HttpResponse<String> response = new App().call("GET", path, null, asApp);
            assertEquals(302, response.statusCode(), path);
            assertTrue(response.headers().firstValue("Location").orElse("").endsWith("/login"), path);
        }
        for (String path : List.of("/device-links", link.path + "/approve", link.path + "/%61pprove", "/%64evice-links")) {
            int status = new App().call("POST", path, number, asApp).statusCode();
            assertTrue(status == 302 || status == 403, path + ": " + status);
        }
        for (String path : List.of(link.path + "/x%2Fclaim", link.path + "/approve;/claim", link.path + "/approve/%2e%2e/claim",
                link.path + "//claim", link.path + "/approve%00/claim")) {
            int status = new App().call("POST", path, number, asApp).statusCode();
            assertTrue(status == 400 || status == 302 || status == 403, path + ": " + status);
        }
        // Signed in, but the request could come from another site.
        assertNotEquals(204, link.computer.call("POST", link.path + "/approve", number, asApp).statusCode());
        assertNotEquals(204, link.computer.call("DELETE", link.path, null, asApp).statusCode());
        assertNotEquals(201, link.computer.call("POST", "/device-links",
                json(Map.of("verifier", secret(), "box", BOX)), asApp).statusCode());
        assertEquals("claimed", link.state());

        App computer = link.computer;
        for (Object body : List.of(Map.of(), List.of(), Map.of("verifier", secret()), Map.of("box", BOX),
                Map.of("verifier", "short", "box", BOX), Map.of("verifier", secret(), "box", "not base64!".repeat(9)),
                Map.of("verifier", secret(), "box", ""))) {
            assertEquals(400, computer.send("POST", "/device-links", body).statusCode());
        }
        assertEquals(413, computer.send("POST", "/device-links",
                Map.of("verifier", secret(), "box", "A".repeat(8200))).statusCode());
        assertEquals(409, computer.send("POST", link.path + "/approve", Map.of()).statusCode());
        assertEquals("claimed", link.state(), "an unusable request replaces nothing");
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void nothingSecretIsLogged(boolean persistent) throws Exception {
        start(persistent);
        Logger root = (Logger) LoggerFactory.getLogger(Logger.ROOT_LOGGER_NAME);
        Logger own = (Logger) LoggerFactory.getLogger("com.acme.clipcascade");
        Level level = own.getLevel();
        ListAppender<ILoggingEvent> log = new ListAppender<>();
        log.start();
        root.addAppender(log);
        own.setLevel(Level.TRACE);
        List<String> secrets = new ArrayList<>();
        try {
            Link link = new Link(new App().signIn("lan")).approved();
            link.phone.call("POST", link.path + "/finish", "{\"ticket\":\"" + link.ticket,
                    "Content-Type", "application/json", "X-ClipCascade-Link", "1");
            assertEquals(200, link.finish().statusCode());
            assertEquals(410, link.finish().statusCode());
            Link refused = new Link(link.computer).claimed();
            refused.computer.send("DELETE", refused.path, null);
            Link left = new Link(link.computer).claimed();
            assertEquals(204, left.phone.tell(left.path + "/leave", Map.of("ticket", left.ticket)).statusCode());
            for (Link used : List.of(link, refused, left)) {
                secrets.addAll(List.of(used.claimKey, used.ticket, used.verifier, used.path.substring("/device-links/".length()), BOX));
            }
            secrets.add(link.phone.session());
        } finally {
            root.detachAppender(log);
            own.setLevel(level);
        }
        for (ILoggingEvent event : List.copyOf(log.list)) {
            for (String secret : secrets) {
                assertFalse(event.getFormattedMessage().contains(secret), event.getFormattedMessage());
            }
            assertFalse(event.getLevel().isGreaterOrEqual(Level.WARN) && event.getLoggerName().startsWith("com.acme"),
                    event.getFormattedMessage());
        }
    }

    @Test
    void thePageBehindACodeIsPublicAndKeepsToItself() throws Exception {
        start(true);
        App visitor = new App();
        App member = new App().signIn("lan");
        int before = rows("1 = 1");
        for (HttpResponse<String> page : List.of(visitor.get("/link"), visitor.get("/%6cink"), member.get("/link"))) {
            assertEquals(200, page.statusCode());
            leavesNoSession(page);
            assertTrue(page.headers().firstValue("Content-Type").orElse("").startsWith("text/html"));
            assertEquals("no-referrer", page.headers().firstValue("Referrer-Policy").orElse(""));
            assertTrue(page.headers().firstValue("Cache-Control").orElse("").contains("no-store"));
            assertEquals("DENY", page.headers().firstValue("X-Frame-Options").orElse(""));
            assertTrue(page.headers().firstValue("Content-Security-Policy").orElse("").contains("default-src 'self'"));
            assertTrue(page.body().contains("id=\"open-app\"") && page.body().contains("/assets/js/link-"));
            assertFalse(page.body().toLowerCase().contains("bad credentials"));
            assertFalse(page.body().contains("_csrf"));
            assertFalse(page.body().contains("href=\"/share\""), "Share is switched off here");
        }
        Matcher files = Pattern.compile("(?:src|href)=\"(/assets/[^\"#?]+)").matcher(visitor.get("/link").body());
        int count = 0;
        while (files.find()) {
            assertEquals(200, visitor.get(files.group(1)).statusCode(), files.group(1));
            count++;
        }
        assertTrue(count > 5);
        assertEquals(before, rows("1 = 1"));
        assertTrue(member.signedIn());
    }
}
