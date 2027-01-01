package com.acme.clipcascade.service;

import java.io.IOException;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Predicate;
import java.util.stream.Collectors;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.IpAttemptDetails;
import com.acme.clipcascade.model.PageResponse;
import com.acme.clipcascade.model.UserDetailsView;
import com.acme.clipcascade.model.UserInfo;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.utils.AdminBootstrapHelper;
import com.acme.clipcascade.utils.IpAddressResolver;
import com.acme.clipcascade.utils.KeyForms.Settings;
import com.acme.clipcascade.utils.PagingUtility;
import com.acme.clipcascade.utils.TimeUtility;
import com.acme.clipcascade.utils.UserValidator;

import jakarta.transaction.Transactional;

@Service
public class FacadeUserService {

    private static final Logger log = LoggerFactory.getLogger(FacadeUserService.class);

    private final UserService userService;
    private final UserInfoService userInfoService;
    private final ClipCascadeProperties clipCascadeProperties;
    private final IpAddressResolver ipAddressResolver;

    public FacadeUserService(
            UserService userService,
            UserInfoService userInfoService,
            ClipCascadeProperties clipCascadeProperties,
            IpAddressResolver ipAddressResolver) {

        this.userService = userService;
        this.userInfoService = userInfoService;
        this.clipCascadeProperties = clipCascadeProperties;
        this.ipAddressResolver = ipAddressResolver;
    }

    public void insertDefaultAdminUserIfEmpty() {
        if (!userService.isTableEmpty()) {
            return;
        }

        String adminUsername = clipCascadeProperties.getAdminUsername();
        if (!UserValidator.isValidUsername(adminUsername)) {
            throw new IllegalStateException("CC_ADMIN_USERNAME is invalid.");
        }

        String configuredPassword = clipCascadeProperties.getAdminInitialPassword();
        if (configuredPassword != null && !configuredPassword.isEmpty()) {
            AdminBootstrapHelper.validateInitialPassword(configuredPassword);
            userService.doubleHashAndCreateUser(
                    adminUsername,
                    configuredPassword,
                    RoleConstants.ADMIN,
                    true);
            userInfoService.registerNewUser(adminUsername);
            log.info("Created initial admin account '{}' from CC_ADMIN_INITIAL_PASSWORD.", adminUsername);
            return;
        }

        String bootstrapPassword = AdminBootstrapHelper.generateSecurePassword();
        Path bootstrapFile = Path.of(clipCascadeProperties.getAdminBootstrapPasswordFile());
        try {
            // Write bootstrap file BEFORE creating the admin user so startup fails cleanly
            // without leaving an inaccessible user if the file cannot be persisted.
            AdminBootstrapHelper.writeBootstrapPasswordFile(bootstrapFile, bootstrapPassword);
        } catch (IOException e) {
            throw new IllegalStateException(
                    "Unable to write initial admin bootstrap password file at "
                            + bootstrapFile.toAbsolutePath().normalize()
                            + ". Aborting startup without creating admin user. " + e.getMessage(),
                    e);
        }

        userService.doubleHashAndCreateUser(
                adminUsername,
                bootstrapPassword,
                RoleConstants.ADMIN,
                true);
        userInfoService.registerNewUser(adminUsername);
        log.warn("Created initial admin account '{}' with a one-time bootstrap password written to: {}. "
                + "Log in and change this password immediately.",
                adminUsername,
                bootstrapFile.toAbsolutePath().normalize());
    }

    public Users registerUser(Users user) {
        return registerUser(user, null);
    }

    /** settings: those of the password when the account starts with a key of its own, else null. */
    public Users registerUser(Users user, Settings settings) {
        if (!UserValidator.isValid(user)
                || userService.userExists(user.getUsername())
                || userInfoService.userExists(user.getUsername())) {

            return null;
        }

        long maxUserAccounts = clipCascadeProperties.getMaxUserAccounts();
        if (maxUserAccounts != -1
                && userService.countUsers() >= maxUserAccounts) {
            return null;
        }

        userInfoService.registerNewUser(user.getUsername());

        return settings == null ? userService.registerUser(user) : userService.registerUser(user, settings);
    }

    public Users updateUsername(
            String oldUsername,
            String newUsername,
            String principalUsername,
            SessionService sessionService) {

        if (!UserValidator.isValidUsername(oldUsername)
                || !UserValidator.isValidUsername(newUsername)
                || userService.userExists(newUsername)
                || userInfoService.userExists(newUsername)) {

            return null;
        }

        sessionService.logoutAllSessions(oldUsername);

        UserInfo userInfo = userInfoService.markUserForDeletion(oldUsername);
        if (userInfo == null) {
            userInfoService.registerNewUser(newUsername);
        } else {
            userInfo.setUsername(newUsername);
            userInfoService.registerNewUser(userInfo);
        }

        Users renamed = userService.updateUsername(oldUsername, newUsername);
        sessionService.renameLinks(oldUsername, newUsername);
        return renamed;
    }

    public boolean deleteUser(String username, SessionService sessionService) {
        if (!UserValidator.isValidUsername(username)
                || !userService.userExists(username)) {

            return false;
        }

        sessionService.logoutAllSessions(username);

        userInfoService.markUserForDeletion(username);

        return userService.deleteUser(username);
    }

    /** What is noted beside every new password of an account that has its own key. */
    @Transactional
    public void passwordWasChanged(String username, String role) {
        userInfoService.setPasswordChangeTime(username, TimeUtility.getCurrentTimeInSeconds());
        forgetFirstPassword(role);
    }

    private void forgetFirstPassword(String role) {
        if (RoleConstants.ADMIN.equals(role)) {
            AdminBootstrapHelper.deleteBootstrapPasswordFileQuietly(
                    Path.of(clipCascadeProperties.getAdminBootstrapPasswordFile()));
        }
    }

    /** Not in one transaction: a login with the old password must not be made between the end of the logins and the change. */
    public Users updatePassword(String username, String newPassword, SessionService sessionService) {
        if (!UserValidator.isValidUsername(username)
                || !UserValidator.isValidPassword(newPassword)) {

            return null;
        }

        Users updated = userService.updatePassword(username, newPassword);
        if (updated != null) {
            sessionService.logoutAllSessions(username);
            userInfoService.setPasswordChangeTime(username, TimeUtility.getCurrentTimeInSeconds());
            forgetFirstPassword(updated.getRole());
        }
        return updated;
    }

    public Users updateUserStatus(
            String username,
            boolean enable,
            SessionService sessionService) {

        if (!UserValidator.isValidUsername(username)
                || !userService.userExists(username)) {

            return null;
        }

        sessionService.logoutAllSessions(username);

        return userService.updateUserStatus(username, enable);
    }

    public UserInfo setLoginDetails(String username, IpAttemptDetails ipDetails) {
        // ipDetails can be null when this IP has no prior failed attempts on
        // record (e.g. first login from a fresh IP, or after the tracker was
        // pruned). Treat that case as zero attempts so we still record a clean
        // login row instead of NPE'ing.
        int attempts = ipDetails == null ? 0 : ipDetails.getAttempts();
        int rawLockCount = ipDetails == null ? 0 : ipDetails.getLockCount();
        int lockCount = rawLockCount;
        if (attempts == 0) {
            lockCount -= 1;
        }
        String lockoutTime = TimeUtility.convertSecondsToString(
                clipCascadeProperties.getLockTimeoutSeconds()
                        * (lockCount * clipCascadeProperties.getLockTimeoutScalingFactor()));

        return userInfoService.setLoginDetails(
                username,
                ipAddressResolver.getUserIpAddress(),
                TimeUtility.getCurrentTimeInSeconds(),
                (attempts + (rawLockCount * clipCascadeProperties.getMaxAttemptsPerIp())) - 1,
                lockoutTime);
    }

    private static Comparator<UserDetailsView> byInfo(
            Comparator<UserInfo> infoComparator) {

        return Comparator.comparing(UserDetailsView::getInfo,
                Comparator.nullsLast(infoComparator));
    }

    private static final Map<String, Comparator<UserDetailsView>> USER_DETAILS_COMPARATORS = Map.ofEntries(
            Map.entry("username", byInfo(Comparator.comparing(UserInfo::getUsername,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("enabled", Comparator.comparing(UserDetailsView::getEnabled,
                    Comparator.nullsLast(Boolean::compare))),
            Map.entry("markedForDeletion", byInfo(Comparator.comparing(UserInfo::isMarkedForDeletion))),
            Map.entry("firstSignup", byInfo(Comparator.comparing(UserInfo::getFirstSignup,
                    Comparator.nullsLast(Long::compare)))),
            Map.entry("lastLogin", byInfo(Comparator.comparing(UserInfo::getLastLogin,
                    Comparator.nullsLast(Long::compare)))),
            Map.entry("firstSignupIp", byInfo(Comparator.comparing(UserInfo::getFirstSignupIp,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("lastLoginIp", byInfo(Comparator.comparing(UserInfo::getLastLoginIp,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("failedLoginAttempts", byInfo(Comparator.comparing(UserInfo::getFailedLoginAttempts))),
            Map.entry("lockoutTime", byInfo(Comparator.comparing(UserInfo::getLockoutTime,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("passwordChangedAt", byInfo(Comparator.comparing(UserInfo::getPasswordChangedAt,
                    Comparator.nullsLast(Long::compare)))),
            Map.entry("email", byInfo(Comparator.comparing(UserInfo::getEmail,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("otp", byInfo(Comparator.comparing(UserInfo::getOtp,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("phone", byInfo(Comparator.comparing(UserInfo::getPhone,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("firstName", byInfo(Comparator.comparing(UserInfo::getFirstName,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("lastName", byInfo(Comparator.comparing(UserInfo::getLastName,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))),
            Map.entry("notes", byInfo(Comparator.comparing(UserInfo::getNotes,
                    Comparator.nullsLast(String.CASE_INSENSITIVE_ORDER)))));

    /**
     * Backend-driven, joined view for the admin "User Details" table.
     * Combines UserInfo rows with Users.enabled and runs search/sort/paginate
     * server-side so the UI just renders one page at a time.
     */
    public PageResponse<UserDetailsView> getUserDetailsPage(
            int page,
            int size,
            String sort,
            String direction,
            String search) {

        List<UserInfo> infos = userInfoService.getAllUserDetails();
        Map<String, Boolean> enabledMap = userService.getAllUsers().stream()
                .collect(Collectors.toMap(Users::getUsername, Users::getEnabled,
                        (a, b) -> a));

        List<UserDetailsView> views = infos.stream()
                .map(info -> new UserDetailsView(info, enabledMap.get(info.getUsername())))
                .collect(Collectors.toList());

        String needle = (search == null) ? "" : search.trim().toLowerCase();
        Predicate<UserDetailsView> filter = needle.isEmpty()
                ? null
                : v -> {
                    UserInfo i = v.getInfo();
                    return PagingUtility.contains(i.getUsername(), needle)
                            || PagingUtility.contains(i.getEmail(), needle)
                            || PagingUtility.contains(i.getFirstName(), needle)
                            || PagingUtility.contains(i.getLastName(), needle)
                            || PagingUtility.contains(i.getPhone(), needle)
                            || PagingUtility.contains(i.getFirstSignupIp(), needle)
                            || PagingUtility.contains(i.getLastLoginIp(), needle)
                            || PagingUtility.contains(i.getNotes(), needle);
                };

        String effectiveSort = (sort == null || sort.isEmpty()) ? "lastLogin" : sort;
        String effectiveDir = (direction == null || direction.isEmpty()) ? "desc" : direction;

        return PagingUtility.apply(
                views,
                filter,
                USER_DETAILS_COMPARATORS,
                effectiveSort,
                effectiveDir,
                page,
                size,
                search);
    }

    public void deleteInactiveUsers(SessionService sessionService, Set<Users> excludedUsers) {
        if (clipCascadeProperties.getAccountPurgeTimeoutSeconds() < 0) {
            return;
        }

        Set<String> inactiveUsers = userInfoService.getInactiveUsers(
                clipCascadeProperties.getAccountPurgeTimeoutSeconds());

        // Remove excluded users from inactiveUsers
        Set<String> excludedUserIds = excludedUsers.stream()
                .map(Users::getUsername)
                .collect(Collectors.toSet());
        inactiveUsers.removeAll(excludedUserIds);

        for (String inactiveUser : inactiveUsers) {
            deleteUser(inactiveUser, sessionService);
        }
    }
}
