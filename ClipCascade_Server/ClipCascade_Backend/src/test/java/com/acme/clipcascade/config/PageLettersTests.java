package com.acme.clipcascade.config;

import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.File;

import org.junit.jupiter.api.Test;

/** The letters of the pages (assets/fonts) count towards what an address may load without an account. */
class PageLettersTests {

    /** ShareRulesTests counts 130 people without the letters, as browsers keep them for a month. With them it is 90. */
    @Test
    void ninetyPeopleStillOpenThePagesForTheFirstTimeAtOnce() {
        long pages = new File("src/main/resources/static/assets/css/app.css").length() + 60_000;
        for (File file : new File("src/main/resources/static/assets/js").listFiles()) {
            if (!file.getName().equals("common-passwords.js")) { // Not on the pages for guests, but for new accounts.
                pages += file.length() + 1_024;
            }
        }
        for (File file : new File("src/main/resources/static/assets/fonts").listFiles()) {
            if (!file.getName().contains("-latin-ext-")) { // Only for letters that neither English nor Vietnamese has.
                pages += file.length() + 1_024;
            }
        }
        assertTrue(90 * pages < PublicPagesFilter.AT_ONCE, "one visit needs " + pages);
    }
}
