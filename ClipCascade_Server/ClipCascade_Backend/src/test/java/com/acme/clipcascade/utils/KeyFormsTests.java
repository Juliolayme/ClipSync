package com.acme.clipcascade.utils;

import static org.junit.jupiter.api.Assertions.*;

import java.nio.file.Path;
import java.util.Base64;
import java.util.HashSet;
import java.util.Set;

import org.junit.jupiter.api.Test;
import org.springframework.security.crypto.bcrypt.BCrypt;

import com.acme.clipcascade.utils.KeyForms.Settings;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/** What the server works out for accounts with their own key, against docs/v1/keys_vectors.json. */
class KeyFormsTests {

    private static final JsonNode VECTORS;

    static {
        try {
            VECTORS = new ObjectMapper().readTree(Path.of("../../docs/v1/keys_vectors.json").toFile());
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    private static byte[] bytes(JsonNode text) {
        return Base64.getUrlDecoder().decode(text.asText());
    }

    @Test
    void theFormOfAPasswordIsTheOneOfTheDevices() {
        assertEquals(5, VECTORS.get("passwords").size());
        for (JsonNode one : VECTORS.get("passwords")) {
            Settings settings = new Settings(one.get("salt").asText(), one.get("rounds").asInt());
            assertEquals(one.get("proof").asText(), KeyForms.proof(one.get("password").asText(), settings), one.get("name").asText());
            assertTrue(KeyForms.isProof(one.get("proof").asText()));
            assertTrue(KeyForms.isWrapped(one.get("wrapped").asText()));
        }
        assertTrue(KeyForms.isKeyId(VECTORS.get("keyId").asText()));
    }

    @Test
    void settingsThatNobodyMayAskForAreRefused() {
        for (JsonNode one : VECTORS.get("refusedSettings")) {
            assertFalse(KeyForms.isSalt(one.get("salt").textValue()) && one.get("rounds").isInt()
                    && KeyForms.areRounds(one.get("rounds").intValue()), one.get("name").asText());
        }
    }

    @Test
    void aNameThatNobodyHasGetsTheSameSaltEachTime() {
        for (JsonNode one : VECTORS.get("server").get("madeUpSalts")) {
            assertEquals(one.get("salt").asText(),
                    KeyForms.madeUpSalt(bytes(one.get("serverSecret")), one.get("username").asText()));
        }
    }

    @Test
    void theBoxIsEncryptedOnceMoreInTheDatabase() {
        JsonNode one = VECTORS.get("server").get("boxAtRest");
        String bcrypt = BCrypt.hashpw(one.get("proof").asText(), one.get("boxSalt").asText());
        assertEquals(one.get("bcrypt").asText(), bcrypt);
        String keyId = one.get("keyId").asText();
        String wrapped = one.get("wrapped").asText();
        assertEquals(one.get("stored").asText(), KeyForms.storeBox(bcrypt, keyId, wrapped, bytes(one.get("nonce"))));
        assertEquals(wrapped, KeyForms.loadBox(bcrypt, keyId, one.get("stored").asText()));

        String stored = KeyForms.storeBox(bcrypt, keyId, wrapped);
        assertEquals(118, stored.length());
        assertNotEquals(stored, KeyForms.storeBox(bcrypt, keyId, wrapped), "a new nonce each time");
        assertEquals(wrapped, KeyForms.loadBox(bcrypt, keyId, stored));
        assertNull(KeyForms.loadBox(BCrypt.hashpw("v2.other", one.get("boxSalt").asText()), keyId, stored));
        assertNull(KeyForms.loadBox(bcrypt, "AAAAAAAAAAA", stored));
        assertNull(KeyForms.loadBox(bcrypt, keyId, "AAAA"));
        assertNull(KeyForms.loadBox(bcrypt, keyId, "not base64!"));
    }

    @Test
    void generatedPasswordsHaveTheLettersOfTheRule() {
        Set<String> made = new HashSet<>();
        for (int i = 0; i < 200; i++) {
            String password = KeyForms.generatePassword();
            assertTrue(password.matches("[" + VECTORS.get("generated").get("alphabet").asText() + "]{16}"), password);
            made.add(password);
        }
        assertEquals(200, made.size());
    }
}
