package com.acme.clipcascade.service;

import java.util.Objects;

import org.springframework.stereotype.Service;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.service.AccountKeys.Account;
import com.acme.clipcascade.utils.KeyForms;
import com.acme.clipcascade.utils.KeyForms.Settings;

import jakarta.servlet.http.HttpSession;

/**
 * What a signed-in device may do with the key and the password of its v 2 account, and how an account becomes one,
 * see docs/v1/KEYS.md, section 4. Everything that goes wrong is a {@link Refused}.
 *
 * Logins are ended after the change is in the database. A login that is made in between is noticed by the device
 * itself, which asks for /account-protection at every connection.
 */
@Service
public class AccountKeyService {

    /** Both are null when no device has made a key since the last new password. */
    public record Box(String keyId, String wrapped) {
        @Override
        public String toString() {
            return "Box[REDACTED]";
        }
    }

    private final AccountKeys accounts;
    private final PasswordChangeRateLimiter limiter;
    private final SessionService sessions;
    private final FacadeUserService users;

    public AccountKeyService(AccountKeys accounts, PasswordChangeRateLimiter limiter, SessionService sessions,
            FacadeUserService users) {
        this.accounts = accounts;
        this.limiter = limiter;
        this.sessions = sessions;
        this.users = users;
    }

    public Box open(String username, HttpSession login, String proof) {
        Account account = moved(username);
        check(login, proof, account);
        // A box that does not open here was damaged in the database. The app then offers to make a new key.
        return new Box(account.own().keyId(), accounts.box(proof, account.own()));
    }

    /** replaces: the key that is there now, null for none. */
    public void putKey(String username, HttpSession login, String proof, String replaces, String keyId, String wrapped) {
        Account account = moved(username);
        check(login, proof, account);
        if (!Objects.equals(replaces, account.own().keyId())) {
            throw Refused.replaced();
        }
        if (!accounts.putKey(account, proof, keyId, wrapped)) {
            throw changedMeanwhile(account);
        }
        if (replaces != null) {
            sessions.logoutOthers(username, login.getId());
        }
    }

    public void move(String username, HttpSession login, String currentPassword, Settings settings, String proof,
            String keyId, String wrapped) {
        Account account = accounts.find(username);
        if (account == null || account.moved()) {
            throw Refused.moved();
        }
        check(login, currentPassword, account);
        refuseDefault(account, settings, proof);
        if (!accounts.move(account, settings, proof, keyId, wrapped)) {
            throw changedMeanwhile(account);
        }
        sessions.logoutOthers(username, login.getId());
        users.passwordWasChanged(username, account.role());
    }

    public void changePassword(String username, HttpSession login, String currentPassword, Settings settings, String proof) {
        Account account = moved(username);
        check(login, currentPassword, account);
        refuseDefault(account, settings, proof);
        if (!accounts.changePassword(account, settings, proof)) {
            throw changedMeanwhile(account);
        }
        sessions.logoutAllSessions(username);
        users.passwordWasChanged(username, account.role());
    }

    /** By the administrator, for somebody else. False when there is no such user. */
    public boolean setPassword(String username, Settings settings, String proof) {
        Account account = accounts.find(username);
        if (account == null) {
            return false;
        }
        while (!accounts.changePassword(moved(username), settings, proof)) {
            // The user has changed it at the same moment. The administrator's one counts.
        }
        sessions.logoutAllSessions(username);
        users.passwordWasChanged(username, account.role());
        return true;
    }

    /** A form without a salt was made for an account of the old kind. */
    public void refuseFastForm(String username) {
        if (accounts.isMoved(username)) {
            throw Refused.reloadPage();
        }
    }

    private Account moved(String username) {
        Account account = accounts.find(username);
        if (account == null || !account.moved()) {
            throw Refused.notMoved();
        }
        return account;
    }

    /** Only wrong ones count, and only for the login that sends them. */
    private void check(HttpSession login, String given, Account account) {
        String who = PasswordChangeRateLimiter.keyOf(login);
        if (!limiter.tryAcquire(who)) {
            throw Refused.waitFor(limiter.minutesLeft(who));
        }
        if (!accounts.isPassword(given, account)) {
            throw limiter.isRateLimited(who) ? Refused.waitFor(limiter.minutesLeft(who)) : Refused.wrongPassword();
        }
        limiter.reset(who);
    }

    /** The server cannot see which password was chosen, but it can work out the form of this one (PRE-01). */
    private static void refuseDefault(Account account, Settings settings, String proof) {
        if (RoleConstants.ADMIN.equals(account.role())
                && KeyForms.proof(ServerConstants.DEFAULT_ADMIN_PASSWORD, settings).equals(proof)) {
            throw Refused.defaultPassword();
        }
    }

    private Refused changedMeanwhile(Account seen) {
        Account now = accounts.find(seen.username());
        if (now == null || !now.password().equals(seen.password()) && now.moved() == seen.moved()) {
            return Refused.wrongPassword();
        }
        return now.moved() == seen.moved() ? Refused.replaced() : now.moved() ? Refused.moved() : Refused.notMoved();
    }
}
