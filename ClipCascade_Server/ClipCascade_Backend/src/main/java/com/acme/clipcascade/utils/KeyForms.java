package com.acme.clipcascade.utils;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.text.Normalizer;
import java.util.Arrays;
import java.util.Base64;
import java.util.regex.Pattern;

import javax.crypto.Cipher;
import javax.crypto.Mac;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;

/** The calculations of docs/v1/KEYS.md that the server needs, checked with docs/v1/keys_vectors.json. */
public final class KeyForms {

    /** For new passwords, and for names that do not exist. */
    public static final int ROUNDS = 1_000_000;
    private static final int FEWEST_ROUNDS = 1_000_000;
    private static final int MOST_ROUNDS = 2_000_000;

    private static final String ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"; // Without i, l, o, 0 and 1.
    private static final int GENERATED_LENGTH = 16;
    private static final int NONCE = 12;
    private static final int TAG_BITS = 128;
    private static final String BOX_AT_REST = "clipcascade v2 box at rest";

    // The last letter holds only the bits that are left, so that every value can be written in one way only.
    private static final Pattern SALT = Pattern.compile("[A-Za-z0-9_-]{21}[AQgw]");
    private static final Pattern KEY_ID = Pattern.compile("[A-Za-z0-9_-]{10}[AEIMQUYcgkosw048]");
    private static final Pattern PROOF = Pattern.compile("v2\\.[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]");
    private static final Pattern WRAPPED = Pattern.compile("[A-Za-z0-9_-]{80}");
    private static final Pattern FAST_FORM = Pattern.compile("[0-9a-f]{128}");

    private static final SecureRandom RANDOM = new SecureRandom();

    private KeyForms() {
    }

    /** The settings that a device has chosen for a password. */
    public record Settings(String salt, int rounds) {
    }

    public static boolean isSalt(String text) {
        return text != null && SALT.matcher(text).matches();
    }

    public static boolean areRounds(int rounds) {
        return rounds >= FEWEST_ROUNDS && rounds <= MOST_ROUNDS;
    }

    public static boolean isKeyId(String text) {
        return text != null && KEY_ID.matcher(text).matches();
    }

    public static boolean isProof(String text) {
        return text != null && PROOF.matcher(text).matches();
    }

    public static boolean isWrapped(String text) {
        return text != null && WRAPPED.matcher(text).matches();
    }

    /** What apps send for an account that has not moved: SHA3-512 in hex. */
    public static boolean isFastForm(String text) {
        return text != null && FAST_FORM.matcher(text).matches();
    }

    /** What a connection calls itself has the form of a salt: 16 bytes. */
    public static boolean isConnectionName(String text) {
        return isSalt(text);
    }

    /** So have the id of a device and that of a parcel. */
    public static boolean isId(String text) {
        return isSalt(text);
    }

    public static String b64u(byte[] bytes) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    public static byte[] bytes(String text) {
        return Base64.getUrlDecoder().decode(text);
    }

    /** HKDF-SHA256 without a salt, 32 bytes. */
    static byte[] hkdf(byte[] material, String info) {
        byte[] name = info.getBytes(StandardCharsets.US_ASCII);
        byte[] block = new byte[name.length + 1];
        System.arraycopy(name, 0, block, 0, name.length);
        block[name.length] = 1;
        return hmac(hmac(new byte[32], material), block);
    }

    private static byte[] hmac(byte[] key, byte[] data) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            return mac.doFinal(data);
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    /** What a device sends for this password. Takes the better part of a second. */
    public static String proof(String password, Settings settings) {
        char[] letters = Normalizer.normalize(password, Normalizer.Form.NFC).toCharArray();
        try {
            byte[] stretched = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
                    .generateSecret(new PBEKeySpec(letters, bytes(settings.salt()), settings.rounds(), 256)).getEncoded();
            return "v2." + b64u(hkdf(stretched, "clipcascade v2 sign-in"));
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    /** The salt for a name that does not exist: the same each time, and nobody can tell that it is made up. */
    public static String madeUpSalt(byte[] serverSecret, String username) {
        byte[] whole = hmac(serverSecret, username.getBytes(StandardCharsets.UTF_8));
        return b64u(Arrays.copyOf(whole, 16));
    }

    /** bcryptText: the whole 60 letters that bcrypt makes of the proof with a salt of the box's own. */
    public static String storeBox(String bcryptText, String keyId, String wrapped) {
        byte[] nonce = new byte[NONCE];
        RANDOM.nextBytes(nonce);
        return storeBox(bcryptText, keyId, wrapped, nonce);
    }

    static String storeBox(String bcryptText, String keyId, String wrapped, byte[] nonce) {
        try {
            byte[] sealed = cipher(Cipher.ENCRYPT_MODE, bcryptText, keyId, nonce).doFinal(bytes(wrapped));
            byte[] stored = new byte[NONCE + sealed.length];
            System.arraycopy(nonce, 0, stored, 0, NONCE);
            System.arraycopy(sealed, 0, stored, NONCE, sealed.length);
            return b64u(stored);
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    /** The box as the devices know it. Null when the database holds something else there. */
    public static String loadBox(String bcryptText, String keyId, String stored) {
        try {
            byte[] all = bytes(stored);
            return b64u(cipher(Cipher.DECRYPT_MODE, bcryptText, keyId, all).doFinal(all, NONCE, all.length - NONCE));
        } catch (GeneralSecurityException | IllegalArgumentException e) {
            return null;
        }
    }

    private static Cipher cipher(int mode, String bcryptText, String keyId, byte[] startsWithNonce)
            throws GeneralSecurityException {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(mode, new SecretKeySpec(hkdf(bcryptText.getBytes(StandardCharsets.US_ASCII), BOX_AT_REST), "AES"),
                new GCMParameterSpec(TAG_BITS, startsWithNonce, 0, NONCE));
        cipher.updateAAD(BOX_AT_REST.getBytes(StandardCharsets.US_ASCII));
        cipher.updateAAD(bytes(keyId));
        return cipher;
    }

    /** 16 letters and digits that are easy to tell apart. */
    public static String generatePassword() {
        StringBuilder password = new StringBuilder();
        while (password.length() < GENERATED_LENGTH) {
            password.append(ALPHABET.charAt(RANDOM.nextInt(ALPHABET.length())));
        }
        return password.toString();
    }
}
