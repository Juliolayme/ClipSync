package com.acme.clipcascade.model;

import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * What is known about a device that is signed in. It is kept as one text in the session, because a
 * session outlives versions of this server.
 *
 * @param signedInAt when it signed in, in milliseconds, 0 when that is not known
 * @param kind       {@code windows}, {@code mac}, {@code linux} or {@code android} for an app that said so,
 *                   {@code computer} for an app on a computer of an unknown kind, {@code browser}, or empty
 * @param system     what a browser runs on: a word from {@link #SYSTEMS}, or empty
 * @param name       the name the device gave itself, or that of the browser; empty when unknown
 */
public record DeviceDescription(long signedInAt, String kind, String system, String name) {

    public static final String SESSION_ATTRIBUTE = "clipcascade.device";
    public static final DeviceDescription UNKNOWN = new DeviceDescription(0, "", "", "");

    private static final int MAX_NAME_LENGTH = 64;
    // Also what turns the direction of text around or cannot be seen: with it one name can look like another.
    private static final Pattern NOT_SHOWN = Pattern.compile("[\\p{Cc}\\p{Cf}\\p{Cs}\\p{Co}\\p{Zl}\\p{Zp}]");
    private static final Pattern WRITTEN = Pattern.compile("(\\d{1,18})\n([a-z]*)\n([a-z]*)\n(.*)");

    // The first that fits counts: most browsers also claim to be the ones further down.
    private static final String[][] BROWSERS = {
            { "coc_coc_browser", "Cốc Cốc" }, { "Edg", "Edge" }, { "OPR/", "Opera" }, { "OPT/", "Opera" },
            { "SamsungBrowser/", "Samsung Internet" }, { "Firefox/", "Firefox" }, { "FxiOS/", "Firefox" },
            { "CriOS/", "Chrome" }, { "Chrome/", "Chrome" }, { "Safari/", "Safari" } };
    private static final String[][] SYSTEMS = {
            { "iPhone", "iphone" }, { "iPad", "ipad" }, { "Android", "android" }, { "Windows", "windows" },
            { "CrOS", "chromeos" }, { "Macintosh", "mac" }, { "Linux", "linux" } };

    /** From what a browser or an app says about itself with every request. Only words from here come out of it. */
    public static DeviceDescription fromUserAgent(String userAgent, long signedInAt) {
        String agent = userAgent == null ? "" : userAgent;
        if (agent.startsWith("Mozilla/")) {
            return new DeviceDescription(signedInAt, "browser", first(SYSTEMS, agent), first(BROWSERS, agent));
        }
        // The libraries of the two apps. They tell their name when they connect.
        String kind = agent.startsWith("okhttp/") ? "android" : agent.startsWith("python-requests/") ? "computer" : "";
        return new DeviceDescription(signedInAt, kind, "", "");
    }

    private static String first(String[][] choices, String agent) {
        for (String[] choice : choices) {
            if (agent.contains(choice[0])) {
                return choice[1];
            }
        }
        return "";
    }

    /** For an app that said its name. The kind must be one of the known ones. */
    public DeviceDescription introduced(String newName, String newKind) {
        String clean = clean(newName);
        // Where a name is missing, the kind stands in for it elsewhere.
        return new DeviceDescription(signedInAt, newKind, "", clean.equals(newKind) ? "" : clean);
    }

    private static String clean(String name) {
        String clean = NOT_SHOWN.matcher(name).replaceAll("").strip();
        return clean.codePointCount(0, clean.length()) <= MAX_NAME_LENGTH ? clean
                : clean.substring(0, clean.offsetByCodePoints(0, MAX_NAME_LENGTH)).strip();
    }

    /** Unknown for a session that has none, or one of another version. */
    public static DeviceDescription read(Object attribute) {
        Matcher written = WRITTEN.matcher(attribute instanceof String text ? text : "");
        return written.matches() ? new DeviceDescription(Long.parseLong(written.group(1)), written.group(2),
                written.group(3), written.group(4)) : UNKNOWN;
    }

    public String write() {
        return signedInAt + "\n" + kind + "\n" + system + "\n" + name;
    }

    /** For an answer to the owner of the device. */
    public Map<String, Object> toMap() {
        return Map.of("name", name, "kind", kind, "system", system);
    }
}
