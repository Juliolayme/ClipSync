package com.acme.clipcascade;

import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.NoSuchAlgorithmException;
import java.sql.Connection;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.stream.Stream;

import org.springframework.boot.Banner;
import org.springframework.boot.WebApplicationType;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.core.env.Environment;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.SingleConnectionDataSource;
import org.springframework.transaction.support.TransactionTemplate;

import com.acme.clipcascade.config.HashConfig;
import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.utils.AdminBootstrapHelper;
import com.acme.clipcascade.utils.HashingUtility;
import com.acme.clipcascade.utils.KeyForms;

/**
 * What only somebody at the server's own machine can do, while the server is stopped:
 *
 * <pre>
 * java -jar ClipCascade-Server-JRE_21.jar reset-admin-password   a new password for the administrator, shown once
 * java -jar ClipCascade-Server-JRE_21.jar end-all-logins         every device signs in again
 * </pre>
 *
 * It works on the database with the server's own settings, opens no port and answers nobody over the network. Whoever
 * can start it can read and change the database file anyway. See docs/v1/KEYS.md, section 4.
 */
final class RescueCommand {

    static final String RESET = "reset-admin-password";
    static final String END_LOGINS = "end-all-logins";

    // What H2 says, see org.h2.api.ErrorCode. Its library is not there when this is compiled.
    private static final List<Integer> IN_USE = List.of(90020);
    private static final List<Integer> NOT_FOUND = List.of(90146, 90013);

    /** Has nothing in it. Spring only reads the settings. */
    static class Settings {
    }

    /** Said to the person as it is. */
    private static final class Stop extends RuntimeException {
        private Stop(String vietnamese, String english) {
            super(vietnamese + "\n" + english);
        }
    }

    private RescueCommand() {
    }

    /** Everything that is not an option. So a command with a typing error does not start the server. */
    static boolean isCommand(String[] args) {
        return args.length > 0 && !args[0].startsWith("-");
    }

    /** The windows that show it are set to UTF-8 by the kits. */
    static PrintStream console() {
        return new PrintStream(new FileOutputStream(FileDescriptor.out), true, StandardCharsets.UTF_8);
    }

    /** Answers with the exit code. Options after the command are settings, as for the server itself. */
    static int run(String[] args, PrintStream out) {
        String command = args[0];
        if (!List.of(RESET, END_LOGINS).contains(command)) {
            out.println("Không có lệnh \"" + command + "\". Các lệnh: " + RESET + ", " + END_LOGINS + ".");
            out.println("There is no command \"" + command + "\". The commands are " + RESET + " and " + END_LOGINS + ".");
            return 2;
        }
        // Nothing goes to the log file, which others may read.
        try (ConfigurableApplicationContext settings = new SpringApplicationBuilder(Settings.class)
                .web(WebApplicationType.NONE).bannerMode(Banner.Mode.OFF).logStartupInfo(false)
                .run(Stream.concat(Stream.of("--logging.file.name=", "--logging.level.root=OFF", "--logging.level.org.springframework=OFF"),
                        Arrays.stream(args).skip(1).filter(option -> !option.startsWith("--logging."))).toArray(String[]::new))) {
            return run(command, settings.getEnvironment(), out);
        }
    }

    static int run(String command, Environment settings, PrintStream out) {
        SingleConnectionDataSource database = null;
        try {
            database = open(settings);
            JdbcTemplate jdbc = new JdbcTemplate(database);
            TransactionTemplate together = new TransactionTemplate(new DataSourceTransactionManager(database));
            if (RESET.equals(command)) {
                String password = KeyForms.generatePassword();
                String name = together.execute(transaction -> reset(jdbc, password));
                AdminBootstrapHelper.deleteBootstrapPasswordFileQuietly(Path.of(settings.getProperty(
                        "CC_ADMIN_BOOTSTRAP_PASSWORD_FILE", "database/initial_admin_password.txt")));
                sayPassword(out, name, password);
            } else {
                together.executeWithoutResult(transaction -> endLogins(jdbc));
                out.println("Mọi thiết bị đã bị đăng xuất. / Every device is signed out.");
            }
            return 0;
        } catch (Stop stop) {
            out.println(stop.getMessage());
            return 1;
        } catch (Exception e) {
            out.println(explain(e));
            return 1;
        } finally {
            if (database != null) {
                database.destroy(); // H2 writes its file when the last connection closes.
            }
        }
    }

    private static SingleConnectionDataSource open(Environment settings) throws ClassNotFoundException {
        String url = settings.getRequiredProperty("spring.datasource.url");
        if (url.startsWith("jdbc:h2:file:") && !url.toUpperCase(Locale.ROOT).contains("IFEXISTS=")) {
            url += ";IFEXISTS=TRUE"; // Or H2 makes a new, empty one in a wrong folder.
        }
        SingleConnectionDataSource database = new SingleConnectionDataSource(url,
                settings.getProperty("spring.datasource.username", ""),
                settings.getProperty("spring.datasource.password", ""), true);
        database.setDriverClassName(settings.getRequiredProperty("spring.datasource.driverClassName"));
        return database;
    }

    private static String reset(JdbcTemplate jdbc, String password) {
        if (!exists(jdbc, "users")) {
            throw new Stop("Cơ sở dữ liệu này không có tài khoản nào. Hãy chạy lệnh trong đúng thư mục của máy chủ.",
                    "This database has no accounts. Run the command in the folder of the server.");
        }
        List<Map<String, Object>> found = jdbc.queryForList("SELECT username FROM users WHERE role = ?", RoleConstants.ADMIN);
        if (found.size() != 1) {
            throw new Stop("Không tìm thấy đúng một quản trị viên, nên chưa đổi gì.",
                    "There is not exactly one administrator, so nothing was changed.");
        }
        String name = (String) found.getFirst().values().iterator().next();
        HashConfig forms = new HashConfig();
        try {
            jdbc.update("UPDATE users SET password = ? WHERE username = ?",
                    HashingUtility.doubleHash(password, forms.shaPasswordEncoder(), forms.passwordEncoder()), name);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
        if (exists(jdbc, "account_protection")) {
            jdbc.update("DELETE FROM account_protection WHERE username = ?", name);
        }
        if (exists(jdbc, "user_info")) {
            jdbc.update("UPDATE user_info SET password_changed_at = ? WHERE username = ?",
                    System.currentTimeMillis() / 1000, name);
        }
        endLogins(jdbc);
        return name;
    }

    private static void endLogins(JdbcTemplate jdbc) {
        if (exists(jdbc, "SPRING_SESSION")) {
            jdbc.update("DELETE FROM SPRING_SESSION"); // What belongs to them goes with them.
        }
    }

    /** An older database may not have every table. */
    private static boolean exists(JdbcTemplate jdbc, String table) {
        return Boolean.TRUE.equals(jdbc.execute((Connection connection) -> {
            try (ResultSet tables = connection.getMetaData().getTables(
                    connection.getCatalog(), connection.getSchema(), null, new String[] { "TABLE", "BASE TABLE" })) {
                while (tables.next()) {
                    if (table.equalsIgnoreCase(tables.getString("TABLE_NAME"))) {
                        return true;
                    }
                }
                return false;
            }
        }));
    }

    private static void sayPassword(PrintStream out, String name, String password) {
        out.println("""

                Đã đặt lại mật khẩu của người quản trị.

                  Tên đăng nhập:  %1$s
                  Mật khẩu mới:   %2$s

                Hãy ghi lại ngay, vì mật khẩu chỉ hiện một lần. Sau đó bật máy chủ và đăng nhập.
                Mọi thiết bị của mọi người đã bị đăng xuất và cần đăng nhập lại.
                Nếu app hỏi vì tài khoản dùng cách cũ, hãy chọn "Vẫn đăng nhập".

                The administrator's password was reset. Username and new password are above. Write the password
                down now, it is shown only once. Then start the server and sign in. Everybody's devices are signed
                out. If an app asks because the account uses the old way, choose "Sign in anyway".
                """.formatted(name, password));
    }

    private static String explain(Exception error) {
        for (Throwable cause = error; cause != null; cause = cause.getCause()) {
            if (cause instanceof SQLException sql) {
                if (IN_USE.contains(sql.getErrorCode())) {
                    return "Máy chủ đang chạy. Hãy dừng máy chủ rồi chạy lại lệnh này. Chưa có gì thay đổi.\n"
                            + "The server is running. Stop it, then run this command again. Nothing was changed.";
                }
                if (NOT_FOUND.contains(sql.getErrorCode())) {
                    return "Không thấy cơ sở dữ liệu. Hãy chạy lệnh trong đúng thư mục của máy chủ. Chưa có gì thay đổi.\n"
                            + "There is no database here. Run the command in the folder of the server. Nothing was changed.";
                }
            }
        }
        // The text of the error could hold the address and the password of the database.
        return "Không làm được (" + error.getClass().getSimpleName() + "). Chưa có gì thay đổi.\n"
                + "That did not work. Nothing was changed.";
    }
}
