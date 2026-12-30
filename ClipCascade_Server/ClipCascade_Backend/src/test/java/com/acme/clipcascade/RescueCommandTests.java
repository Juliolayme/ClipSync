package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.io.ByteArrayOutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mock.env.MockEnvironment;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.AccountKeys;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.UserService;
import com.acme.clipcascade.utils.HashingUtility;
import com.acme.clipcascade.utils.KeyForms;
import com.acme.clipcascade.utils.KeyForms.Settings;

/** reset-admin-password and end-all-logins on a stopped server's database. The kits try them on a real one. */
class RescueCommandTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final Settings SETTINGS = new Settings("AAECAwQFBgcICQoLDA0ODw", KeyForms.ROUNDS);
    private static final String PROOF = "v2." + "A".repeat(43);

    @TempDir
    Path folder;

    private String url() {
        return "jdbc:h2:file:" + folder.resolve("server").toAbsolutePath() + ";CIPHER=AES;MODE=PostgreSQL";
    }

    private ConfigurableApplicationContext start() {
        return new SpringApplication(ClipCascadeApplication.class).run("--server.port=0", "--CC_ADMIN_USERNAME=quan.tri",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD, "--CC_SERVER_DB_URL=" + url());
    }

    private static String fast(ConfigurableApplicationContext server, String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    private static boolean move(ConfigurableApplicationContext server, String username) {
        AccountKeys keys = server.getBean(AccountKeys.class);
        return keys.move(keys.find(username), SETTINGS, PROOF, "Nwix7FSfz74", "A".repeat(80));
    }

    private static void leaveALogin(ConfigurableApplicationContext server) {
        server.getBean(JdbcTemplate.class).update("INSERT INTO SPRING_SESSION (PRIMARY_ID, SESSION_ID, CREATION_TIME, LAST_ACCESS_TIME, "
                + "MAX_INACTIVE_INTERVAL, EXPIRY_TIME, PRINCIPAL_NAME) VALUES ('a', 'a', 1, 1, 1, 9000000000000, 'lan')");
    }

    /** The exit code and what the person sees. */
    private String run(String command, String url) {
        MockEnvironment settings = new MockEnvironment()
                .withProperty("spring.datasource.url", url)
                .withProperty("spring.datasource.driverClassName", "org.h2.Driver")
                .withProperty("spring.datasource.username", "clipcascade")
                .withProperty("spring.datasource.password", "QjuGlhE3uwylBBANMkX1 o2MdEoFgbU5XkFvTftky")
                .withProperty("CC_ADMIN_BOOTSTRAP_PASSWORD_FILE", folder.resolve("first.txt").toString());
        ByteArrayOutputStream shown = new ByteArrayOutputStream();
        int code = RescueCommand.run(command, settings, new PrintStream(shown, true, StandardCharsets.UTF_8));
        return code + " " + shown.toString(StandardCharsets.UTF_8);
    }

    @Test
    void theAdministratorGetsANewPasswordAndEverybodySignsInAgain() throws Exception {
        try (ConfigurableApplicationContext server = start()) {
            server.getBean(FacadeUserService.class).registerUser(new Users("lan", fast(server, PASSWORD), RoleConstants.USER));
            assertTrue(move(server, "quan.tri") && move(server, "lan"));
            leaveALogin(server);
        }
        Files.writeString(folder.resolve("first.txt"), "old");
        String shown = run(RescueCommand.RESET, url());
        assertTrue(shown.startsWith("0 "), shown);
        assertTrue(shown.contains("quan.tri"));
        Matcher password = Pattern.compile("Mật khẩu mới: +([a-z2-9]{16})\\R").matcher(shown);
        assertTrue(password.find(), shown);
        assertFalse(Files.exists(folder.resolve("first.txt")), "a file with the first password would be wrong now");

        try (ConfigurableApplicationContext server = start()) {
            UserService users = server.getBean(UserService.class);
            assertTrue(users.verifyPassword("quan.tri", fast(server, password.group(1))));
            assertFalse(server.getBean(AccountKeys.class).isMoved("quan.tri"));
            assertTrue(server.getBean(AccountKeys.class).isMoved("lan"), "other people keep their password and their key");
            assertTrue(users.verifyPassword("lan", PROOF));
            assertEquals(0, server.getBean(JdbcTemplate.class).queryForObject("SELECT COUNT(*) FROM SPRING_SESSION", Integer.class));
        }
    }

    @Test
    void endingAllLoginsChangesNothingElse() {
        try (ConfigurableApplicationContext server = start()) {
            leaveALogin(server);
        }
        assertTrue(run(RescueCommand.END_LOGINS, url()).startsWith("0 "));
        try (ConfigurableApplicationContext server = start()) {
            assertTrue(server.getBean(UserService.class).verifyPassword("quan.tri", fast(server, PASSWORD)));
            assertEquals(0, server.getBean(JdbcTemplate.class).queryForObject("SELECT COUNT(*) FROM SPRING_SESSION", Integer.class));
        }
    }

    @Test
    void optionsAfterTheCommandAreSettingsAsForTheServer() {
        try (ConfigurableApplicationContext server = start()) {
            leaveALogin(server);
        }
        ByteArrayOutputStream shown = new ByteArrayOutputStream();
        assertEquals(0, RescueCommand.run(new String[] { RescueCommand.END_LOGINS, "--CC_SERVER_DB_URL=" + url() },
                new PrintStream(shown)), shown.toString());
        try (ConfigurableApplicationContext server = start()) {
            assertEquals(0, server.getBean(JdbcTemplate.class).queryForObject("SELECT COUNT(*) FROM SPRING_SESSION", Integer.class));
        }
    }

    @Test
    void aWrongFolderOrPasswordIsExplainedAndNothingIsMade() {
        String elsewhere = run(RescueCommand.RESET, "jdbc:h2:file:" + folder.resolve("nowhere") + ";CIPHER=AES;MODE=PostgreSQL");
        assertTrue(elsewhere.startsWith("1 Không thấy cơ sở dữ liệu"), elsewhere);
        assertFalse(Files.exists(folder.resolve("nowhere.mv.db")));
        String empty = run(RescueCommand.RESET, "jdbc:h2:mem:empty;MODE=PostgreSQL");
        assertTrue(empty.startsWith("1 Cơ sở dữ liệu này không có tài khoản nào"), empty);
    }

    @Test
    void onlyAWordThatIsNoOptionIsACommand() {
        assertFalse(RescueCommand.isCommand(new String[] {}));
        assertFalse(RescueCommand.isCommand(new String[] { "--server.port=1" }));
        assertTrue(RescueCommand.isCommand(new String[] { RescueCommand.RESET }));
        ByteArrayOutputStream shown = new ByteArrayOutputStream();
        assertEquals(2, RescueCommand.run(new String[] { "reset-admin-pasword" }, new PrintStream(shown)));
        assertTrue(shown.toString().contains(RescueCommand.RESET));
    }
}
