package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.io.IOException;
import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.HttpCookie;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpRequest.BodyPublisher;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;

import com.acme.clipcascade.config.TrafficBudget;
import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.SignedInDevices;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;

/**
 * Links on a running server, see docs/v1/HELD.md, section 6: what their owner does, what somebody with a link can do, and
 * what somebody without one tries. To the server notes and records are any bytes of the right length, so they are random
 * here. Times and most limits are in HeldLinksTests.
 */
class HeldLinksServerTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final int PIECE = 1 << 20;
    private static final int RECORD = PIECE + 28;
    private static final int DAY = 86_400;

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

    /** Again on the same database and folder when there are some already. */
    private void start(boolean persistent, String... settings) {
        stop();
        List<String> args = new ArrayList<>(List.of(
                "--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD,
                "--CC_LINKS_ENABLED=true",
                "--CC_HELD_FILES_DIR=" + folder.resolve("held"),
                "--CC_SESSION_PERSISTENCE_ENABLED=" + persistent,
                "--CC_SERVER_DB_URL=jdbc:h2:file:" + folder.resolve("links").toAbsolutePath() + ";CIPHER=AES;MODE=PostgreSQL"));
        for (String setting : settings) {
            args.removeIf(one -> one.startsWith("--" + setting.split("=")[0] + "="));
            args.add("--" + setting);
        }
        server = new SpringApplication(ClipCascadeApplication.class).run(args.toArray(String[]::new));
        for (String username : List.of("lan", "minh")) {
            server.getBean(FacadeUserService.class).registerUser(new Users(username, hash(PASSWORD), RoleConstants.USER));
        }
    }

    private int port() {
        return Integer.parseInt(server.getEnvironment().getProperty("local.server.port"));
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    private static byte[] random(int length) {
        byte[] bytes = new byte[length];
        new SecureRandom().nextBytes(bytes);
        return bytes;
    }

    private static String b64u(int length) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(random(length));
    }

    private Set<String> files() throws Exception {
        try (Stream<Path> files = Files.list(folder.resolve("held"))) {
            return files.map(file -> file.getFileName().toString()).collect(Collectors.toCollection(TreeSet::new));
        }
    }

    private static void is(int status, String body, HttpResponse<byte[]> answer) throws Exception {
        assertEquals(status, answer.statusCode(), new String(answer.body(), StandardCharsets.UTF_8));
        assertEquals("no-store", answer.headers().firstValue("Cache-Control").orElse(""));
        assertEquals(MAPPER.readTree(body), MAPPER.readTree(answer.body()));
    }

    private static void refused(int status, String reason, HttpResponse<byte[]> answer) throws Exception {
        is(status, "{\"reason\":\"" + reason + "\"}", answer);
    }

    private static Set<String> names(JsonNode object) {
        Set<String> names = new TreeSet<>();
        object.fieldNames().forEachRemaining(names::add);
        return names;
    }

    /** Anybody, with cookies like a browser. This computer passes for a proxy, so it can say where a visitor comes from. */
    private class Visitor {
        final CookieManager cookies = new CookieManager(null, CookiePolicy.ACCEPT_ALL);
        final HttpClient client = HttpClient.newBuilder().cookieHandler(cookies)
                .version(HttpClient.Version.HTTP_1_1).followRedirects(HttpClient.Redirect.NEVER).build();
        String address = "192.0.2.1";

        HttpResponse<byte[]> call(String method, String path, BodyPublisher body, String... headers) throws Exception {
            HttpRequest.Builder request = HttpRequest.newBuilder(URI.create("http://localhost:" + port() + path)).method(method, body)
                    .header("X-Forwarded-For", address);
            if (headers.length > 0) {
                request.headers(headers);
            }
            return client.send(request.build(), HttpResponse.BodyHandlers.ofByteArray());
        }

        HttpResponse<byte[]> get(String path, String... headers) throws Exception {
            return call("GET", path, BodyPublishers.noBody(), headers);
        }

        HttpResponse<byte[]> post(String path, String... headers) throws Exception {
            return call("POST", path, BodyPublishers.noBody(), headers);
        }

        HttpResponse<byte[]> delete(String path, String... headers) throws Exception {
            return call("DELETE", path, BodyPublishers.noBody(), headers);
        }

        HttpResponse<byte[]> json(String path, Object body) throws Exception {
            return call("POST", path, BodyPublishers.ofString(MAPPER.writeValueAsString(body)), "Content-Type", "application/json");
        }

        HttpResponse<byte[]> put(String path, byte[] records, String ticket) throws Exception {
            return call("PUT", path, BodyPublishers.ofByteArray(records), "Content-Type", "application/octet-stream", "X-Ticket", ticket);
        }

        String download(String id) throws Exception {
            HttpResponse<byte[]> answer = post("/open/links/" + id + "/downloads");
            assertEquals(200, answer.statusCode());
            return MAPPER.readTree(answer.body()).get("ticket").asText();
        }

        /** Announces a parcel. Its ticket stands behind the id. */
        String[] announce(String inbox, long plainBytes) throws Exception {
            String id = b64u(16);
            HttpResponse<byte[]> answer = json("/open/inboxes/" + inbox + "/parcels",
                    Map.of("id", id, "note", b64u(300), "plainBytes", plainBytes));
            assertEquals(200, answer.statusCode(), new String(answer.body(), StandardCharsets.UTF_8));
            return new String[] { id, MAPPER.readTree(answer.body()).get("ticket").asText() };
        }
    }

    /** One device of an account. */
    private class App extends Visitor {
        private String csrf;

        @Override
        HttpResponse<byte[]> call(String method, String path, BodyPublisher body, String... headers) throws Exception {
            if (csrf == null) {
                return super.call(method, path, body, headers);
            }
            String[] more = Arrays.copyOf(headers, headers.length + 2);
            more[headers.length] = "X-CSRF-TOKEN";
            more[headers.length + 1] = csrf;
            return super.call(method, path, body, more);
        }

        App signIn(String username) throws Exception {
            Matcher form = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"")
                    .matcher(new String(get("/login").body(), StandardCharsets.UTF_8));
            assertTrue(form.find());
            call("POST", "/login", BodyPublishers.ofString("username=" + username + "&password=" + hash(PASSWORD)
                    + "&_csrf=" + URLEncoder.encode(form.group(1), StandardCharsets.UTF_8)), "Content-Type", "application/x-www-form-urlencoded");
            csrf = MAPPER.readTree(get("/csrf-token").body()).get("token").asText();
            return this;
        }

        String id() {
            return SignedInDevices.idOf(cookies.getCookieStore().getCookies().stream()
                    .filter(cookie -> cookie.getName().equals("JSESSIONID")).map(HttpCookie::getValue).findFirst().orElseThrow());
        }

        JsonNode held() throws Exception {
            HttpResponse<byte[]> answer = get("/held");
            assertEquals(200, answer.statusCode());
            return MAPPER.readTree(answer.body());
        }

        Map<String, Object> parcel(long plainBytes, int downloads) {
            return new HashMap<>(Map.of("id", b64u(16), "kind", "link", "note", b64u(200), "plainBytes", plainBytes,
                    "seconds", DAY, "downloads", downloads));
        }

        /** A link that is ready, with this content. */
        String link(byte[] content, long plainBytes, int downloads) throws Exception {
            Map<String, Object> parcel = parcel(plainBytes, downloads);
            assertEquals(201, json("/held", parcel).statusCode());
            String id = (String) parcel.get("id");
            assertEquals(200, put("/held/" + id + "/records/0", content, "").statusCode());
            assertEquals(204, post("/held/" + id + "/ready").statusCode());
            return id;
        }

        String smallLink(int downloads) throws Exception {
            return link(random(128), 100, downloads);
        }

        String inbox(long mostBytes) throws Exception {
            String id = b64u(16);
            assertEquals(201, json("/inboxes", Map.of("id", id, "seconds", DAY, "mostBytes", mostBytes)).statusCode());
            return id;
        }
    }

    private int sessions() {
        return server.getBean(JdbcTemplate.class).queryForObject("SELECT COUNT(*) FROM SPRING_SESSION", Integer.class);
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void aLinkIsForWhoeverHasIt(boolean persistent) throws Exception {
        start(persistent);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan");
        assertTrue(MAPPER.readTree(laptop.get("/file-sharing").body()).get("held").get("links").asBoolean());
        Map<String, Object> parcel = laptop.parcel(2 * PIECE, 2);
        String id = (String) parcel.get("id");
        is(201, "{\"received\":0,\"records\":2}", laptop.json("/held", parcel));
        is(200, "{\"received\":0,\"records\":2}", laptop.json("/held", parcel));
        refused(409, "exists", phone.json("/held", parcel));
        byte[] content = random(2 * RECORD);
        is(200, "{\"received\":2}", laptop.put("/held/" + id + "/records/0", content, ""));

        Visitor hoa = new Visitor();
        String link = "/open/links/" + id;
        refused(404, "gone", hoa.get(link));
        assertEquals(204, laptop.post("/held/" + id + "/ready").statusCode());
        App minh = new App().signIn("minh");
        int before = persistent ? sessions() : 0;
        JsonNode found = MAPPER.readTree(hoa.get(link).body());
        assertEquals(Set.of("note", "plainBytes", "secondsLeft"), names(found));
        assertEquals(List.of(parcel.get("note"), 2 * PIECE), List.of(found.get("note").asText(), found.get("plainBytes").asInt()));
        assertTrue(found.get("secondsLeft").asInt() > DAY - 60 && found.get("secondsLeft").asInt() <= DAY);

        String ticket = hoa.download(id);
        HttpResponse<byte[]> all = hoa.get(link + "/records/0?count=8", "X-Ticket", ticket);
        assertArrayEquals(content, all.body());
        Map.of("Content-Type", "application/octet-stream", "Content-Length", "" + content.length, "Cache-Control", "no-store",
                "Content-Disposition", "attachment", "X-Content-Type-Options", "nosniff")
                .forEach((name, value) -> assertEquals(List.of(value), all.headers().allValues(name), name));
        assertArrayEquals(Arrays.copyOfRange(content, RECORD, 2 * RECORD), hoa.get(link + "/records/1", "X-Ticket", ticket).body());
        refused(404, "gone", hoa.get(link + "/records/0"));
        refused(404, "gone", hoa.get(link + "/records/0", "X-Ticket", b64u(16)));
        for (String wrong : List.of("2", "x", "0?count=9", "0?count=0")) {
            refused(400, "form", hoa.get(link + "/records/" + wrong, "X-Ticket", ticket));
        }

        for (App device : List.of(laptop, phone)) {
            JsonNode row = device.held().get("mine").get(0);
            assertEquals(Set.of("id", "kind", "note", "plainBytes", "received", "state", "secondsLeft", "downloads", "downloadsLeft"), names(row));
            assertEquals(List.of("link", 2, 1), List.of(row.get("kind").asText(), row.get("downloads").asInt(), row.get("downloadsLeft").asInt()));
        }
        assertEquals(0, minh.held().get("mine").size());
        String second = new Visitor().download(id);
        refused(404, "gone", hoa.post(link + "/downloads"));
        refused(404, "gone", hoa.get(link));
        assertEquals(204, hoa.delete(link + "/downloads", "X-Ticket", ticket).statusCode());
        assertEquals("ready", phone.held().get("mine").get(0).get("state").asText());
        assertEquals(204, hoa.delete(link + "/downloads", "X-Ticket", second).statusCode());
        assertEquals("usedUp", phone.held().get("mine").get(0).get("state").asText());
        assertEquals(Set.of(), files());

        assertEquals(List.of(), hoa.cookies.getCookieStore().getCookies());
        assertEquals(before, persistent ? sessions() : 0);
        String another = laptop.smallLink(0);
        assertFalse(phone.held().get("mine").findParents("kind").stream().filter(row -> row.get("id").asText().equals(another))
                .findFirst().orElseThrow().has("downloadsLeft"));
        assertEquals(204, phone.delete("/held/" + another).statusCode());
        refused(404, "gone", hoa.get("/open/links/" + another));
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void anInboxIsForTheDeviceThatMadeIt(boolean persistent) throws Exception {
        start(persistent);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan");
        String inbox = phone.inbox(5 * RECORD);
        String path = "/open/inboxes/" + inbox;
        Visitor hoa = new Visitor();
        JsonNode found = MAPPER.readTree(hoa.get(path).body());
        assertEquals(Set.of("secondsLeft", "bytesLeft"), names(found));
        assertEquals(5 * RECORD, found.get("bytesLeft").asInt());

        Map<String, Object> parcel = Map.of("id", b64u(16), "note", b64u(300), "plainBytes", 2 * PIECE + 5);
        String own = path + "/parcels/" + parcel.get("id");
        JsonNode announced = MAPPER.readTree(hoa.json(path + "/parcels", parcel).body());
        assertEquals(Set.of("ticket", "received", "records"), names(announced));
        assertEquals(List.of(0, 3), List.of(announced.get("received").asInt(), announced.get("records").asInt()));
        byte[] content = random(2 * RECORD + 33);
        String first = announced.get("ticket").asText();
        is(200, "{\"received\":2}", hoa.put(own + "/records/0", Arrays.copyOf(content, 2 * RECORD), first));
        String ticket = MAPPER.readTree(hoa.json(path + "/parcels", parcel).body()).get("ticket").asText();
        refused(404, "gone", hoa.get(own, "X-Ticket", first));
        is(200, "{\"received\":2}", hoa.get(own, "X-Ticket", ticket));
        is(409, "{\"reason\":\"other\",\"received\":2}", hoa.post(own + "/ready", "X-Ticket", ticket));
        assertEquals(0, phone.held().get("forMe").size());
        is(200, "{\"received\":3}", hoa.put(own + "/records/2", Arrays.copyOfRange(content, 2 * RECORD, content.length), ticket));
        assertEquals(204, hoa.post(own + "/ready", "X-Ticket", ticket).statusCode());
        assertEquals(204, hoa.post(own + "/ready", "X-Ticket", ticket).statusCode());

        // From now on it is not theirs any more.
        refused(404, "gone", hoa.get(own, "X-Ticket", ticket));
        refused(404, "gone", hoa.delete(own, "X-Ticket", ticket));
        assertEquals(405, hoa.get(own + "/records/0", "X-Ticket", ticket).statusCode());
        refused(404, "gone", hoa.get("/open/links/" + parcel.get("id") + "/records/0", "X-Ticket", ticket));

        JsonNode list = phone.held();
        JsonNode row = list.get("forMe").get(0);
        assertEquals(Set.of("id", "kind", "note", "plainBytes", "secondsLeft", "inbox"), names(row));
        assertEquals(List.of("inbox", inbox, parcel.get("note")), List.of(row.get("kind").asText(), row.get("inbox").asText(), row.get("note").asText()));
        assertEquals(0, list.get("mine").size());
        JsonNode waiting = list.get("inboxes").get(0);
        assertEquals(MAPPER.valueToTree(Map.of("id", inbox, "mine", true, "secondsLeft", waiting.get("secondsLeft").asInt(),
                "mostBytes", 5 * RECORD, "usedBytes", content.length, "waiting", 1)), waiting);
        assertFalse(laptop.held().get("inboxes").get(0).get("mine").asBoolean());
        assertEquals(0, laptop.held().get("forMe").size());

        String held = "/held/" + parcel.get("id");
        refused(404, "gone", laptop.get(held + "/records/0"));
        assertArrayEquals(content, phone.get(held + "/records/0?count=8").body());
        assertEquals(204, phone.json(held + "/taken", Map.of("result", "saved")).statusCode());
        assertEquals(Set.of(), files());
        assertEquals(List.of(0, content.length), List.of(phone.held().get("inboxes").get(0).get("waiting").asInt(),
                phone.held().get("inboxes").get(0).get("usedBytes").asInt()), "nothing is given back");

        String[] stopped = hoa.announce(inbox, 100);
        assertEquals(204, hoa.delete(path + "/parcels/" + stopped[0], "X-Ticket", stopped[1]).statusCode());
        refused(429, "full", hoa.json(path + "/parcels", Map.of("id", b64u(16), "note", b64u(300), "plainBytes", 4 * PIECE)));
        String[] left = hoa.announce(inbox, 100);
        assertEquals(Set.of(left[0]), files());
        assertEquals(204, new App().signIn("minh").delete("/inboxes/" + inbox).statusCode());
        assertEquals(200, hoa.get(path).statusCode());
        assertEquals(204, laptop.delete("/inboxes/" + inbox).statusCode());
        refused(404, "gone", hoa.get(path));
        assertEquals(Set.of(), files());
        assertEquals(List.of(), hoa.cookies.getCookieStore().getCookies());
    }

    @Test
    void onlyTheRightFormMakesALink() throws Exception {
        start(false, "CC_HELD_FILES_ACCOUNT_MiB=3");
        App laptop = new App().signIn("lan");
        for (Object[] wrong : new Object[][] { { "seconds", 0 }, { "seconds", 3601 }, { "seconds", "86400" }, { "seconds", null },
                { "downloads", -1 }, { "downloads", 101 }, { "downloads", 1.5 }, { "downloads", null }, { "note", "" }, { "id", "x" } }) {
            Map<String, Object> parcel = laptop.parcel(100, 0);
            parcel.put((String) wrong[0], wrong[1]);
            refused(400, "form", laptop.json("/held", parcel));
        }
        refused(413, "tooLarge", laptop.json("/held", laptop.parcel(3 * PIECE, 0)));
        for (Object[] wrong : new Object[][] { { "seconds", 5 }, { "seconds", null }, { "mostBytes", 0 }, { "mostBytes", "5" },
                { "mostBytes", null }, { "id", null }, { "id", "../x" } }) {
            Map<String, Object> inbox = new HashMap<>(Map.of("id", b64u(16), "seconds", DAY, "mostBytes", 100));
            inbox.put((String) wrong[0], wrong[1]);
            refused(400, "form", laptop.json("/inboxes", inbox));
        }
        refused(413, "tooLarge", laptop.json("/inboxes", Map.of("id", b64u(16), "seconds", DAY, "mostBytes", 3 * PIECE + 1)));
        String token = laptop.csrf;
        laptop.csrf = "x";
        assertEquals(403, laptop.json("/inboxes", Map.of("id", b64u(16), "seconds", DAY, "mostBytes", 100)).statusCode());
        laptop.csrf = token;
        assertEquals(302, new Visitor().delete("/inboxes/" + b64u(16)).statusCode());

        String inbox = laptop.inbox(PIECE);
        Visitor hoa = new Visitor();
        for (Object[] wrong : new Object[][] { { "id", null }, { "id", "../../../../etc/passwd" }, { "note", b64u(93) }, { "note", b64u(2901) },
                { "note", null }, { "plainBytes", 0 }, { "plainBytes", 1.5 }, { "plainBytes", null }, { "more", "x".repeat(8000) } }) {
            Map<String, Object> parcel = new HashMap<>(Map.of("id", b64u(16), "note", b64u(300), "plainBytes", 100));
            parcel.put((String) wrong[0], wrong[1]);
            refused(400, "form", hoa.json("/open/inboxes/" + inbox + "/parcels", parcel));
        }
        String[] parcel = hoa.announce(inbox, 100);
        String records = "/open/inboxes/" + inbox + "/parcels/" + parcel[0] + "/records/";
        for (int length : new int[] { 1, 127, 129 }) {
            refused(400, "form", hoa.put(records + 0, random(length), parcel[1]));
        }
        refused(400, "form", hoa.put(records + "x", random(128), parcel[1]));
        is(409, "{\"reason\":\"other\",\"received\":0}", hoa.put(records + 1, random(128), parcel[1]));
        is(200, "{\"received\":1}", hoa.put(records + 0, random(128), parcel[1]));
    }

    /** The body is still on its way when the answer goes out. */
    @Test
    void anAnswerAfterWhichTheConnectionIsCutSaysSo() throws Exception {
        start(false);
        try (Socket visitor = new Socket("localhost", port())) {
            visitor.setSoTimeout(20_000);
            visitor.getOutputStream().write(("PUT /open/inboxes/" + b64u(16) + "/parcels/" + b64u(16) + "/records/0 HTTP/1.1\r\n"
                    + "Host: localhost:" + port() + "\r\nContent-Type: application/octet-stream\r\nContent-Length: 128\r\n"
                    + "X-Ticket: " + b64u(16) + "\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            String answer = new String(visitor.getInputStream().readAllBytes(), StandardCharsets.UTF_8); // Until it is cut.
            assertTrue(answer.startsWith("HTTP/1.1 404"), answer);
            assertTrue(answer.contains("{\"reason\":\"gone\"}"), answer);
            assertTrue(answer.toLowerCase(Locale.ROOT).contains("\r\nconnection: close\r\n"), answer);
        }
    }

    @Test
    void whenLoginsEnd() throws Exception {
        start(true);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan");
        App admin = new App().signIn("admin");
        Visitor hoa = new Visitor();
        String link = laptop.smallLink(0);
        assertEquals(201, laptop.json("/held", laptop.parcel(100, 0)).statusCode()); // Never finished.
        String inbox = laptop.inbox(1000);
        hoa.announce(inbox, 100);
        assertEquals(302, laptop.post("/logout").statusCode());
        assertEquals(Set.of(link), files());
        refused(404, "gone", hoa.get("/open/inboxes/" + inbox));
        assertEquals(200, hoa.get("/open/links/" + link).statusCode());

        HttpResponse<byte[]> changed = phone.call("PUT", "/update-password", BodyPublishers.ofString(MAPPER.writeValueAsString(
                Map.of("currentPassword", hash(PASSWORD), "newPassword", hash("Another-Pass-2027")))), "Content-Type", "application/json");
        assertEquals(200, changed.statusCode());
        assertEquals(200, hoa.get("/open/links/" + link).statusCode(), "links belong to the account");
        assertEquals(200, admin.call("PUT", "/admin/update-username", BodyPublishers.ofString(
                "{\"oldUsername\":\"lan\",\"newUsername\":\"thu\"}"), "Content-Type", "application/json").statusCode());
        server.getBean(HeldFiles.class).tidy(); // Runs once a minute.
        assertEquals(200, hoa.get("/open/links/" + link).statusCode(), "also under another name");
        assertEquals(1, server.getBean(HeldFiles.class).parcels("thu").size());

        App minh = new App().signIn("minh");
        String minhs = minh.smallLink(0);
        for (String[] step : new String[][] { { "DELETE", "/admin/delete-user", "{\"username\":\"thu\"}", link },
                { "PUT", "/admin/toggle-user-status", "{\"username\":\"minh\",\"enabled\":\"false\"}", minhs } }) {
            assertEquals(200, hoa.get("/open/links/" + step[3]).statusCode());
            assertEquals(200, admin.call(step[0], step[1], BodyPublishers.ofString(step[2]), "Content-Type", "application/json").statusCode());
            server.getBean(HeldFiles.class).tidy();
            refused(404, "gone", hoa.get("/open/links/" + step[3]));
        }
        assertEquals(Set.of(), files());
    }

    /* ---- Attacks ---- */

    @Test
    void nobodyLearnsWhyThereIsNoSuchLink() throws Exception {
        start(false);
        App laptop = new App().signIn("lan");
        Visitor hoa = new Visitor();
        String ended = laptop.smallLink(1);
        hoa.delete("/open/links/" + ended + "/downloads", "X-Ticket", hoa.download(ended));
        String deleted = laptop.smallLink(0);
        laptop.delete("/held/" + deleted);
        Map<String, Object> unfinished = laptop.parcel(100, 0);
        String coming = (String) unfinished.get("id");
        assertEquals(201, laptop.json("/held", unfinished).statusCode());
        String inbox = laptop.inbox(1000);
        String closed = laptop.inbox(1000);
        laptop.delete("/inboxes/" + closed);
        Map<String, Object> parcel = Map.of("id", b64u(16), "note", b64u(300), "plainBytes", 100);
        Set<String> answers = new TreeSet<>();
        for (String id : List.of(ended, deleted, coming, inbox, b64u(16), "x", "a".repeat(22), "...", "%C3%A0%20", "a".repeat(5000))) {
            for (HttpResponse<byte[]> answer : List.of(hoa.get("/open/links/" + id), hoa.post("/open/links/" + id + "/downloads"),
                    hoa.get("/open/links/" + id + "/records/0", "X-Ticket", b64u(16)))) {
                answers.add(answer.statusCode() + new String(answer.body(), StandardCharsets.UTF_8) + names(answer));
            }
        }
        for (String id : List.of(closed, ended, deleted, b64u(16), "x")) {
            for (HttpResponse<byte[]> answer : List.of(hoa.get("/open/inboxes/" + id), hoa.json("/open/inboxes/" + id + "/parcels", parcel))) {
                answers.add(answer.statusCode() + new String(answer.body(), StandardCharsets.UTF_8) + names(answer));
            }
        }
        assertEquals(1, answers.size(), answers.toString());
        assertTrue(answers.iterator().next().startsWith("404{\"reason\":\"gone\"}"), answers.toString());
    }

    private static Set<String> names(HttpResponse<?> answer) {
        Set<String> names = new TreeSet<>(answer.headers().map().keySet());
        // They only say whether the connection goes on, and that depends on how soon the body came.
        names.removeAll(Set.of("connection", "keep-alive", "transfer-encoding"));
        return names;
    }

    @Test
    void pagesOfOtherSitesAreTurnedAway() throws Exception {
        start(false);
        App laptop = new App().signIn("lan");
        String link = laptop.smallLink(0);
        String inbox = laptop.inbox(1000);
        Visitor hoa = new Visitor();
        for (String origin : List.of("https://evil.example", "http://localhost:1", "null", "http://localhost.evil.example:" + port())) {
            assertEquals(403, hoa.get("/open/links/" + link, "Origin", origin).statusCode(), origin);
            assertEquals(403, hoa.post("/open/links/" + link + "/downloads", "Origin", origin).statusCode());
            assertEquals(403, hoa.call("POST", "/open/inboxes/" + inbox + "/parcels", BodyPublishers.ofString("{}"), "Origin", origin,
                    "Content-Type", "application/json").statusCode());
        }
        HttpResponse<byte[]> own = hoa.post("/open/links/" + link + "/downloads", "Origin", "http://localhost:" + port());
        assertEquals(200, own.statusCode());
        assertTrue(own.headers().firstValue("Access-Control-Allow-Origin").isEmpty());
        for (String method : List.of("PUT", "PATCH", "OPTIONS", "TRACE")) {
            assertTrue(Set.of(400, 405, 200).contains(hoa.call(method, "/open/links/" + link, BodyPublishers.noBody()).statusCode()), method);
        }
        assertEquals(List.of(), hoa.cookies.getCookieStore().getCookies(), "errors leave no session behind either");
    }

    /** One request without any library, so that it can be as rude as it wants. */
    private Socket ask(String request, String address, String... headers) throws Exception {
        Socket socket = new Socket();
        socket.connect(new InetSocketAddress("localhost", port()));
        socket.setSoTimeout(20_000);
        StringBuilder head = new StringBuilder(request + " HTTP/1.1\r\nHost: localhost:" + port() + "\r\nX-Forwarded-For: " + address + "\r\n");
        for (String header : headers) {
            head.append(header).append("\r\n");
        }
        socket.getOutputStream().write(head.append("\r\n").toString().getBytes(StandardCharsets.US_ASCII));
        return socket;
    }

    /** What comes until the server closes the connection. Null when it does not within so many seconds. */
    private static String untilClosed(Socket socket, int seconds) throws Exception {
        socket.setSoTimeout(seconds * 1000);
        StringBuilder said = new StringBuilder();
        byte[] some = new byte[8192];
        try {
            for (int got; (got = socket.getInputStream().read(some)) >= 0;) {
                said.append(new String(some, 0, got, StandardCharsets.UTF_8));
            }
        } catch (SocketTimeoutException e) {
            return null;
        } catch (IOException e) {
            // Cut while something was still on its way to the server.
        }
        return said.toString();
    }

    @Test
    void whoeverHasNoLinkGetsNoThreadHoweverMuchIsPromised() throws Exception {
        start(false);
        App laptop = new App().signIn("lan");
        String inbox = laptop.inbox(100 * RECORD);
        String[] parcel = new Visitor().announce(inbox, 8 * PIECE);
        String own = "/open/inboxes/" + inbox + "/parcels/" + parcel[0] + "/records/0";
        String large = "Content-Length: " + 8 * RECORD;
        String records = "Content-Type: application/octet-stream";
        String json = "Content-Type: application/json";
        String[][] promises = {
                { "404", "PUT " + own, records, large },
                { "404", "PUT " + own, records, large, "X-Ticket: " + b64u(16) },
                { "404", "PUT /open/inboxes/" + b64u(16) + "/parcels/" + b64u(16) + "/records/0", records, large },
                { "404", "PUT " + own, records, "Transfer-Encoding: chunked" },
                { "404", "POST /open/inboxes/" + b64u(16) + "/parcels", json, "Content-Length: 5000" },
                { "415", "POST /open/inboxes/" + inbox + "/parcels", "Content-Type: multipart/form-data; boundary=x", large },
                { "415", "PUT " + own, "Content-Type: application/x-www-form-urlencoded", "Content-Length: 1000000000", "X-Ticket: " + parcel[1] },
                { "405", "DELETE " + own, json, large },
                { "403", "PUT " + own, records, large, "Origin: https://evil.example", "X-Ticket: " + parcel[1] },
                { "405", "POST /get", json, large },
        };
        List<Socket> open = new ArrayList<>();
        for (int i = 0; i < 25; i++) { // More than there are threads.
            for (String[] promise : promises) {
                open.add(ask(promise[1], "198.51.100." + i, Arrays.copyOfRange(promise, 2, promise.length)));
            }
        }
        long began = System.nanoTime();
        assertEquals(200, new Visitor().get("/health").statusCode());
        assertTrue(Duration.ofNanos(System.nanoTime() - began).toSeconds() < 5);
        for (int i = 0; i < open.size(); i++) {
            String said = untilClosed(open.get(i), 10);
            String[] promise = promises[i % promises.length];
            assertNotNull(said, "still open: " + promise[1]);
            assertTrue(said.startsWith("HTTP/1.1 " + promise[0]), promise[1] + ": " + said);
            assertFalse(said.contains("Set-Cookie"), said);
            open.get(i).close();
        }
        assertEquals(0, Files.size(folder.resolve("held").resolve(parcel[0])));
    }

    @Test
    void withALinkAnAddressKeepsOnlyFourThreads() throws Exception {
        start(false);
        App laptop = new App().signIn("lan");
        String inbox = laptop.inbox(1000L * RECORD);
        List<Socket> crawling = new ArrayList<>();
        Visitor hoa = new Visitor();
        String[] parcel = hoa.announce(inbox, 8 * PIECE);
        String own = "/open/inboxes/" + inbox + "/parcels/" + parcel[0];
        crawling.add(ask("PUT " + own + "/records/0", hoa.address, "Content-Type: application/octet-stream",
                "Content-Length: " + RECORD, "X-Ticket: " + parcel[1]));
        for (int i = 0; i < 3; i++) {
            crawling.add(ask("POST /open/inboxes/" + inbox + "/parcels", hoa.address, "Content-Type: application/json", "Content-Length: 500"));
        }
        Thread.sleep(1000);
        for (int i = 0; i < 100; i++) { // Only answered, each in a moment.
            String said = untilClosed(ask("PUT " + own + "/records/0", hoa.address, "Content-Type: application/octet-stream",
                    "Content-Length: " + 8 * RECORD, "X-Ticket: " + parcel[1]), 5);
            assertTrue(said != null && said.startsWith("HTTP/1.1 429") && said.contains("busy"), said);
        }
        is(200, "{\"received\":0}", hoa.get(own, "X-Ticket", parcel[1]));
        Visitor other = new Visitor();
        other.address = "192.0.2.2";
        other.announce(inbox, 100);
        for (Socket socket : crawling) {
            socket.close();
        }
        for (int i = 0; i < 100 && MAPPER.readTree(hoa.get(own, "X-Ticket", parcel[1]).body()).path("received").asInt() == 0; i++) {
            Thread.sleep(100);
            try {
                hoa.put(own + "/records/0", random(RECORD), parcel[1]);
            } catch (IOException e) {
                // Still busy, and cut before all of it was sent.
            }
        }
        is(200, "{\"received\":1}", hoa.get(own, "X-Ticket", parcel[1]));
    }

    @Test
    void somebodyWhoAsksAgainAndAgainHasToWait() throws Exception {
        start(false);
        String link = new App().signIn("lan").smallLink(0);
        Visitor hoa = new Visitor();
        int answered = 0;
        HttpResponse<byte[]> refused;
        while ((refused = hoa.post("/open/links/" + (answered % 2 == 0 ? link : b64u(16)) + "/downloads")).statusCode() != 429) {
            assertEquals(answered++ % 2 == 0 ? 200 : 404, refused.statusCode());
        }
        assertTrue(answered >= 60 && answered < 70, answered + " times"); // One more every ten seconds.
        is(429, "{\"reason\":\"wait\",\"minutes\":1}", refused);
        assertEquals("60", refused.headers().firstValue("Retry-After").orElse(""));
        assertEquals(200, hoa.get("/open/links/" + link).statusCode(), "looking is still possible");
        hoa.address = "192.0.2.2";
        hoa.download(link);
    }

    @Test
    void theAccountPaysForFilesAndTheAddressForEverythingElse() throws Exception {
        start(false, "CC_FILE_RELAY_DAILY_MiB=200");
        App laptop = new App().signIn("lan");
        String link = laptop.link(random(8 * RECORD), 8 * PIECE, 0);
        Visitor hoa = new Visitor();
        // More than a visitor may load of the pages.
        for (int i = 0; i < 5; i++) {
            String ticket = hoa.download(link);
            for (int j = 0; j < 2; j++) {
                assertEquals(8 * RECORD, hoa.get("/open/links/" + link + "/records/0?count=8", "X-Ticket", ticket).body().length);
            }
            refused(404, "gone", hoa.get("/open/links/" + link + "/records/0", "X-Ticket", ticket));
        }
        assertEquals(405, hoa.call("HEAD", "/open/links/" + link + "/records/0", BodyPublishers.noBody()).statusCode());
        assertEquals(200, hoa.get("/open/links/" + link).statusCode());
        long used = server.getBean(TrafficBudget.class).month().usedBytes();
        assertTrue(used >= 11L * 8 * RECORD && used < 11L * 8 * RECORD + PIECE, used + " bytes counted");
        for (int i = 0; i < 4; i++) {
            String ticket = hoa.download(link);
            hoa.get("/open/links/" + link + "/records/0?count=8", "X-Ticket", ticket);
            hoa.get("/open/links/" + link + "/records/0?count=8", "X-Ticket", ticket);
        }
        is(429, "{\"reason\":\"usedUp\",\"until\":\"day\"}", hoa.post("/open/links/" + link + "/downloads"));
        assertEquals("day", MAPPER.readTree(hoa.get("/open/links/" + link).body()).get("usedUp").asText());
        laptop.link(random(8 * RECORD), 8 * PIECE, 0); // There is always something left for the owner.
    }

    @Test
    void bothPagesAreThereForEverybody() throws Exception {
        start(true);
        Visitor hoa = new Visitor();
        int before = sessions();
        for (String path : List.of("/get", "/give")) {
            HttpResponse<byte[]> page = hoa.get(path);
            String html = new String(page.body(), StandardCharsets.UTF_8);
            assertEquals(200, page.statusCode());
            assertTrue(Pattern.compile("src=\"/assets/js/held-core-[0-9a-f]{32}\\.js\"").matcher(html).find());
            assertFalse(html.contains("_csrf") || html.contains("held.offHeading"));
            Matcher files = Pattern.compile("(?:src|href)=\"(/assets/[^\"#?]+)").matcher(html);
            while (files.find()) {
                assertEquals(200, hoa.get(files.group(1)).statusCode(), files.group(1));
            }
            Map.of("Referrer-Policy", "no-referrer", "X-Frame-Options", "DENY", "Content-Security-Policy", "default-src 'self'; "
                    + "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'").forEach((name, value) ->
                            assertEquals(List.of(value), page.headers().allValues(name), name));
            assertTrue(page.headers().firstValue("Cache-Control").orElse("").contains("no-store"));
            assertEquals(405, hoa.post(path).statusCode());
        }
        assertEquals(404, hoa.get("/open/x").statusCode());
        assertEquals(before, sessions());

        start(true, "CC_LINKS_ENABLED=false");
        for (String path : List.of("/get", "/give")) {
            String html = new String(hoa.get(path).body(), StandardCharsets.UTF_8);
            assertTrue(html.contains("held.offHeading"));
            assertFalse(html.contains("held-core"));
        }
        refused(403, "off", hoa.get("/open/links/" + b64u(16)));
        refused(403, "off", hoa.post("/open/links/" + b64u(16) + "/downloads"));
        refused(403, "off", hoa.get("/open/inboxes/" + b64u(16)));
        App laptop = new App().signIn("lan");
        assertFalse(MAPPER.readTree(laptop.get("/file-sharing").body()).get("held").get("links").asBoolean());
        refused(403, "off", laptop.json("/held", laptop.parcel(100, 0)));
        refused(403, "off", laptop.json("/inboxes", Map.of("id", b64u(16), "seconds", DAY, "mostBytes", 100)));
    }

    @Test
    void theLogSaysNothingAboutPeople() throws Exception {
        start(false);
        Logger root = (Logger) LoggerFactory.getLogger(org.slf4j.Logger.ROOT_LOGGER_NAME);
        ListAppender<ILoggingEvent> log = new ListAppender<>();
        log.start();
        App laptop = new App().signIn("lan");
        root.addAppender(log);
        List<String> secrets = new ArrayList<>(List.of(laptop.id(), "192.0.2.77"));
        try {
            Visitor hoa = new Visitor();
            hoa.address = "192.0.2.77";
            String link = laptop.smallLink(1);
            String ticket = hoa.download(link);
            hoa.get("/open/links/" + link + "/records/0", "X-Ticket", ticket);
            hoa.delete("/open/links/" + link + "/downloads", "X-Ticket", ticket);
            String inbox = laptop.inbox(1000);
            String[] parcel = hoa.announce(inbox, 100);
            hoa.put("/open/inboxes/" + inbox + "/parcels/" + parcel[0] + "/records/0", random(128), parcel[1]);
            hoa.post("/open/inboxes/" + inbox + "/parcels/" + parcel[0] + "/ready", "X-Ticket", parcel[1]);
            laptop.json("/held/" + parcel[0] + "/taken", Map.of("result", "saved"));
            secrets.addAll(List.of(ticket, parcel[1]));
        } finally {
            root.detachAppender(log);
        }
        String said = List.copyOf(log.list).stream().map(ILoggingEvent::getFormattedMessage).collect(Collectors.joining("\n"));
        assertTrue(said.contains("usedUp") && said.contains("saved"), said);
        assertFalse(Pattern.compile("\\blan\\b").matcher(said).find(), said);
        secrets.forEach(secret -> assertFalse(said.contains(secret), said));
    }
}
