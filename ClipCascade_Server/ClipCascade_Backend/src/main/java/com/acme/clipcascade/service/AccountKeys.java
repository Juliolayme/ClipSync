package com.acme.clipcascade.service;

import java.security.SecureRandom;
import java.util.Base64;
import java.util.List;
import java.util.Objects;
import java.util.function.Function;

import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.security.crypto.bcrypt.BCrypt;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import com.acme.clipcascade.utils.KeyForms;
import com.acme.clipcascade.utils.KeyForms.Settings;

/**
 * Which accounts have a key of their own (v 2), and what the server keeps for them, see docs/v1/KEYS.md, section 4.
 *
 * Every change of a password happens here, with the row of the user locked, and only if the account is still as the
 * caller has seen it. Everything slow is done before. Plain SQL, because the objects of JPA live as long as a request
 * and would show what was there before somebody else's change.
 */
@Service
public class AccountKeys {

    private static final String READ = """
            SELECT u.username, u.role, u.password, p.salt, p.rounds, p.key_id, p.box_salt, p.wrapped_key
            FROM users u LEFT JOIN account_protection p ON p.username = u.username AND p.verifier = u.password
            WHERE u.username = ?""";
    private static final RowMapper<Account> ACCOUNT = (row, number) -> new Account(
            row.getString("username"), row.getString("role"), row.getString("password"),
            row.getString("salt") == null ? null
                    : new OwnKey(new Settings(row.getString("salt"), row.getInt("rounds")), row.getString("key_id"),
                            row.getString("box_salt"), row.getString("wrapped_key")));

    /** What stands beside the password of a v 2 account. The last three are null until a device has made a key. */
    public record OwnKey(Settings settings, String keyId, String boxSalt, String storedBox) {
        @Override
        public String toString() {
            return "OwnKey[REDACTED]";
        }
    }

    /** An account as it was read. password is what bcrypt made of it. own is null for a v 1 account. */
    public record Account(String username, String role, String password, OwnKey own) {
        public boolean moved() {
            return own != null;
        }

        @Override
        public String toString() {
            return "Account[REDACTED]";
        }
    }

    private static final int MAX_USERNAME_LENGTH = 255; // users.username in schema.sql

    private final JdbcTemplate jdbc;
    private final TransactionTemplate transactions;
    private final BCryptPasswordEncoder encoder;
    private volatile byte[] secret;

    public AccountKeys(JdbcTemplate jdbc, PlatformTransactionManager transactionManager, BCryptPasswordEncoder encoder) {
        this.jdbc = jdbc;
        this.transactions = new TransactionTemplate(transactionManager);
        this.encoder = encoder;
    }

    /* ---- Reading ---- */

    /** Null when there is no such user. Capital letters count. */
    public Account find(String username) {
        return username == null ? null : jdbc.query(READ, ACCOUNT, username).stream().findFirst().orElse(null);
    }

    public boolean isMoved(String username) {
        Account account = find(username);
        return account != null && account.moved();
    }

    /** What an app has to know before it can send a password. Null: the old way. A name that nobody has gets an answer too. */
    public Settings settingsFor(String username) {
        // Nobody can have such a name, and not every database takes a question about it.
        boolean possible = username.length() <= MAX_USERNAME_LENGTH && username.indexOf('\0') < 0;
        Account account = possible ? find(username) : null;
        if (account == null) {
            return new Settings(KeyForms.madeUpSalt(secret(), username), KeyForms.ROUNDS);
        }
        return account.moved() ? account.own().settings() : null;
    }

    public boolean isPassword(String given, Account account) {
        return encoder.matches(given, account.password());
    }

    /** The box as the devices know it. Null when there is none, or none that this proof opens. */
    public String box(String proof, OwnKey own) {
        return own.storedBox() == null ? null
                : KeyForms.loadBox(BCrypt.hashpw(proof, own.boxSalt()), own.keyId(), own.storedBox());
    }

    private byte[] secret() {
        byte[] known = secret;
        if (known == null) {
            byte[] fresh = new byte[32];
            new SecureRandom().nextBytes(fresh);
            if (readSecret().isEmpty()) {
                try {
                    jdbc.update("INSERT INTO server_secret (id, secret) VALUES (1, ?)", KeyForms.b64u(fresh));
                } catch (DuplicateKeyException e) {
                    // Another request was first. Its value counts.
                }
            }
            known = Base64.getUrlDecoder().decode(readSecret().getFirst());
            secret = known;
        }
        return known;
    }

    private List<String> readSecret() {
        return jdbc.queryForList("SELECT secret FROM server_secret WHERE id = 1", String.class);
    }

    /* ---- Changing. Each answers whether it did: false when the account is not as it was seen any more. ---- */

    /** From v 1 to v 2. */
    public boolean move(Account seen, Settings settings, String proof, String keyId, String wrapped) {
        String password = encoder.encode(proof);
        OwnKey own = withKey(settings, proof, keyId, wrapped);
        return locked(seen.username(), now -> now.password().equals(seen.password()) && !now.moved()
                && write(now, password, own));
    }

    /** Puts a key where seen has another one, or none. */
    public boolean putKey(Account seen, String proof, String keyId, String wrapped) {
        OwnKey own = withKey(seen.own().settings(), proof, keyId, wrapped);
        return locked(seen.username(), now -> now.password().equals(seen.password()) && now.moved()
                && Objects.equals(now.own().keyId(), seen.own().keyId()) && write(now, now.password(), own));
    }

    /** A new password for a v 2 account takes its key away. */
    public boolean changePassword(Account seen, Settings settings, String proof) {
        String password = encoder.encode(proof);
        return locked(seen.username(), now -> now.password().equals(seen.password()) && now.moved()
                && write(now, password, new OwnKey(settings, null, null, null)));
    }

    /** A new password for a v 1 account, which stays one. */
    public boolean changeFastForm(String username, String fastForm) {
        String password = encoder.encode(fastForm);
        return locked(username, now -> !now.moved() && write(now, password, null));
    }

    /** For a user that is just being made, whose password is already in the database. */
    public void add(String username, String encodedPassword, Settings settings) {
        delete(username); // Left there by an older server.
        insert(username, encodedPassword, new OwnKey(settings, null, null, null));
    }

    public void rename(String oldUsername, String newUsername) {
        delete(newUsername); // Left there by an older server.
        jdbc.update("UPDATE users SET username = ? WHERE username = ?", newUsername, oldUsername);
        jdbc.update("UPDATE account_protection SET username = ? WHERE username = ?", newUsername, oldUsername);
    }

    public void delete(String username) {
        jdbc.update("DELETE FROM account_protection WHERE username = ?", username);
    }

    /** Rows that an older server has left behind count for nothing. There is no reason to keep their boxes either. */
    public void removeLeftovers() {
        jdbc.update("DELETE FROM account_protection WHERE NOT EXISTS (SELECT 1 FROM users "
                + "WHERE users.username = account_protection.username AND users.password = account_protection.verifier)");
    }

    private OwnKey withKey(Settings settings, String proof, String keyId, String wrapped) {
        String boxSalt = BCrypt.gensalt("$2b", 12);
        return new OwnKey(settings, keyId, boxSalt, KeyForms.storeBox(BCrypt.hashpw(proof, boxSalt), keyId, wrapped));
    }

    private boolean locked(String username, Function<Account, Boolean> step) {
        return Boolean.TRUE.equals(transactions.execute(transaction -> {
            jdbc.queryForList("SELECT username FROM users WHERE username = ? FOR UPDATE", String.class, username);
            Account now = find(username);
            return now != null && step.apply(now);
        }));
    }

    private boolean write(Account now, String password, OwnKey own) {
        jdbc.update("UPDATE users SET password = ? WHERE username = ?", password, now.username());
        delete(now.username());
        if (own != null) {
            insert(now.username(), password, own);
        }
        return true;
    }

    private void insert(String username, String password, OwnKey own) {
        jdbc.update("INSERT INTO account_protection (username, salt, rounds, verifier, key_id, box_salt, wrapped_key) "
                + "VALUES (?, ?, ?, ?, ?, ?, ?)", username, own.settings().salt(), own.settings().rounds(), password,
                own.keyId(), own.boxSalt(), own.storedBox());
    }
}
