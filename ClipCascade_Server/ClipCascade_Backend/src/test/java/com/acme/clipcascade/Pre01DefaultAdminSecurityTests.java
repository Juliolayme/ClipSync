package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileSystems;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.AclEntry;
import java.nio.file.attribute.AclFileAttributeView;
import java.nio.file.attribute.PosixFilePermission;
import java.nio.file.attribute.PosixFilePermissions;
import java.nio.file.attribute.UserPrincipal;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.context.ConfigurableApplicationContext;

import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.service.UserService;
import com.acme.clipcascade.utils.AdminBootstrapHelper;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/**
 * Gate 2 PRE-01 security and lifecycle tests:
 * 1. Fresh DB without CC_ADMIN_INITIAL_PASSWORD generates CSPRNG bootstrap password to owner-only file
 *    (creating missing parent dirs), logs ONLY the path (never password), rejects admin123,
 *    allows login with bootstrap password, and deletes the file when admin changes password.
 * 2. CC_ADMIN_INITIAL_PASSWORD < 12 chars or "admin123" aborts startup without creating any user.
 * 3. Unwritable bootstrap password file path aborts startup without creating any user.
 * 4. Legacy DB with admin123 logs WARN on startup, blocks /admin/** with 403 while keeping
 *    /admin/default-password-status and clipboard sync available, and unblocks /admin/** after password change.
 */
@ExtendWith(OutputCaptureExtension.class)
public class Pre01DefaultAdminSecurityTests {

    private final ObjectMapper objectMapper = new ObjectMapper();

    private ConfigurableApplicationContext startApp(Map<String, Object> props) {
        SpringApplication app = new SpringApplication(ClipCascadeApplication.class);
        String[] args = props.entrySet().stream()
                .map(e -> "--" + e.getKey() + "=" + e.getValue())
                .toArray(String[]::new);
        return app.run(args);
    }

    private Map<String, Object> baseProps(String dbName) {
        return new java.util.HashMap<>(Map.of(
                "server.port", "0",
                "CC_P2P_ENABLED", "false",
                "CC_BFA_CACHE_ENABLED", "false",
                "CC_LOG_BRUTE_FORCE_TRACKER_ENABLED", "false",
                "CC_DONATIONS_ENABLED", "false",
                "spring.datasource.url", "jdbc:h2:mem:" + dbName + ";DB_CLOSE_DELAY=-1"));
    }

    private record AuthSession(HttpClient client, String csrfHeader, String csrfToken) {}

    private HttpResponse<String> attemptLogin(String baseUrl, HttpClient client, String username, String preHash)
            throws Exception {
        HttpResponse<String> loginPage = client.send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/login")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, loginPage.statusCode());
        Matcher m = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"").matcher(loginPage.body());
        assertTrue(m.find(), "CSRF token must be present in /login");
        String form = "username=" + URLEncoder.encode(username, StandardCharsets.UTF_8)
                + "&password=" + URLEncoder.encode(preHash, StandardCharsets.UTF_8)
                + "&_csrf=" + URLEncoder.encode(m.group(1), StandardCharsets.UTF_8);
        return client.send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/login"))
                        .header("Content-Type", "application/x-www-form-urlencoded")
                        .POST(HttpRequest.BodyPublishers.ofString(form))
                        .build(),
                HttpResponse.BodyHandlers.ofString());
    }

    private AuthSession login(String baseUrl, String username, String preHash) throws Exception {
        CookieManager cookies = new CookieManager(null, CookiePolicy.ACCEPT_ALL);
        HttpClient client = HttpClient.newBuilder()
                .cookieHandler(cookies)
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();
        HttpResponse<String> resp = attemptLogin(baseUrl, client, username, preHash);
        assertEquals(302, resp.statusCode());
        assertFalse(resp.headers().firstValue("Location").orElse("").contains("error"),
                "Expected successful login, got redirect: " + resp.headers().firstValue("Location"));
        HttpResponse<String> csrfResp = client.send(
                HttpRequest.newBuilder(URI.create(baseUrl + "/csrf-token")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, csrfResp.statusCode());
        JsonNode csrfJson = objectMapper.readTree(csrfResp.body());
        return new AuthSession(client, csrfJson.get("headerName").asText(), csrfJson.get("token").asText());
    }

    @Test
    void freshDbGeneratesBootstrapFileCreatesParentDirSetsOwnerOnlyPermsLogsOnlyPathAndDeletesOnChange(
            @TempDir Path tempDir, CapturedOutput output) throws Exception {
        // Nested non-existent parent dir (simulates external DB where database/ does not exist)
        Path bootstrapPath = tempDir.resolve("nested/dir/initial_admin_password.txt");
        assertFalse(Files.exists(bootstrapPath.getParent()));

        Map<String, Object> props = baseProps("pre01_bootstrap_test");
        props.put("CC_ADMIN_BOOTSTRAP_PASSWORD_FILE", bootstrapPath.toString());

        try (ConfigurableApplicationContext ctx = startApp(props)) {
            assertTrue(Files.isRegularFile(bootstrapPath), "Bootstrap password file must be created");
            String bootstrapPassword = Files.readString(bootstrapPath, StandardCharsets.UTF_8).trim();
            assertEquals(AdminBootstrapHelper.GENERATED_PASSWORD_LENGTH, bootstrapPassword.length());
            assertNotEquals(ServerConstants.DEFAULT_ADMIN_PASSWORD, bootstrapPassword);

            // Verify owner-only permissions
            if (FileSystems.getDefault().supportedFileAttributeViews().contains("posix")) {
                Set<PosixFilePermission> perms = Files.getPosixFilePermissions(bootstrapPath);
                assertEquals(PosixFilePermissions.fromString("rw-------"), perms,
                        "POSIX permissions must be 0600 (rw-------)");
            } else {
                AclFileAttributeView aclView = Files.getFileAttributeView(bootstrapPath, AclFileAttributeView.class);
                if (aclView != null) {
                    UserPrincipal owner = Files.getOwner(bootstrapPath);
                    List<AclEntry> entries = aclView.getAcl();
                    assertEquals(1, entries.size(), "Windows ACL must contain only the owner entry");
                    assertEquals(owner, entries.get(0).principal(), "Windows ACL principal must be file owner");
                }
            }

            // Verify logs contain the file path but NEVER the bootstrap password
            String absPathStr = bootstrapPath.toAbsolutePath().normalize().toString();
            String consoleLogs = output.getAll();
            assertTrue(consoleLogs.contains(absPathStr), "Startup log must include bootstrap password file path");
            assertFalse(consoleLogs.contains(bootstrapPassword), "Bootstrap password must NEVER be logged");

            int port = Integer.parseInt(ctx.getEnvironment().getProperty("local.server.port"));
            String baseUrl = "http://localhost:" + port;
            MessageDigest sha = ctx.getBean(MessageDigest.class);

            // admin123 must be rejected
            HttpClient rejectClient = HttpClient.newBuilder()
                    .cookieHandler(new CookieManager(null, CookiePolicy.ACCEPT_ALL))
                    .followRedirects(HttpClient.Redirect.NEVER)
                    .build();
            String admin123PreHash = HashingUtility.preHashPassword(ServerConstants.DEFAULT_ADMIN_PASSWORD, sha);
            HttpResponse<String> badLogin = attemptLogin(baseUrl, rejectClient, "admin", admin123PreHash);
            assertTrue(badLogin.headers().firstValue("Location").orElse("").contains("error"),
                    "admin123 must be rejected on fresh installation");

            // Bootstrap password must log in
            String bootstrapPreHash = HashingUtility.preHashPassword(bootstrapPassword, sha);
            AuthSession session = login(baseUrl, "admin", bootstrapPreHash);

            // Changing admin password must delete the bootstrap file
            String newPreHash = HashingUtility.preHashPassword("RotatedAdminPass#2026", sha);
            String body = objectMapper.writeValueAsString(Map.of(
                    "currentPassword", bootstrapPreHash,
                    "newPassword", newPreHash));
            HttpResponse<String> changeResp = session.client().send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/update-password"))
                            .header("Content-Type", "application/json")
                            .header(session.csrfHeader(), session.csrfToken())
                            .PUT(HttpRequest.BodyPublishers.ofString(body))
                            .build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, changeResp.statusCode());
            assertFalse(Files.exists(bootstrapPath),
                    "Bootstrap password file must be deleted after admin changes password");
        }
    }

    @Test
    void invalidInitialPasswordsAndUnwritableBootstrapPathAbortStartup() {
        // 1. Shorter than 12 chars -> fails startup
        Map<String, Object> shortProps = baseProps("pre01_short_pw");
        shortProps.put("CC_ADMIN_INITIAL_PASSWORD", "short12345");
        assertThrows(Exception.class, () -> {
            try (ConfigurableApplicationContext ignored = startApp(shortProps)) {
                fail("Startup must fail when CC_ADMIN_INITIAL_PASSWORD is shorter than 12 characters");
            }
        });

        // 2. admin123 -> fails startup
        Map<String, Object> defaultProps = baseProps("pre01_default_pw");
        defaultProps.put("CC_ADMIN_INITIAL_PASSWORD", ServerConstants.DEFAULT_ADMIN_PASSWORD);
        assertThrows(Exception.class, () -> {
            try (ConfigurableApplicationContext ignored = startApp(defaultProps)) {
                fail("Startup must fail when CC_ADMIN_INITIAL_PASSWORD is admin123");
            }
        });

        // 3. Unwritable bootstrap file path (existing directory) -> fails startup cleanly
        Map<String, Object> badPathProps = baseProps("pre01_unwritable_path");
        badPathProps.put("CC_ADMIN_BOOTSTRAP_PASSWORD_FILE", Path.of(".").toAbsolutePath().toString());
        assertThrows(Exception.class, () -> {
            try (ConfigurableApplicationContext ignored = startApp(badPathProps)) {
                fail("Startup must fail when bootstrap password file cannot be written");
            }
        });
    }

    @Test
    void legacyAdmin123BlocksAdminEndpointsAllowsSyncAndUnblocksAfterPasswordChange(
            @TempDir Path tempDir, CapturedOutput output) throws Exception {
        // First boot with a valid password, then simulate an existing legacy DB row with admin123
        String dbName = "pre01_legacy_admin123";
        Map<String, Object> props = baseProps(dbName);
        props.put("CC_ADMIN_INITIAL_PASSWORD", "TempInitPassword#2026");

        try (ConfigurableApplicationContext ctx = startApp(props)) {
            UserService userService = ctx.getBean(UserService.class);
            MessageDigest sha = ctx.getBean(MessageDigest.class);
            String admin123PreHash = HashingUtility.preHashPassword(ServerConstants.DEFAULT_ADMIN_PASSWORD, sha);
            // Simulate legacy DB where admin still has admin123
            userService.updatePassword("admin", admin123PreHash);
            assertTrue(userService.usesDefaultAdminPassword("admin"));
        }

        // Now reboot against the SAME H2 in-memory DB (DB_CLOSE_DELAY=-1) to verify startup WARN + /admin/** block
        Map<String, Object> rebootProps = baseProps(dbName);
        rebootProps.put("CC_ADMIN_BOOTSTRAP_PASSWORD_FILE",
                tempDir.resolve("should_not_be_created.txt").toString());

        try (ConfigurableApplicationContext ctx = startApp(rebootProps)) {
            // Startup must NOT overwrite legacy user or create a bootstrap file
            assertFalse(Files.exists(tempDir.resolve("should_not_be_created.txt")));

            // Verify WARN logged on startup
            String consoleLogs = output.getAll();
            assertTrue(consoleLogs.contains("WARN") && consoleLogs.contains("legacy default password"),
                    "Startup must log a WARN when legacy admin123 password is still active");

            int port = Integer.parseInt(ctx.getEnvironment().getProperty("local.server.port"));
            String baseUrl = "http://localhost:" + port;
            MessageDigest sha = ctx.getBean(MessageDigest.class);
            String admin123PreHash = HashingUtility.preHashPassword(ServerConstants.DEFAULT_ADMIN_PASSWORD, sha);

            AuthSession session = login(baseUrl, "admin", admin123PreHash);

            // /admin/** endpoints must be blocked with 403
            HttpResponse<String> adminUsersBlocked = session.client().send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/admin/users")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(403, adminUsersBlocked.statusCode(), "/admin/users must be blocked with 403");

            HttpResponse<String> adminAllBlocked = session.client().send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/admin/all-users")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(403, adminAllBlocked.statusCode(), "/admin/all-users must be blocked with 403");

            // /admin/default-password-status must still work so UI can warn admin
            HttpResponse<String> statusResp = session.client().send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/admin/default-password-status")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, statusResp.statusCode());
            assertTrue(statusResp.body().contains("\"usingDefaultPassword\":true"));

            // Clipboard sync / non-admin endpoints must remain available
            HttpResponse<String> maxSizeResp = session.client().send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/max-size")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, maxSizeResp.statusCode(), "Sync endpoints must remain available");

            HttpResponse<String> recipientsResp = session.client().send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/clipbinary/recipients")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, recipientsResp.statusCode(), "Binary clipboard endpoint must remain available");

            // Admin rotates password via /update-password -> /admin/** immediately unblocks
            String newPreHash = HashingUtility.preHashPassword("StrongRotatedAdmin#2026", sha);
            String body = objectMapper.writeValueAsString(Map.of(
                    "currentPassword", admin123PreHash,
                    "newPassword", newPreHash));
            HttpResponse<String> changeResp = session.client().send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/update-password"))
                            .header("Content-Type", "application/json")
                            .header(session.csrfHeader(), session.csrfToken())
                            .PUT(HttpRequest.BodyPublishers.ofString(body))
                            .build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, changeResp.statusCode());

            AuthSession newSession = login(baseUrl, "admin", newPreHash);
            HttpResponse<String> adminUsersAllowed = newSession.client().send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/admin/users")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertEquals(200, adminUsersAllowed.statusCode(),
                    "/admin/users must be unblocked after admin changes password");
        }
    }

    private HttpResponse<String> sendRaw(AuthSession session, String method, String url, String body)
            throws Exception {
        // URI.create keeps the percent signs exactly as an attacker would send them.
        return session.client().send(
                HttpRequest.newBuilder(URI.create(url))
                        .header("Content-Type", "application/json")
                        .header(session.csrfHeader(), session.csrfToken())
                        .method(method, HttpRequest.BodyPublishers.ofString(body))
                        .build(),
                HttpResponse.BodyHandlers.ofString());
    }

    /** Starts the app with an admin who still has admin123 and returns the running context. */
    private ConfigurableApplicationContext startLegacyApp(Map<String, Object> props) {
        props.put("CC_ADMIN_INITIAL_PASSWORD", "TempInitPassword#2026");
        ConfigurableApplicationContext ctx = startApp(props);
        ctx.getBean(UserService.class).updatePassword("admin", HashingUtility.preHashPassword(
                ServerConstants.DEFAULT_ADMIN_PASSWORD, ctx.getBean(MessageDigest.class)));
        return ctx;
    }

    private AuthSession loginAsLegacyAdmin(ConfigurableApplicationContext ctx, String baseUrl) throws Exception {
        return login(baseUrl, "admin", HashingUtility.preHashPassword(
                ServerConstants.DEFAULT_ADMIN_PASSWORD, ctx.getBean(MessageDigest.class)));
    }

    @Test
    void legacyAdmin123CannotReachAdminEndpointsBySpellingThePathDifferently() throws Exception {
        try (ConfigurableApplicationContext ctx = startLegacyApp(baseProps("pre01_encoded_paths"))) {
            UserService userService = ctx.getBean(UserService.class);
            String baseUrl = "http://localhost:" + ctx.getEnvironment().getProperty("local.server.port");
            AuthSession session = loginAsLegacyAdmin(ctx, baseUrl);
            String password = HashingUtility.preHashPassword("Some-User-Pass-1", ctx.getBean(MessageDigest.class));

            List<String> problems = new ArrayList<>();
            int number = 0;
            // The first group reaches the controller, so only the block can refuse it.
            for (String path : List.of("/admin/register-user", "/%61dmin/register-user", "/admi%6e/register-user",
                    "/admin/register%2Duser", "/%61%64%6d%69%6e/%72egister-user")) {
                String name = "intruder" + number++;
                String body = objectMapper.writeValueAsString(
                        Map.of("username", name, "password", password, "role", "USER"));
                int status = sendRaw(session, "POST", baseUrl + path, body).statusCode();
                if (status != 403 || userService.userExists(name)) {
                    problems.add(path + " -> " + status + ", user created: " + userService.userExists(name));
                }
            }
            // The second group is refused earlier (firewall) or names nothing. No user may appear either way.
            for (String path : List.of("//admin/register-user", "/admin//register-user", "/admin/register-user/",
                    "/admin;a=b/register-user", "/admin/register-user;a=b", "/ADMIN/register-user",
                    "/x/../admin/register-user", "/x/%2e%2e/admin/register-user", "/./admin/register-user",
                    "/%2561dmin/register-user", "/admin%2fregister-user")) {
                String name = "intruder" + number++;
                String body = objectMapper.writeValueAsString(
                        Map.of("username", name, "password", password, "role", "USER"));
                int status = sendRaw(session, "POST", baseUrl + path, body).statusCode();
                if (status < 400 || userService.userExists(name)) {
                    problems.add(path + " -> " + status + ", user created: " + userService.userExists(name));
                }
            }
            assertEquals(List.of(), problems, "admin work was possible with admin123");
        }
    }

    @Test
    void legacyAdmin123IsBlockedOnEveryAdminEndpointAlsoUnderAContextPath() throws Exception {
        Map<String, Object> props = baseProps("pre01_context_path");
        props.put("server.servlet.context-path", "/clip");
        try (ConfigurableApplicationContext ctx = startLegacyApp(props)) {
            String baseUrl = "http://localhost:" + ctx.getEnvironment().getProperty("local.server.port") + "/clip";
            AuthSession session = loginAsLegacyAdmin(ctx, baseUrl);

            // Ask Spring MVC itself, so an endpoint added later is covered too.
            var mapping = ctx.getBean("requestMappingHandlerMapping",
                    org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerMapping.class);
            int checked = 0;
            for (var info : mapping.getHandlerMethods().keySet()) {
                for (String pattern : info.getPatternValues()) {
                    if (!pattern.startsWith("/admin")) {
                        continue;
                    }
                    String method = info.getMethodsCondition().getMethods().iterator().next().name();
                    int expected = pattern.equals("/admin/default-password-status") ? 200 : 403;
                    for (String path : List.of(pattern, pattern.replace("/admin", "/%61dmin"))) {
                        assertEquals(expected, sendRaw(session, method, baseUrl + path, "{}").statusCode(),
                                method + " " + path);
                    }
                    checked++;
                }
            }
            assertTrue(checked > 15, "only " + checked + " admin endpoints were found");
        }
    }

    @Test
    void bootstrapPasswordIsNeverWrittenThroughASymbolicLink(@TempDir Path tempDir) throws Exception {
        Path elsewhere = Files.writeString(tempDir.resolve("elsewhere.txt"), "untouched");
        Path target = Files.createSymbolicLink(tempDir.resolve("initial_admin_password.txt"), elsewhere);

        AdminBootstrapHelper.writeBootstrapPasswordFile(target, "Bootstrap-Secret-1");

        assertEquals("untouched", Files.readString(elsewhere), "the password followed the link");
        assertFalse(Files.isSymbolicLink(target));
        assertEquals("Bootstrap-Secret-1", Files.readString(target).trim());
        try (var files = Files.list(tempDir)) {
            assertEquals(2, files.count(), "no temporary file may stay behind");
        }
    }

    @Test
    @org.junit.jupiter.api.condition.DisabledOnOs(
            value = org.junit.jupiter.api.condition.OS.WINDOWS,
            disabledReason = "Windows decides about open files in its own way; the ACL is checked in the first test")
    void bootstrapPasswordIsNotReadableThroughAFileSomeoneAlreadyOpened(@TempDir Path tempDir) throws Exception {
        Path target = Files.writeString(tempDir.resolve("initial_admin_password.txt"), "");
        Files.setPosixFilePermissions(target, PosixFilePermissions.fromString("rw-rw-rw-"));
        try (var openedBefore = Files.newInputStream(target)) {
            AdminBootstrapHelper.writeBootstrapPasswordFile(target, "Bootstrap-Secret-2");
            assertEquals("", new String(openedBefore.readAllBytes(), StandardCharsets.UTF_8),
                    "whoever had the old file open can read the password");
        }
        assertEquals(PosixFilePermissions.fromString("rw-------"), Files.getPosixFilePermissions(target));
    }

    @Test
    void bootstrapPasswordIsNotWrittenWhereTheOwnerCannotBeEnforced(@TempDir Path tempDir) throws Exception {
        // A zip file system has neither POSIX permissions nor an ACL.
        try (var zip = FileSystems.newFileSystem(tempDir.resolve("disk.zip"), Map.of("create", "true"))) {
            Path target = zip.getPath("/data/initial_admin_password.txt");
            assertThrows(java.io.IOException.class,
                    () -> AdminBootstrapHelper.writeBootstrapPasswordFile(target, "Bootstrap-Secret-3"));
            try (var files = Files.walk(zip.getPath("/"))) {
                assertEquals(List.of(), files.filter(Files::isRegularFile).map(Path::toString).toList(),
                        "nothing may be left in a place others can read");
            }
        }
    }
}
