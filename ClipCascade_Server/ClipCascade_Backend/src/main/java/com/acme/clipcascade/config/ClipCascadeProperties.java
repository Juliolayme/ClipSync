package com.acme.clipcascade.config;

import java.time.DateTimeException;
import java.time.ZoneId;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;

@Configuration
public class ClipCascadeProperties {

    /*
     * Maximum transmission message size in MiB (default: 1 MiB)
     * Note: Ensure configuration is included in the activemq.xml file as well.
     */
    @Value("${CC_MAX_MESSAGE_SIZE_IN_MiB:1}")
    private int maxMessageSizeInMiB;

    /*
     * Maximum transmission message size in bytes (default: 0 bytes)
     * If set to greater than 0, overrides CC_MAX_MESSAGE_SIZE_IN_MiB
     * Note: Ensure configuration is included in the activemq.xml file as well.
     */
    @Value("${CC_MAX_MESSAGE_SIZE_IN_BYTES:0}")
    private long maxMessageSizeInBytes;

    // Allowed origins for WebSocket connections (default: all origins '*')
    @Value("${CC_ALLOWED_ORIGINS:*}")
    private String allowedOrigins;

    // Initial admin username for fresh installations (default: admin)
    @Value("${CC_ADMIN_USERNAME:admin}")
    private String adminUsername;

    // Initial admin password for fresh installations (>= 12 chars, never logged or included in toString)
    @Value("${CC_ADMIN_INITIAL_PASSWORD:}")
    private String adminInitialPassword;

    // File path for one-time generated bootstrap admin password when CC_ADMIN_INITIAL_PASSWORD is empty
    @Value("${CC_ADMIN_BOOTSTRAP_PASSWORD_FILE:database/initial_admin_password.txt}")
    private String adminBootstrapPasswordFile;

    // Flag to enable or disable signup form (default: false)
    @Value("${CC_SIGNUP_ENABLED:false}")
    private boolean signupEnabled;

    /*
     * Maximum number of repeated failed attempts for unique IP addresses allowed
     * before lockout (default: 15)
     */
    @Value("${CC_MAX_UNIQUE_IP_ATTEMPTS:15}")
    private int maxUniqueIpAttempts;

    /*
     * Maximum number of repeated failed attempts allowed per IP before lockout
     * (default: 30)
     */
    @Value("${CC_MAX_ATTEMPTS_PER_IP:30}")
    private int maxAttemptsPerIp;

    // Lock timeout duration in seconds (default: 60 seconds)
    @Value("${CC_LOCK_TIMEOUT_SECONDS:60}")
    private int lockTimeoutSeconds;

    /**
     * Lock timeout scaling factor (applied per IP address).
     *
     * This factor determines how the lockout duration increases with each repeated
     * failed attempt. The lockout time grows proportionally based on the configured
     * scaling factor and the initial lockout duration. (default: 2)
     *
     * Example Scenarios:
     * - If LOCK_TIMEOUT_SECONDS = 60 and LOCK_TIMEOUT_SCALING_FACTOR = 1:
     * Lockout times: 60, 120, 180, 240, 300, 360 seconds.
     *
     * - If LOCK_TIMEOUT_SECONDS = 60 and LOCK_TIMEOUT_SCALING_FACTOR = 2:
     * Lockout times: 120, 240, 360, 480, 600, 720 seconds.
     *
     * - If LOCK_TIMEOUT_SECONDS = 60 and LOCK_TIMEOUT_SCALING_FACTOR = 3:
     * Lockout times: 180, 360, 540, 720, 900, 1080 seconds.
     */
    @Value("${CC_LOCK_TIMEOUT_SCALING_FACTOR:2}")
    private int lockTimeoutScalingFactor;

    /*
     * Account purge timeout duration in seconds after which inactive accounts are
     * purged [default: -1, no purge]
     * 
     * Example:
     * [63115200 seconds, 2 years(session timeout + 1 year)]
     * last login time or creation time: 1736287410
     * purge time: 1736287410 + 63115200 = 1799402610
     */
    @Value("${CC_ACCOUNT_PURGE_TIMEOUT_SECONDS:-1}")
    private long accountPurgeTimeoutSeconds;

    /*
     * Maximum number of user accounts allowed (default: -1, unlimited)
     */
    @Value("${CC_MAX_USER_ACCOUNTS:-1}")
    private long maxUserAccounts;

    /*
     * Flag to enable or disable logging of brute force tracker on shutdown
     * (default: false)
     */
    @Value("${CC_LOG_BRUTE_FORCE_TRACKER_ENABLED:false}")
    private boolean logBruteForceTrackerEnabled;

    /*
     * Flag to enable or disable external STOMP broker (default: false)
     */
    @Value("${CC_EXTERNAL_BROKER_ENABLED:false}")
    private boolean externalBrokerEnabled;

    /*
     * External STOMP broker host (default: localhost)
     */
    @Value("${CC_BROKER_HOST:localhost}")
    private String brokerHost;

    /*
     * External STOMP broker port (default: 61613)
     */
    @Value("${CC_BROKER_PORT:61613}")
    private int brokerPort;

    /*
     * External STOMP broker username (default: admin)
     * Note: Ensure configuration is included in the activemq.xml file as well.
     */
    @Value("${CC_BROKER_USERNAME:admin}")
    private String brokerUsername;

    /*
     * External STOMP broker password (default: admin)
     * Note: Ensure configuration is included in the activemq.xml file as well.
     */
    @Value("${CC_BROKER_PASSWORD:admin}")
    private String brokerPassword;

    /*
     * Flag to enable or disable BFA cache (default: false)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_BFA_CACHE_ENABLED:false}")
    private boolean bfaCacheEnabled;

    /*
     * BFA Tracker Cache max jvm(RAM) entries (default: 50)
     */
    @Value("${CC_BFA_TRACKER_CACHE_MAX_JVM_ENTRIES:50}")
    private int bfaTrackerCacheMaxJvmEntries;

    /*
     * BFA Tracker Cache RAM(heap) percentage (default: 0)
     */
    @Value("${CC_BFA_TRACKER_CACHE_RAM_PERCENTAGE:0}")
    private int bfaTrackerCacheRamPercentage;

    /*
     * BFA Tracker Cache disk percentage (default: 40)
     */
    @Value("${CC_BFA_TRACKER_CACHE_DISK_PERCENTAGE:40}")
    private int bfaTrackerCacheDiskPercentage;

    /*
     * Server logging level (default: INFO)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     * 
     * Available Levels:
     * TRACE (most detailed)
     * DEBUG
     * INFO (default)
     */
    @Value("${CC_SERVER_LOGGING_LEVEL:INFO}")
    private String serverLoggingLevel;

    /*
     * Server logging history max days (default: 30 days)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_SERVER_LOG_HISTORY_MAX_DAYS:30}")
    private int serverLogHistoryMaxDays;

    /*
     * Server logging max capacity (default: 1GB)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_SERVER_LOG_MAX_CAPACITY:1GB}")
    private String serverLogMaxCapacity;

    /*
     * Server database username (default: clipcascade)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_SERVER_DB_USERNAME:clipcascade}")
    private String serverDbUsername;

    /*
     * Server database host (default: QjuGlhE3uwylBBANMkX1 o2MdEoFgbU5XkFvTftky)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     * 
     * <file password> and <user password> are for h2 file database
     */
    @Value("${CC_SERVER_DB_PASSWORD:QjuGlhE3uwylBBANMkX1 o2MdEoFgbU5XkFvTftky}")
    private String serverDbPassword;

    /*
     * Server database URL (default:
     * jdbc:h2:file:./database/clipcascade;CIPHER=AES;MODE=PostgreSQL)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_SERVER_DB_URL:jdbc:h2:file:./database/clipcascade;CIPHER=AES;MODE=PostgreSQL}")
    private String serverDbUrl;

    /*
     * Server database driver (default: org.h2.Driver)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_SERVER_DB_DRIVER:org.h2.Driver}")
    private String serverDbDriver;

    /*
     * Server database dialect (default: org.hibernate.dialect.H2Dialect)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_SERVER_DB_HIBERNATE_DIALECT:org.hibernate.dialect.H2Dialect}")
    private String serverDbHibernateDialect;

    /*
     * Server port (default: 8080)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_PORT:8080}")
    private int port;

    /*
     * Server Session timeout (default: 525960m)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_SESSION_TIMEOUT:525960m}")
    private String sessionTimeout;

    @Value("${app.session.persistence.enabled:true}")
    private boolean sessionPersistenceEnabled;

    /*
     * Server P2P enabled (default: false)
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${CC_P2P_ENABLED:false}")
    private boolean p2pEnabled;

    /*
     * Server P2P STUN URL (default: stun:stun.l.google.com:19302)
     */
    @Value("${CC_P2P_STUN_URL:stun:stun.l.google.com:19302}")
    private String p2pStunUrl;

    /*
     * Maximum number of global WebSocket connections allowed (default: -1 for
     * unlimited).
     * Applies to clipboard connections in P2P mode and, counted separately, to
     * file sharing connections in both modes.
     * Note: This value represents the total maximum connections across all users.
     */
    @Value("${CC_MAX_WS_GLOBAL_CONNECTIONS:-1}")
    private long maxWsGlobalConnections;

    /*
     * Maximum number of WebSocket connections allowed per user (default: -1 for
     * unlimited).
     * Applies to clipboard connections in P2P mode and, counted separately, to
     * file sharing connections in both modes.
     * Note: This value represents the maximum connections allowed per individual
     * user.
     */
    @Value("${CC_MAX_WS_CONNECTIONS_PER_USER:-1}")
    private long maxWsConnectionsPerUser;

    /*
     * Whether this server asks its project's page once a day if a newer version is
     * out, for the administrator to see (default: true). See UpdateCheckService.
     */
    @Value("${CC_UPDATE_CHECK_ENABLED:true}")
    private boolean updateCheckEnabled;

    /*
     * Whether apps in the same home network can find this server by themselves
     * (default: false). Leave it off on a server that is open to the Internet.
     * See DiscoveryService and docs/v1/GROUP3.md.
     */
    @Value("${CC_DISCOVERY_ENABLED:false}")
    private boolean discoveryEnabled;

    // The UDP port on which it hears them (default: 8765). The apps ask only there.
    @Value("${CC_DISCOVERY_PORT:8765}")
    private int discoveryPort;

    // The key by which the apps know this server again. Made once, kept with the database.
    @Value("${CC_SERVER_KEY_FILE:database/server_key.pem}")
    private String serverKeyFile;

    /*
     * Donations enabled (default: false)
     */
    @Value("${CC_DONATIONS_ENABLED:false}")
    private boolean donationsEnabled;

    /*
     * Maximum number of P2P signaling messages a single WebSocket session can
     * send per second. Values <= 0 disable the limiter (default: -1, disabled
     * to preserve existing behavior).
     * Supported only in P2P mode.
     */
    @Value("${CC_P2P_SIGNALING_RATE_LIMIT_PER_SEC:-1}")
    private int p2pSignalingRateLimitPerSec;

    /*
     * How much of one file transfer the server passes on when two devices cannot
     * reach each other, in MiB (default: 100). 0 turns this off, -1 removes the
     * limit.
     * note: Ensure configuration is included in the application.properties file as
     * well.
     */
    @Value("${app.files.relay-limit-mib:100}")
    private long fileRelayLimitInMiB;

    /*
     * Share page (/share), where two devices pair with a code and send each other
     * files and text without an account (default: false). It needs HTTPS.
     */
    @Value("${CC_SHARE_ENABLED:false}")
    private boolean shareEnabled;

    /*
     * How much the server passes on for two people on the Share page who both have
     * no account, in MiB, when they cannot reach each other directly (default: 0,
     * nothing). -1 removes the limit. When one of them is signed in,
     * CC_FILE_RELAY_LIMIT_MiB counts instead, if it is larger.
     */
    @Value("${CC_SHARE_GUEST_RELAY_MiB:0}")
    private long shareGuestRelayLimitInMiB;

    /*
     * How much the server passes on for one account in a day, in MiB, for sending files
     * and the Share page together (default: 2048). What goes through counts twice, as
     * received and as sent. 0 turns this off, -1 removes the limit.
     */
    @Value("${CC_FILE_RELAY_DAILY_MiB:2048}")
    private long fileRelayDailyLimitInMiB;

    /*
     * The same for everybody together in a calendar month, in GiB (default: 0, no
     * limit). For servers whose provider counts the traffic. When it is used up, files
     * only go directly until the month is over.
     */
    @Value("${CC_RELAY_MONTHLY_GiB:0}")
    private long relayMonthlyLimitInGiB;

    /*
     * Where a day and a month begin for these limits, for example Asia/Ho_Chi_Minh
     * (default: empty, the time zone of the server).
     */
    @Value("${CC_TIME_ZONE:}")
    private String timeZone;

    /*
     * How much the server keeps for one account, in MiB, of files for devices that are
     * switched off (default: 2048). They lie there sealed, for 24 hours at most. 0 turns
     * this off. See HeldFiles and docs/v1/HELD.md.
     */
    @Value("${CC_HELD_FILES_ACCOUNT_MiB:2048}")
    private long heldFilesAccountInMiB;

    // The same for everybody together, in GiB (default: 20).
    @Value("${CC_HELD_FILES_TOTAL_GiB:20}")
    private long heldFilesTotalInGiB;

    // The folder for them, which is theirs alone. They do not belong in a backup.
    @Value("${CC_HELD_FILES_DIR:./held-files}")
    private String heldFilesFolder;

    /*
     * Links with which people without an account can download files that the server keeps, or send some
     * (default: false, because everybody who can reach the server can open them). See HeldLinks.
     */
    @Value("${CC_LINKS_ENABLED:false}")
    private boolean linksEnabled;

    // CAPTCHA difficulty: 0 (easiest) to 100 (hardest). Default: 100.
    @Value("${CC_CAPTCHA_DIFFICULTY_PERCENT:100}")
    private int captchaDifficultyPercent;

    private long getMessageSizeInBytes() {
        /*
         * Note: Ensure that the same logic is applied in the activemq.xml file as well.
         */
        return maxMessageSizeInBytes > 0
                ? maxMessageSizeInBytes
                : (maxMessageSizeInMiB > 0 ? maxMessageSizeInMiB : 1) << 20;
    }

    public double getMaxMessageSizeInMiB() {
        double sizeInMiB = getMessageSizeInBytes() / (double) (1 << 20);
        return Math.floor(sizeInMiB * 100) / 100; // round to 2 decimal places
    }

    public long getMaxMessageSizeInBytes() {
        return getMessageSizeInBytes();
    }

    public long getOverheadMaxMessageSizeInBytes() {
        /*
         * Double the size to account for base64 overhead (for data and encryption
         * encoding)
         */
        return (getMessageSizeInBytes() * 2);
    }

    public String getAllowedOrigins() {
        return allowedOrigins;
    }

    public boolean isSignupEnabled() {
        return signupEnabled;
    }

    public boolean getSignupEnabled() {
        return signupEnabled;
    }

    public int getMaxUniqueIpAttempts() {
        return maxUniqueIpAttempts;
    }

    public int getMaxAttemptsPerIp() {
        return maxAttemptsPerIp;
    }

    public int getLockTimeoutSeconds() {
        return lockTimeoutSeconds;
    }

    public int getLockTimeoutScalingFactor() {
        return lockTimeoutScalingFactor;
    }

    public long getAccountPurgeTimeoutSeconds() {
        return accountPurgeTimeoutSeconds;
    }

    public long getMaxUserAccounts() {
        return maxUserAccounts;
    }

    public boolean isLogBruteForceTrackerEnabled() {
        return logBruteForceTrackerEnabled;
    }

    public boolean getLogBruteForceTrackerEnabled() {
        return logBruteForceTrackerEnabled;
    }

    public boolean isExternalBrokerEnabled() {
        return externalBrokerEnabled;
    }

    public boolean getExternalBrokerEnabled() {
        return externalBrokerEnabled;
    }

    public String getBrokerHost() {
        return brokerHost;
    }

    public int getBrokerPort() {
        return brokerPort;
    }

    public String getBrokerUsername() {
        return brokerUsername;
    }

    public String getBrokerPassword() {
        return brokerPassword;
    }

    public boolean isBfaCacheEnabled() {
        return bfaCacheEnabled;
    }

    public boolean getBfaCacheEnabled() {
        return bfaCacheEnabled;
    }

    public int getBfaTrackerCacheMaxJvmEntries() {
        return bfaTrackerCacheMaxJvmEntries;
    }

    public int getBfaTrackerCacheRamPercentage() {
        return bfaTrackerCacheRamPercentage;
    }

    public int getBfaTrackerCacheDiskPercentage() {
        return bfaTrackerCacheDiskPercentage;
    }

    public String getServerLoggingLevel() {
        return serverLoggingLevel;
    }

    public int getServerLogHistoryMaxDays() {
        return serverLogHistoryMaxDays;
    }

    public String getServerLogMaxCapacity() {
        return serverLogMaxCapacity;
    }

    public String getServerDbUsername() {
        return serverDbUsername;
    }

    public String getServerDbPassword() {
        return serverDbPassword;
    }

    public String getServerDbUrl() {
        return serverDbUrl;
    }

    public String getServerDbDriver() {
        return serverDbDriver;
    }

    public String getServerDbHibernateDialect() {
        return serverDbHibernateDialect;
    }

    public int getPort() {
        return port;
    }

    public String getSessionTimeout() {
        return sessionTimeout;
    }

    public boolean isSessionPersistenceEnabled() {
        return sessionPersistenceEnabled;
    }

    public boolean isP2pEnabled() {
        return p2pEnabled;
    }

    public boolean getP2pEnabled() {
        return p2pEnabled;
    }

    public String getP2pStunUrl() {
        return p2pStunUrl;
    }

    public long getMaxWsGlobalConnections() {
        return maxWsGlobalConnections;
    }

    public long getMaxWsConnectionsPerUser() {
        return maxWsConnectionsPerUser;
    }

    public boolean isUpdateCheckEnabled() {
        return updateCheckEnabled;
    }

    public boolean isDonationsEnabled() {
        return donationsEnabled;
    }

    public boolean getDonationsEnabled() {
        return donationsEnabled;
    }

    public int getP2pSignalingRateLimitPerSec() {
        return p2pSignalingRateLimitPerSec;
    }

    /** Nothing as well when an account gets nothing for the day, because waiting for tomorrow would not help. */
    public long getFileRelayLimitInBytes() {
        return fileRelayDailyLimitInMiB == 0 ? 0 : fileRelayLimitInMiB < 0 ? -1 : fileRelayLimitInMiB << 20;
    }

    public boolean isDiscoveryEnabled() {
        return discoveryEnabled;
    }

    public int getDiscoveryPort() {
        return discoveryPort;
    }

    public String getServerKeyFile() {
        return serverKeyFile;
    }

    public boolean isShareEnabled() {
        return shareEnabled;
    }

    public long getShareGuestRelayLimitInBytes() {
        return fileRelayDailyLimitInMiB == 0 ? 0 : shareGuestRelayLimitInMiB < 0 ? -1 : shareGuestRelayLimitInMiB << 20;
    }

    public long getFileRelayDailyLimitInBytes() {
        return fileRelayDailyLimitInMiB < 0 ? -1 : fileRelayDailyLimitInMiB << 20;
    }

    public ZoneId getTimeZone() {
        try {
            return timeZone.isBlank() ? ZoneId.systemDefault() : ZoneId.of(timeZone.strip());
        } catch (DateTimeException e) {
            throw new IllegalArgumentException("CC_TIME_ZONE: \"" + timeZone + "\" is not a time zone. Use a name like "
                    + "Asia/Ho_Chi_Minh or Europe/Berlin, or leave it empty for the one of the server.");
        }
    }

    /** 0 for no limit. */
    public long getRelayMonthlyLimitInBytes() {
        return relayMonthlyLimitInGiB <= 0 ? 0 : relayMonthlyLimitInGiB << 30;
    }

    /** Nobody can bring more than the server keeps, or than may come in on a day. */
    public long getHeldFilesAccountLimitInBytes() {
        long most = Math.min(heldFilesAccountInMiB << 20, getHeldFilesTotalLimitInBytes());
        long day = getFileRelayDailyLimitInBytes();
        return Math.max(0, day < 0 ? most : Math.min(most, day));
    }

    public long getHeldFilesTotalLimitInBytes() {
        return heldFilesTotalInGiB << 30;
    }

    public String getHeldFilesFolder() {
        return heldFilesFolder;
    }

    public boolean isLinksEnabled() {
        return linksEnabled;
    }

    public String getAdminUsername() {
        return adminUsername;
    }

    public String getAdminInitialPassword() {
        return adminInitialPassword;
    }

    public String getAdminBootstrapPasswordFile() {
        return adminBootstrapPasswordFile;
    }

    public int getCaptchaDifficultyPercent() {
        // Clamp to 0..100 so out-of-range env values stay safe.
        if (captchaDifficultyPercent < 0) {
            return 0;
        }
        if (captchaDifficultyPercent > 100) {
            return 100;
        }
        return captchaDifficultyPercent;
    }

    @Override
    public String toString() {
        return "{\n" +
                " maxMessageSizeInMiB='" + getMaxMessageSizeInMiB() + "'" +
                ",\n maxMessageSizeInBytes='" + getMaxMessageSizeInBytes() + "'" +
                ",\n allowedOrigins='" + getAllowedOrigins() + "'" +
                ",\n signupEnabled='" + isSignupEnabled() + "'" +
                ",\n maxUniqueIpAttempts='" + getMaxUniqueIpAttempts() + "'" +
                ",\n maxAttemptsPerIp='" + getMaxAttemptsPerIp() + "'" +
                ",\n lockTimeoutSeconds='" + getLockTimeoutSeconds() + "'" +
                ",\n lockTimeoutScalingFactor='" + getLockTimeoutScalingFactor() + "'" +
                ",\n accountPurgeTimeoutSeconds='" + getAccountPurgeTimeoutSeconds() + "'" +
                ",\n maxUserAccounts='" + getMaxUserAccounts() + "'" +
                ",\n logBruteForceTrackerEnabled='" + isLogBruteForceTrackerEnabled() + "'" +
                ",\n externalBrokerEnabled='" + isExternalBrokerEnabled() + "'" +
                ",\n brokerHost='" + getBrokerHost() + "'" +
                ",\n brokerPort='" + getBrokerPort() + "'" +
                ",\n bfaCacheEnabled='" + isBfaCacheEnabled() + "'" +
                ",\n bfaTrackerCacheMaxJvmEntries='" + getBfaTrackerCacheMaxJvmEntries() + "'" +
                ",\n bfaTrackerCacheRamPercentage='" + getBfaTrackerCacheRamPercentage() + "'" +
                ",\n bfaTrackerCacheDiskPercentage='" + getBfaTrackerCacheDiskPercentage() + "'" +
                ",\n serverLoggingLevel='" + getServerLoggingLevel() + "'" +
                ",\n serverLogHistoryMaxDays='" + getServerLogHistoryMaxDays() + "'" +
                ",\n serverLogMaxCapacity='" + getServerLogMaxCapacity() + "'" +
                ",\n serverDbUrl='" + getServerDbUrl() + "'" +
                ",\n serverDbDriver='" + getServerDbDriver() + "'" +
                ",\n serverDbHibernateDialect='" + getServerDbHibernateDialect() + "'" +
                ",\n port='" + getPort() + "'" +
                ",\n sessionTimeout='" + getSessionTimeout() + "'" +
                ",\n sessionPersistenceEnabled=" + isSessionPersistenceEnabled() +
                ",\n p2pEnabled='" + isP2pEnabled() + "'" +
                ",\n p2pStunUrl='" + getP2pStunUrl() + "'" +
                ",\n maxWsGlobalConnections='" + getMaxWsGlobalConnections() + "'" +
                ",\n maxWsConnectionsPerUser='" + getMaxWsConnectionsPerUser() + "'" +
                ",\n p2pSignalingRateLimitPerSec='" + getP2pSignalingRateLimitPerSec() + "'" +
                ",\n fileRelayLimitInBytes='" + getFileRelayLimitInBytes() + "'" +
                ",\n updateCheckEnabled='" + isUpdateCheckEnabled() + "'" +
                ",\n shareEnabled='" + isShareEnabled() + "'" +
                ",\n shareGuestRelayLimitInBytes='" + getShareGuestRelayLimitInBytes() + "'" +
                ",\n fileRelayDailyLimitInBytes='" + getFileRelayDailyLimitInBytes() + "'" +
                ",\n relayMonthlyLimitInBytes='" + getRelayMonthlyLimitInBytes() + "'" +
                ",\n heldFilesAccountLimitInBytes='" + getHeldFilesAccountLimitInBytes() + "'" +
                ",\n heldFilesTotalLimitInBytes='" + getHeldFilesTotalLimitInBytes() + "'" +
                ",\n heldFilesFolder='" + getHeldFilesFolder() + "'" +
                ",\n linksEnabled='" + isLinksEnabled() + "'" +
                ",\n captchaDifficultyPercent='" + getCaptchaDifficultyPercent() + "'" +
                "\n}";
    }

}
