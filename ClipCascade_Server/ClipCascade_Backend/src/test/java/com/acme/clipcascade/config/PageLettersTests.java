package com.acme.clipcascade.config;

import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;

/** How many people with one address can open the pages for the first time, letters (assets/fonts) and pictures included. */
class PageLettersTests {

    private static final Path RESOURCES = Path.of("src/main/resources");
    private static final int REQUEST_COST = 1_024; // As in PublicPagesFilter.

    /** What a browser that has nothing yet loads for these pages together. What two of them share counts once. */
    private static long firstVisit(String... pages) throws IOException {
        Set<Path> files = new TreeSet<>();
        for (String page : pages) {
            Path html = RESOURCES.resolve(page);
            files.add(html);
            // Scripts, the style and the pictures. What the page itself asks the server for is a few bytes.
            for (Matcher asset = Pattern.compile("(?:src|href)=\"/(assets/[^\"#?]+)").matcher(Files.readString(html)); asset.find();) {
                files.add(RESOURCES.resolve("static").resolve(asset.group(1)));
            }
        }
        try (Stream<Path> letters = Files.list(RESOURCES.resolve("static/assets/fonts"))) {
            // Those left out are for letters that neither English nor Vietnamese has.
            letters.filter(file -> file.toString().endsWith(".woff2") && !file.toString().contains("-latin-ext-")).forEach(files::add);
        }
        long bytes = 0;
        for (Path file : files) {
            bytes += Files.size(file) + REQUEST_COST;
        }
        return bytes;
    }

    @Test
    void aWholeOfficeOpensAnyPageForGuestsForTheFirstTimeAtOnce() throws IOException {
        for (String page : new String[] {"login", "signup", "logout", "share", "get", "give", "link"}) {
            long visit = firstVisit("templates/" + page + ".html");
            assertTrue(visit > 250_000 && 140 * visit < PublicPagesFilter.AT_ONCE, page + " needs " + visit);
        }
    }

    /** The scripts of the page behind the sign-in count for the address as well. */
    @Test
    void aHundredAndTwentyPeopleSignInForTheFirstTimeAtOnce() throws IOException {
        long visit = firstVisit("templates/login.html", "static/index.html");
        assertTrue(120 * visit < PublicPagesFilter.AT_ONCE, "signing in needs " + visit);
    }
}
