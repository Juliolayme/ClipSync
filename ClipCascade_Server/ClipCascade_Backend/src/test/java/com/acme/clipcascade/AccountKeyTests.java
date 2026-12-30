package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.io.ByteArrayOutputStream;
import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.HttpCookie;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.WebSocket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.utils.HashingUtility;
import com.acme.clipcascade.utils.KeyForms;
import com.acme.clipcascade.utils.KeyForms.Settings;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;

/**
 * Accounts with a key of their own on a running server, see docs/v1/KEYS.md, section 4. test_v1_fake_key_server.py goes
 * through the same steps with the stand-in that the apps are tested with.
 *
 * To the server a proof is any text of the right form, so most of them are random here.
 */
class AccountKeyTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final int ROUNDS = 1_000_000;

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

    /** Again on the same database when there is one already. */
    private void start(boolean persistent, String... settings) {
        stop();
        List<String> args = new ArrayList<>(List.of(
                "--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD,
                "--CC_SESSION_PERSISTENCE_ENABLED=" + persistent,
                "--CC_SERVER_DB_URL=jdbc:h2:file:" + folder.resolve("keys").toAbsolutePath() + ";CIPHER=AES;MODE=PostgreSQL"));
        Arrays.stream(settings).map(setting -> "--" + setting).forEach(args::add);
        server = new SpringApplication(ClipCascadeApplication.class).run(args.toArray(String[]::new));
        for (String username : List.of("lan", "minh")) {
            server.getBean(FacadeUserService.class).registerUser(new Users(username, fast(PASSWORD), RoleConstants.USER));
        }
    }

    private String url(String path) {
        return "http://localhost:" + server.getEnvironment().getProperty("local.server.port") + path;
    }

    private JdbcTemplate database() {
        return server.getBean(JdbcTemplate.class);
    }

    private String fast(String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    private static String random(int bytes) {
        byte[] value = new byte[bytes];
        new SecureRandom().nextBytes(value);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(value);
    }

    private static String proof() {
        return "v2." + random(32);
    }

    private static Map<String, Object> with(Map<String, Object> body, String field, Object value) {
        Map<String, Object> changed = new HashMap<>(body);
        changed.put(field, value);
        return changed;
    }

    private Map<String, Object> move(String proof) {
        return new HashMap<>(Map.of("currentPassword", fast(PASSWORD), "salt", random(16), "rounds", ROUNDS,
                "proof", proof, "keyId", random(8), "wrapped", random(60)));
    }

    /** One device with its own cookies. */
    private class Device {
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

        JsonNode json(String path) throws Exception {
            HttpResponse<String> answer = get(path);
            assertEquals(200, answer.statusCode(), path);
            return MAPPER.readTree(answer.body());
        }

        /** Where the sign-in leads to. */
        String trySignIn(String username, String form) throws Exception {
            Matcher csrf = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"").matcher(get("/login").body());
            assertTrue(csrf.find());
            HttpResponse<String> answer = call("POST", "/login", "username=" + URLEncoder.encode(username, StandardCharsets.UTF_8)
                    + "&password=" + form + "&_csrf=" + URLEncoder.encode(csrf.group(1), StandardCharsets.UTF_8),
                    "Content-Type", "application/x-www-form-urlencoded");
            assertEquals(302, answer.statusCode());
            return URI.create(answer.headers().firstValue("Location").orElseThrow()).toString().replaceFirst("^http://[^/]+", "");
        }

        Device signIn(String username, String form) throws Exception {
            assertEquals("/", trySignIn(username, form));
            assertTrue(signedIn());
            return this;
        }

        boolean signedIn() throws Exception {
            return get("/whoami").statusCode() == 200;
        }

        HttpResponse<String> send(String method, String path, Object body) throws Exception {
            JsonNode csrf = MAPPER.readTree(get("/csrf-token").body());
            return call(method, path, MAPPER.writeValueAsString(body), "Content-Type", "application/json",
                    csrf.get("headerName").asText(), csrf.get("token").asText());
        }

        HttpResponse<String> post(String path, Object body) throws Exception {
            return send("POST", path, body);
        }

        String session() {
            return cookies.getCookieStore().getCookies().stream().filter(cookie -> cookie.getName().equals("JSESSIONID"))
                    .map(HttpCookie::getValue).findFirst().orElseThrow();
        }

        Socket open(String path) {
            Socket socket = new Socket();
            socket.socket = client.newWebSocketBuilder()
                    .buildAsync(URI.create(url(path).replace("http", "ws")), socket).join();
            return socket;
        }

        /** Connected like an app, and known under its name. */
        Socket clipboard(String name) throws Exception {
            Socket socket = open("/clipsocket");
            socket.say("CONNECT\naccept-version:1.2\nheart-beat:0,0\nx-clipcascade-binary:ccb1\nx-clipcascade-no-self-echo:true\n"
                    + "x-clipcascade-session:" + name + "\n\n\0");
            assertTrue(socket.next().startsWith("CONNECTED"));
            socket.say("SUBSCRIBE\nid:0\ndestination:/user/queue/cliptext\n\n\0");
            for (int attempt = 0; attempt < 100; attempt++) {
                for (JsonNode one : json("/clipbinary/recipients").get("recipients")) {
                    if (name.equals(one.path("session").asText()) && one.get("binary").asBoolean()) {
                        socket.id = one.get("id").asText();
                        return socket;
                    }
                }
                Thread.sleep(50);
            }
            throw new AssertionError("the server does not say the name of this connection");
        }
    }

    /** Everything it gets, as text with one letter for each byte. */
    private static class Socket implements WebSocket.Listener {
        private final BlockingQueue<String> messages = new LinkedBlockingQueue<>();
        private final CompletableFuture<Integer> closed = new CompletableFuture<>();
        private final StringBuilder text = new StringBuilder();
        private final ByteArrayOutputStream binary = new ByteArrayOutputStream();
        private WebSocket socket;
        private String id;

        void say(String message) {
            socket.sendText(message, true).join();
        }

        void say(String destination, String receivers, byte[] body) {
            byte[] head = ("SEND\ndestination:" + destination + "\ncontent-type:application/octet-stream\ncontent-length:"
                    + body.length + "\nx-clipcascade-recipients:" + receivers + "\n\n").getBytes(StandardCharsets.UTF_8);
            ByteBuffer frame = ByteBuffer.allocate(head.length + body.length + 1).put(head).put(body).put((byte) 0).flip();
            socket.sendBinary(frame, true).join();
        }

        String next() throws Exception {
            String message = messages.poll(10, TimeUnit.SECONDS);
            assertNotNull(message, "nothing came");
            return message;
        }

        void getsNothing() throws Exception {
            assertNull(messages.poll(700, TimeUnit.MILLISECONDS));
        }

        @Override
        public CompletionStage<?> onText(WebSocket socket, CharSequence data, boolean last) {
            text.append(data);
            if (last) {
                messages.add(text.toString());
                text.setLength(0);
            }
            return WebSocket.Listener.super.onText(socket, data, last);
        }

        @Override
        public CompletionStage<?> onBinary(WebSocket socket, ByteBuffer data, boolean last) {
            byte[] part = new byte[data.remaining()];
            data.get(part);
            binary.writeBytes(part);
            if (last) {
                messages.add(binary.toString(StandardCharsets.ISO_8859_1));
                binary.reset();
            }
            return WebSocket.Listener.super.onBinary(socket, data, last);
        }

        @Override
        public CompletionStage<?> onClose(WebSocket socket, int code, String reason) {
            closed.complete(code);
            return null;
        }

        @Override
        public void onError(WebSocket socket, Throwable error) {
            closed.complete(-1);
        }
    }

    private Device app(String username) throws Exception {
        return new Device().signIn(username, fast(PASSWORD));
    }

    private static void refused(int status, String reason, HttpResponse<String> answer) throws Exception {
        assertEquals(status + " " + reason, answer.statusCode() + " " + MAPPER.readTree(answer.body()).path("reason").asText());
        assertTrue(answer.headers().firstValue("Cache-Control").orElse("").contains("no-store"));
    }

    private static void done(HttpResponse<String> answer) {
        assertEquals(204, answer.statusCode(), answer.body());
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void anAccountMovesWithANewPassword(boolean persistent) throws Exception {
        start(persistent);
        Device first = app("lan");
        Device second = app("lan");
        Device other = app("minh");
        Socket connected = second.open("/filesharing");
        assertEquals("{\"v\":1}", new Device().get("/sign-in-parameters?username=lan").body());
        assertEquals(MAPPER.readTree("{\"v\":1,\"keyId\":null}"), first.json("/account-protection"));
        String proof = proof();
        refused(409, "notMoved", first.post("/account-key/open", Map.of("proof", proof)));

        Map<String, Object> move = move(proof);
        done(first.post("/account-key/move", move));
        assertEquals(MAPPER.valueToTree(Map.of("v", 2, "keyId", move.get("keyId"))), first.json("/account-protection"));
        assertFalse(second.signedIn(), "the other devices sign in again");
        assertEquals(1008, connected.closed.get(10, TimeUnit.SECONDS));
        assertTrue(other.signedIn(), "other people are not touched");
        refused(409, "moved", first.post("/account-key/move", move(proof())));
        assertEquals(MAPPER.valueToTree(Map.of("v", 2, "salt", move.get("salt"), "rounds", ROUNDS)),
                new Device().json("/sign-in-parameters?username=%20lan%20"));
        assertEquals("{\"v\":1}", new Device().get("/sign-in-parameters?username=minh").body());

        assertEquals("/login?error", new Device().trySignIn("lan", fast(PASSWORD)));
        Device third = new Device().signIn("lan", proof);
        assertEquals(MAPPER.valueToTree(Map.of("keyId", move.get("keyId"), "wrapped", move.get("wrapped"))),
                MAPPER.readTree(third.post("/account-key/open", Map.of("proof", proof)).body()));

        Map<String, Object> row = database().queryForMap("SELECT * FROM account_protection");
        assertEquals("lan", row.get("username"));
        assertEquals(118, ((String) row.get("wrapped_key")).length());
        assertFalse(row.containsValue(move.get("wrapped")), "the box is not in the database as it came");
        assertFalse(row.containsValue(proof));
        assertEquals(database().queryForObject("SELECT password FROM users WHERE username = 'lan'", String.class), row.get("verifier"));

        // Everything stays after a restart.
        start(persistent);
        assertEquals(persistent, third.signedIn());
        assertEquals(200, new Device().signIn("lan", proof).post("/account-key/open", Map.of("proof", proof)).statusCode());
    }

    @Test
    void whatIsMalformedOrWrongChangesNothing() throws Exception {
        start(true);
        Device device = app("lan");
        Map<String, Object> good = move(proof());
        List<Map<String, Object>> bad = new ArrayList<>();
        for (Object rounds : Arrays.asList(999_999, 2_000_001, "1000000", 1_000_000.5, true, null, 1L << 40)) {
            bad.add(with(good, "rounds", rounds));
        }
        for (Object salt : Arrays.asList(random(15), random(17), random(16) + "==", good.get("salt").toString().substring(0, 21) + "B", null, 5)) {
            bad.add(with(good, "salt", salt));
        }
        for (String field : List.of("proof", "keyId", "wrapped", "currentPassword")) {
            bad.add(with(good, field, null));
            bad.add(with(good, field, good.get(field) + "A"));
            bad.add(with(good, field, List.of(good.get(field))));
        }
        bad.add(with(good, "currentPassword", proof()));
        for (Map<String, Object> body : bad) {
            refused(400, "badSettings", device.post("/account-key/move", body));
        }
        refused(400, "badSettings", device.post("/account-key/move", List.of()));
        refused(400, "badSettings", device.post("/account-key/move", with(good, "more", "x".repeat(9000))));
        refused(403, "wrongPassword", device.post("/account-key/move", with(good, "currentPassword", fast("no"))));
        assertEquals(1, device.json("/account-protection").get("v").asInt());
        assertEquals(0, database().queryForObject("SELECT COUNT(*) FROM account_protection", Integer.class));

        // Without the token, and without a session: no word about the password.
        HttpResponse<String> without = device.call("POST", "/account-key/move", MAPPER.writeValueAsString(good), "Content-Type", "application/json");
        assertEquals(403, without.statusCode());
        assertFalse(without.body().contains("reason"));
        assertEquals(302, new Device().get("/account-protection").statusCode());
        done(device.post("/account-key/move", good));
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void aNewPasswordTakesTheKeyAway(boolean persistent) throws Exception {
        start(persistent);
        String old = proof();
        Map<String, Object> move = move(old);
        done(app("lan").post("/account-key/move", move));
        Device one = new Device().signIn("lan", old);
        Device two = new Device().signIn("lan", old);

        String proof = proof();
        Map<String, Object> change = Map.of("currentPassword", old, "salt", random(16), "rounds", ROUNDS, "newPassword", proof);
        refused(400, "reloadPage", one.send("PUT", "/update-password", Map.of("currentPassword", fast(PASSWORD), "newPassword", fast("x"))));
        assertTrue(two.signedIn(), "an old page ends nobody's login");
        refused(403, "wrongPassword", one.send("PUT", "/update-password", with(change, "currentPassword", proof())));
        refused(400, "badSettings", one.send("PUT", "/update-password", with(change, "newPassword", fast("x"))));
        HttpResponse<String> changed = one.send("PUT", "/update-password", change);
        assertEquals("200 Password updated successfully", changed.statusCode() + " " + changed.body());
        assertFalse(one.signedIn() || two.signedIn());
        assertEquals("/login?error", new Device().trySignIn("lan", old));

        one.signIn("lan", proof);
        two.signIn("lan", proof);
        assertEquals(MAPPER.readTree("{\"v\":2,\"keyId\":null}"), one.json("/account-protection"));
        assertEquals(MAPPER.readTree("{\"keyId\":null,\"wrapped\":null}"),
                MAPPER.readTree(two.post("/account-key/open", Map.of("proof", proof)).body()));
        Map<String, Object> key = new HashMap<>(Map.of("proof", proof, "keyId", random(8), "wrapped", random(60)));
        refused(400, "badSettings", one.post("/account-key", key)); // replaces has to be there.
        key.put("replaces", null);
        done(one.post("/account-key", key));
        refused(409, "replaced", two.post("/account-key", with(key, "keyId", random(8))));
        assertTrue(two.signedIn(), "the first key ends no login");
        assertEquals(key.get("wrapped"), MAPPER.readTree(two.post("/account-key/open", Map.of("proof", proof)).body()).get("wrapped").asText());

        // A box that does not open is replaced.
        Map<String, Object> next = with(with(key, "replaces", key.get("keyId")), "keyId", random(8));
        done(two.post("/account-key", next));
        assertFalse(one.signedIn());
        assertEquals(next.get("keyId"), two.json("/account-protection").get("keyId").asText());

        refused(409, "notMoved", app("minh").send("PUT", "/update-password", change));
        refused(409, "notMoved", app("minh").post("/account-key", key));
        assertEquals(200, app("minh").send("PUT", "/update-password",
                Map.of("currentPassword", fast(PASSWORD), "newPassword", fast("New-Pass-2026"))).statusCode());
        assertEquals("{\"v\":1}", new Device().get("/sign-in-parameters?username=minh").body(), "stays as it was");
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void wrongPasswordsCountForEachLoginOnly(boolean persistent) throws Exception {
        start(persistent);
        String right = proof();
        done(app("lan").post("/account-key/move", move(right)));
        Device lost = new Device().signIn("lan", right);
        Device own = new Device().signIn("lan", right);
        // A code that the lost phone shows itself. The login it makes gets no tries of its own.
        String claimKey = random(32);
        String verifier = Base64.getUrlEncoder().withoutPadding().encodeToString(
                MessageDigest.getInstance("SHA-256").digest(Base64.getUrlDecoder().decode(claimKey)));
        Map<String, Object> wrong = Map.of("proof", proof());
        for (int attempt = 1; attempt <= 4; attempt++) {
            refused(403, "wrongPassword", lost.post("/account-key/open", wrong));
        }
        HttpResponse<String> fifth = lost.post("/account-key/open", wrong);
        refused(429, "wait", fifth);
        assertEquals(15, MAPPER.readTree(fifth.body()).get("minutes").asInt());
        assertEquals("900", fifth.headers().firstValue("Retry-After").orElseThrow());
        refused(429, "wait", lost.post("/account-key/open", Map.of("proof", right)));
        refused(429, "wait", lost.send("PUT", "/update-password",
                Map.of("currentPassword", right, "salt", random(16), "rounds", ROUNDS, "newPassword", proof())));

        String path = "/device-links/" + MAPPER.readTree(lost.post("/device-links",
                Map.of("verifier", verifier, "box", random(60))).body()).get("id").asText();
        Device second = new Device();
        String ticket = random(32);
        String[] app = { "Content-Type", "application/json", "X-ClipCascade-Link", "1" };
        String number = MAPPER.readTree(second.call("POST", path + "/claim", MAPPER.writeValueAsString(
                Map.of("claimKey", claimKey, "ticket", ticket, "name", "x", "kind", "android")), app).body()).get("number").asText();
        done(lost.post(path + "/approve", Map.of("number", number)));
        assertEquals(200, second.call("POST", path + "/finish", MAPPER.writeValueAsString(Map.of("ticket", ticket)), app).statusCode());
        assertTrue(second.signedIn());
        refused(429, "wait", second.post("/account-key/open", Map.of("proof", right)));

        assertEquals(200, own.post("/account-key/open", Map.of("proof", right)).statusCode());
        for (int attempt = 1; attempt <= 9; attempt++) { // Right ones never count.
            refused(attempt % 3 == 0 ? 409 : 403, attempt % 3 == 0 ? "replaced" : "wrongPassword", own.post("/account-key",
                    with(Map.of("proof", attempt % 3 == 0 ? right : proof(), "keyId", random(8), "wrapped", random(60)), "replaces", null)));
        }

        // The same for an account that has not moved, with today's words.
        Device phone = app("minh");
        for (int attempt = 1; attempt <= 5; attempt++) {
            assertEquals(attempt < 5 ? 400 : 429, phone.send("PUT", "/update-password",
                    Map.of("currentPassword", fast("no"), "newPassword", fast("x"))).statusCode());
        }
        assertEquals(200, app("minh").send("PUT", "/update-password",
                Map.of("currentPassword", fast(PASSWORD), "newPassword", fast("New-Pass-2026"))).statusCode());
    }

    @Test
    void aNameThatNobodyHasLooksLikeAMovedAccount() throws Exception {
        start(true);
        int sessions = database().queryForObject("SELECT COUNT(*) FROM SPRING_SESSION", Integer.class);
        Device asking = new Device();
        HttpResponse<String> answer = asking.get("/sign-in-parameters?username=khong.co.ai");
        JsonNode madeUp = MAPPER.readTree(answer.body());
        assertTrue(answer.headers().firstValue("Set-Cookie").isEmpty());
        assertTrue(answer.headers().firstValue("Cache-Control").orElse("").contains("no-store"));
        assertEquals(3, madeUp.size());
        assertEquals(2, madeUp.get("v").asInt());
        assertEquals(ROUNDS, madeUp.get("rounds").asInt());
        assertTrue(KeyForms.isSalt(madeUp.get("salt").asText()));
        assertNotEquals(madeUp, asking.json("/sign-in-parameters?username=Khong.co.ai"));
        for (String odd : List.of("", "?username=", "?username=" + "a".repeat(3000), "?username=L%C3%A2n%00")) {
            assertEquals(2, asking.json("/sign-in-parameters" + odd).get("v").asInt());
        }
        assertEquals("{\"v\":1}", asking.get("/sign-in-parameters/new-account").body());
        assertEquals(sessions, database().queryForObject("SELECT COUNT(*) FROM SPRING_SESSION", Integer.class));
        start(true);
        assertEquals(madeUp, asking.json("/sign-in-parameters?username=khong.co.ai"), "the same after a restart");

        int asked = 1;
        while (asking.get("/sign-in-parameters?username=lan").statusCode() == 200) {
            assertTrue(++asked < 200);
        }
        assertTrue(asked >= 60, "asked only " + asked + " times");
        refused(429, "wait", asking.get("/sign-in-parameters?username=lan"));
        assertEquals("/", new Device().trySignIn("lan", fast(PASSWORD)), "signing in is not limited by this");
    }

    @Test
    void theAdministratorCannotTakeTheOldDefaultPassword() throws Exception {
        start(true);
        Device admin = app("admin");
        Map<String, Object> move = move(proof());
        Settings settings = new Settings((String) move.get("salt"), ROUNDS);
        refused(400, "defaultPassword", admin.post("/account-key/move", with(move, "proof", KeyForms.proof("admin123", settings))));
        String proof = proof();
        done(admin.post("/account-key/move", with(move, "proof", proof)));
        assertEquals(200, admin.get("/admin/users").statusCode());
        assertFalse(admin.json("/admin/default-password-status").get("usingDefaultPassword").asBoolean());
        refused(400, "defaultPassword", admin.send("PUT", "/update-password", Map.of("currentPassword", proof,
                "salt", settings.salt(), "rounds", ROUNDS, "newPassword", KeyForms.proof("admin123", settings))));
    }

    @Test
    void theAdministratorSetsPasswordsAndNames() throws Exception {
        start(true);
        String old = proof();
        Map<String, Object> move = move(old);
        Device lan = app("lan");
        done(lan.post("/account-key/move", move));
        Device admin = app("admin");

        // The key stays with the account when it gets another name.
        assertEquals(200, admin.send("PUT", "/admin/update-username", Map.of("oldUsername", "lan", "newUsername", "lan.moi")).statusCode());
        assertFalse(lan.signedIn());
        assertEquals("/login?error", new Device().trySignIn("lan", old));
        lan.signIn("lan.moi", old);
        assertEquals(move.get("wrapped"), MAPPER.readTree(lan.post("/account-key/open", Map.of("proof", old)).body()).get("wrapped").asText());

        // Switching a user off and on changes no password.
        for (boolean enabled : new boolean[] { false, true }) {
            assertEquals(200, admin.send("PUT", "/admin/toggle-user-status", Map.of("username", "lan.moi", "enabled", enabled)).statusCode());
        }
        lan.signIn("lan.moi", old);

        String proof = proof();
        Map<String, Object> reset = Map.of("username", "lan.moi", "newPassword", proof, "salt", random(16), "rounds", ROUNDS);
        refused(400, "reloadPage", admin.send("PUT", "/admin/update-user-password", Map.of("username", "lan.moi", "newPassword", fast("x"))));
        assertTrue(lan.signedIn());
        assertEquals(200, admin.send("PUT", "/admin/update-user-password", reset).statusCode());
        assertFalse(lan.signedIn());
        assertTrue(lan.signIn("lan.moi", proof).json("/account-protection").get("keyId").isNull());
        refused(409, "notMoved", admin.send("PUT", "/admin/update-user-password", with(reset, "username", "minh")));
        assertEquals(400, admin.send("PUT", "/admin/update-user-password", with(reset, "username", "nobody")).statusCode());
        assertEquals(200, admin.send("PUT", "/admin/update-user-password", Map.of("username", "minh", "newPassword", fast("New-Pass-2026"))).statusCode());
        assertEquals("/", new Device().trySignIn("minh", fast("New-Pass-2026")));

        assertEquals(200, admin.send("DELETE", "/admin/delete-user", Map.of("username", "lan.moi")).statusCode());
        assertEquals(0, database().queryForObject("SELECT COUNT(*) FROM account_protection", Integer.class));
    }

    @Test
    void newAccountsStartAsBeforeUntilItIsSwitchedOn() throws Exception {
        start(true);
        String proof = proof();
        Map<String, Object> user = Map.of("username", "moi", "password", proof, "role", "USER", "enabled", true,
                "salt", random(16), "rounds", ROUNDS);
        refused(400, "reloadPage", app("admin").post("/admin/register-user", user));
        assertEquals("/login?error", new Device().trySignIn("moi", proof));

        start(true, "CC_NEW_ACCOUNTS_WITH_OWN_KEY=true");
        assertEquals("{\"v\":1}", new Device().get("/sign-in-parameters?username=lan").body(), "those that are there stay");
        assertEquals(MAPPER.valueToTree(Map.of("v", 2, "rounds", ROUNDS)), new Device().json("/sign-in-parameters/new-account"));
        Device admin = app("admin");
        refused(400, "badSettings", admin.post("/admin/register-user", with(user, "password", fast(PASSWORD))));
        refused(400, "badSettings", admin.post("/admin/register-user", with(user, "rounds", 5)));
        // Of a user with that name whom an older server has deleted.
        database().update("INSERT INTO account_protection (username, salt, rounds, verifier) VALUES ('moi', 'x', 1, 'x')");
        assertEquals(200, admin.post("/admin/register-user", user).statusCode());
        assertEquals(400, admin.post("/admin/register-user", user).statusCode(), "the name is taken");
        assertEquals(2, new Device().signIn("moi", proof).json("/account-protection").get("v").asInt());
        assertEquals(200, admin.post("/admin/register-user", Map.of("username", "cu", "password", fast(PASSWORD), "role", "USER")).statusCode());
        assertEquals(1, app("cu").json("/account-protection").get("v").asInt());
    }

    @Test
    void whatAnOlderServerDidMeanwhileCounts() throws Exception {
        start(true);
        String proof = proof();
        done(app("lan").post("/account-key/move", move(proof)));
        done(app("minh").post("/account-key/move", move(proof)));
        // The administrator of an older server gives lan a new password. It knows nothing of the other table.
        String encoded = server.getBean(BCryptPasswordEncoder.class).encode(fast("Back-Again-2026"));
        database().update("UPDATE users SET password = ? WHERE username = 'lan'", encoded);
        start(true);
        assertEquals(1, database().queryForObject("SELECT COUNT(*) FROM account_protection", Integer.class));
        assertEquals("{\"v\":1}", new Device().get("/sign-in-parameters?username=lan").body());
        Device lan = new Device().signIn("lan", fast("Back-Again-2026"));
        done(lan.post("/account-key/move", with(move(proof), "currentPassword", fast("Back-Again-2026"))));
        assertEquals("/", new Device().trySignIn("minh", proof));
    }

    @Test
    void ofTwoDevicesThatMoveAtOnceOneWins() throws Exception {
        start(true);
        for (int round = 0; round < 3; round++) {
            String name = "doi" + round;
            assertNotNull(server.getBean(FacadeUserService.class).registerUser(new Users(name, fast(PASSWORD), RoleConstants.USER)));
            List<Device> devices = List.of(app(name), app(name));
            List<String> proofs = List.of(proof(), proof());
            CyclicBarrier start = new CyclicBarrier(2);
            List<CompletableFuture<Integer>> answers = new ArrayList<>();
            for (int index = 0; index < 2; index++) {
                Device device = devices.get(index);
                Map<String, Object> move = move(proofs.get(index));
                answers.add(CompletableFuture.supplyAsync(() -> {
                    try {
                        start.await(10, TimeUnit.SECONDS);
                        return device.post("/account-key/move", move).statusCode();
                    } catch (Exception e) {
                        return 0; // Signed out by the other one before it could ask.
                    }
                }));
            }
            int first = answers.get(0).get(30, TimeUnit.SECONDS);
            int second = answers.get(1).get(30, TimeUnit.SECONDS);
            assertTrue(first == 204 ^ second == 204, first + " and " + second);
            assertEquals("/", new Device().trySignIn(name, proofs.get(first == 204 ? 0 : 1)));
            assertEquals("/login?error", new Device().trySignIn(name, proofs.get(first == 204 ? 1 : 0)));
        }
    }

    /** Checking a password takes a while. Whoever sent the old one just before the change must not stay signed in. */
    @ParameterizedTest
    @CsvSource({ "true,true", "true,false", "false,true", "false,false" })
    void noLoginWithTheOldPasswordOutlivesTheChange(boolean persistent, boolean moved) throws Exception {
        start(persistent);
        Device owner = app("lan");
        String old = moved ? proof() : fast(PASSWORD);
        if (moved) {
            done(owner.post("/account-key/move", move(old)));
        }
        AtomicBoolean changed = new AtomicBoolean();
        List<CompletableFuture<List<Device>>> others = new ArrayList<>();
        for (int index = 0; index < 4; index++) {
            others.add(CompletableFuture.supplyAsync(() -> {
                List<Device> letIn = new ArrayList<>();
                while (!changed.get()) {
                    try {
                        Device device = new Device();
                        if ("/".equals(device.trySignIn("lan", old))) {
                            letIn.add(device);
                        }
                    } catch (Exception e) {
                        throw new IllegalStateException(e);
                    }
                }
                return letIn;
            }));
        }
        Thread.sleep(300);
        HttpResponse<String> answer = owner.send("PUT", "/update-password", moved
                ? Map.of("currentPassword", old, "newPassword", proof(), "salt", random(16), "rounds", ROUNDS)
                : Map.of("currentPassword", old, "newPassword", fast("A-New-One-2026")));
        changed.set(true);
        assertEquals(200, answer.statusCode(), answer.body());
        int letIn = 0;
        for (CompletableFuture<List<Device>> other : others) {
            for (Device device : other.get(60, TimeUnit.SECONDS)) {
                letIn++;
                assertFalse(device.signedIn(), "signed in with the old password after it was changed");
            }
        }
        assertTrue(letIn > 0, "nobody signed in during the change");
    }

    /* ---- Clipboard and files ---- */

    private static byte[] frame(String header, byte[] payload) {
        byte[] head = header.getBytes(StandardCharsets.UTF_8);
        return ByteBuffer.allocate(8 + head.length + payload.length).put("CCB1".getBytes(StandardCharsets.UTF_8))
                .putInt(head.length).put(head).put(payload).array();
    }

    private static byte[] packet(int kind, int receivers, int content) {
        byte[] packet = new byte[36 + 16 * receivers + 12 + content + 16];
        packet[0] = 2;
        packet[1] = (byte) kind;
        packet[34] = (byte) (receivers >> 8);
        packet[35] = (byte) receivers;
        packet[packet.length - 1] = 'Z';
        return packet;
    }

    private static String header(String type, String more) {
        return "{\"type\":\"" + type + "\",\"metadata\":{\"contentSizeBytes\":5},\"encrypted\":true" + more + "}";
    }

    @Test
    void aMovedAccountPassesOnSealedPacketsOnly() throws Exception {
        start(true);
        String proof = proof();
        done(app("lan").post("/account-key/move", move(proof)));
        for (String username : List.of("lan", "minh")) {
            boolean moved = username.equals("lan");
            String form = moved ? proof : fast(PASSWORD);
            Device one = new Device().signIn(username, form);
            Socket from = one.clipboard(random(16));
            Socket to = new Device().signIn(username, form).clipboard(random(16));
            byte[] sealed = frame(header("text", ",\"sealed\":2"), packet(1, 1, 13));
            byte[] older = frame(header("text", ""), ByteBuffer.allocate(60).put((byte) 12).array());

            from.say("/app/clipbinary", to.id, moved ? older : sealed);
            to.getsNothing();
            from.say("/app/clipbinary", to.id, moved ? sealed : older);
            assertTrue(to.next().contains("CCB1"));
            from.say("SEND\ndestination:/app/cliptext\ncontent-type:application/json\n\n{\"payload\":\"xin chao\",\"type\":\"text\"}\0");
            if (moved) {
                to.getsNothing();
            } else {
                assertTrue(to.next().contains("xin chao"));
                continue;
            }
            for (byte[] bad : List.of(
                    frame(header("text", ",\"sealed\":3"), packet(1, 1, 13)), frame(header("text", ",\"sealed\":\"2\""), packet(1, 1, 13)),
                    frame(header("text", ",\"sealed\":2").replace("true", "false"), packet(1, 1, 13)),
                    frame(header("image", ",\"sealed\":2"), packet(1, 1, 13)), frame(header("text", ",\"sealed\":2"), packet(16, 1, 13)),
                    frame(header("text", ",\"sealed\":2"), packet(1, 0, 13)), frame(header("text", ",\"sealed\":2"), packet(1, 257, 13)),
                    frame(header("text", ",\"sealed\":2"), packet(1, 1, 7)), frame(header("text", ",\"sealed\":2"), new byte[] { 2, 1 }),
                    frame(header("text", ",\"sealed\":2"), packet(1, 1, (1 << 20) + (64 << 10) + 100)))) {
                from.say("/app/clipbinary", to.id, bad);
            }
            to.getsNothing();
            from.say("/app/clipbinary", to.id, frame(header("files", ",\"sealed\":2"), packet(3, 256, (1 << 20) + (300 << 10))));
            assertTrue(to.next().contains("CCB1"), "a long list of files");
        }
    }

    @Test
    void devicesLearnWhatTheOthersCallThemselves() throws Exception {
        start(true);
        Device device = app("lan");
        String name = random(16);
        Socket one = device.open("/filesharing");
        one.say("{\"type\":\"HELLO\",\"version\":1,\"name\":\"May 1\",\"kind\":\"windows\",\"features\":\"resume\",\"session\":\"" + name + "\"}");
        assertTrue(one.next().contains("WELCOME"));
        assertEquals(name, MAPPER.readTree(one.next()).get("devices").get(0).get("session").asText());
        for (String odd : List.of("\"" + name + "=\"", "5", "\"" + random(17) + "\"", "null")) {
            Socket other = device.open("/filesharing");
            other.say("{\"type\":\"HELLO\",\"version\":1,\"name\":\"May 2\",\"kind\":\"android\",\"session\":" + odd + "}");
            assertTrue(other.next().contains("WELCOME"));
            for (JsonNode row : MAPPER.readTree(other.next()).get("devices")) {
                assertEquals(row.get("kind").asText().equals("windows"), row.has("session"), odd);
            }
        }
        Socket plain = device.open("/clipsocket");
        plain.say("CONNECT\naccept-version:1.2\nx-clipcascade-session:short\n\n\0");
        assertTrue(plain.next().startsWith("CONNECTED"));
        for (JsonNode row : device.json("/clipbinary/recipients").get("recipients")) {
            assertFalse(row.has("session"));
        }
    }

    @Test
    void nothingSecretGoesToTheLog() throws Exception {
        start(true, "CC_SERVER_LOGGING_LEVEL=TRACE"); // As somebody sets it who looks for a mistake.
        Logger root = (Logger) LoggerFactory.getLogger("com.acme.clipcascade");
        Logger spring = (Logger) LoggerFactory.getLogger("org.springframework");
        ListAppender<ILoggingEvent> log = new ListAppender<>();
        log.start();
        Level before = root.getLevel();
        root.setLevel(Level.DEBUG);
        root.addAppender(log);
        spring.addAppender(log);
        try {
            Device device = app("lan");
            Map<String, Object> move = move(proof());
            device.post("/account-key/move", with(move, "rounds", "x"));
            device.call("POST", "/account-key/move", "{\"proof\":" + move.get("proof"), "Content-Type", "application/json");
            done(device.post("/account-key/move", move));
            device.post("/account-key/open", Map.of("proof", move.get("proof")));
            device.send("PUT", "/update-password", with(move, "newPassword", "SECRET-MARKER"));
            new Device().get("/sign-in-parameters?username=nobody");
            Map<String, Object> kept = database().queryForMap("SELECT p.verifier, p.wrapped_key, s.secret FROM account_protection p, server_secret s");
            database().update("UPDATE account_protection SET wrapped_key = 'broken'");
            assertEquals(MAPPER.valueToTree(with(Map.of("keyId", move.get("keyId")), "wrapped", null)),
                    MAPPER.readTree(device.post("/account-key/open", Map.of("proof", move.get("proof"))).body()));
            log.stop();
            for (ILoggingEvent event : log.list) {
                String text = event.getFormattedMessage() + (event.getThrowableProxy() == null ? "" : event.getThrowableProxy().getMessage());
                for (Object secret : List.of(move.get("proof"), move.get("wrapped"), move.get("currentPassword"), "SECRET-MARKER",
                        kept.get("verifier"), kept.get("wrapped_key"), kept.get("secret"))) {
                    assertFalse(text.contains(secret.toString()), text);
                }
            }
        } finally {
            root.detachAppender(log);
            spring.detachAppender(log);
            root.setLevel(before);
        }
    }
}
