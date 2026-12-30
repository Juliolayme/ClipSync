package com.acme.clipcascade.model;

import static org.junit.jupiter.api.Assertions.*;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

class DeviceDescriptionTests {

    @ParameterizedTest
    @CsvSource(delimiter = '|', textBlock = """
            Chrome | windows | Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36
            Edge | windows | Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0
            Edge | android | Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36 EdgA/131.0.0.0
            Cốc Cốc | windows | Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) coc_coc_browser/125.0 Chrome/119.0.0.0 Safari/537.36
            Opera | mac | Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 OPR/116.0.0.0
            Samsung Internet | android | Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/27.0 Chrome/125.0.0.0 Mobile Safari/537.36
            Firefox | linux | Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0
            Safari | iphone | Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1
            Chrome | iphone | Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0.0.0 Mobile/15E148 Safari/604.1
            Chrome | chromeos | Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36
            '' | '' | Mozilla/5.0 <b>me</b>
            """)
    void aBrowserInAFewWords(String name, String system, String userAgent) {
        assertEquals(new DeviceDescription(5, "browser", system, name), DeviceDescription.fromUserAgent(userAgent, 5));
    }

    @Test
    void theAppsAreNoBrowsers() {
        assertEquals("android", DeviceDescription.fromUserAgent("okhttp/4.9.2", 5).kind());
        assertEquals("computer", DeviceDescription.fromUserAgent("python-requests/2.32.3", 5).kind());
        assertEquals(new DeviceDescription(5, "", "", ""), DeviceDescription.fromUserAgent(null, 5));
        assertEquals("", DeviceDescription.fromUserAgent("curl/8.5 <script>", 5).name());
    }

    @Test
    void aNameCannotHideWhatItSays() {
        DeviceDescription signedIn = DeviceDescription.fromUserAgent("okhttp/4.9.2", 5);
        assertEquals(new DeviceDescription(5, "android", "", "Máy của Lan 📱"),
                signedIn.introduced(" Máy\u0000 của\n Lan 📱\u202e\u200b ", "android"));
        assertEquals("", signedIn.introduced("android", "android").name(), "that is no name");
        assertEquals("", signedIn.introduced("\u202e\ud83d", "android").name());
        assertEquals("📱".repeat(64), signedIn.introduced("📱".repeat(100), "android").name());
    }

    @Test
    void itIsReadBackAsItWasWritten() {
        DeviceDescription one = new DeviceDescription(1735500000000L, "browser", "windows", "Cốc Cốc");
        assertEquals(one, DeviceDescription.read(one.write()));
        assertEquals(DeviceDescription.UNKNOWN, DeviceDescription.read(DeviceDescription.UNKNOWN.write()));
        for (Object strange : new Object[] { null, 5, "", "x", "1\nA\n\n", "99999999999999999999\n\n\n" }) {
            assertEquals(DeviceDescription.UNKNOWN, DeviceDescription.read(strange));
        }
    }
}
