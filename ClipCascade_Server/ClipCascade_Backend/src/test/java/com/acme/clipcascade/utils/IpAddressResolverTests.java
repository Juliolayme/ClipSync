package com.acme.clipcascade.utils;

import static org.junit.jupiter.api.Assertions.*;

import java.util.List;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;

/** Whose address counts, for every way a server can be reached. */
class IpAddressResolverTests {

    @AfterEach
    void forget() {
        RequestContextHolder.resetRequestAttributes();
    }

    private static MockHttpServletRequest request(String remote, String... forwardedFor) {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setRemoteAddr(remote);
        for (String line : forwardedFor) {
            request.addHeader("X-Forwarded-For", line);
        }
        return request;
    }

    private static String visitor(IpAddressResolver resolver, HttpServletRequest request) {
        RequestContextHolder.setRequestAttributes(new ServletRequestAttributes(request));
        return resolver.getUserIpAddress();
    }

    @ParameterizedTest
    @CsvSource(nullValues = "-", value = {
            // Straight from the Internet or the home network: nobody can choose an address.
            "none,      203.0.113.7,           -,                              203.0.113.7",
            "none,      203.0.113.7,           198.51.100.1,                   203.0.113.7",
            "framework, 203.0.113.7,           198.51.100.1,                   203.0.113.7",
            "none,      192.168.1.5,           198.51.100.1,                   192.168.1.5",
            "'',        172.17.0.1,            198.51.100.1,                   172.17.0.1",
            "framework, 100.101.102.103,       198.51.100.1,                   100.101.102.103", // Tailscale is no home network.
            // A proxy or tunnel on this computer.
            "none,      127.0.0.1,             198.51.100.1,                   198.51.100.1",
            "none,      0:0:0:0:0:0:0:1,       198.51.100.1:4711,              198.51.100.1",
            "none,      127.0.0.1,             -,                              127.0.0.1",
            // A proxy in a container or elsewhere in the private network. Only what it added counts.
            "framework, 172.18.0.2,            198.51.100.1,                   198.51.100.1",
            "FRAMEWORK, 172.18.0.2,            '9.9.9.9, 198.51.100.1',        198.51.100.1",
            "native,    10.0.0.2,              '127.0.0.1,198.51.100.1',       198.51.100.1",
            "framework, 172.18.0.2,            '9.9.9.9, 192.168.1.5',         192.168.1.5",   // Someone at home.
            "framework, 172.18.0.2,            192.168.1.5,                    192.168.1.5",
            "framework, fd00::2,               '[2001:db8:1:2::1]:4711',       2001:db8:1:2:0:0:0:1",
            "framework, fe80::1%eth0,          2001:db8::1,                    2001:db8:0:0:0:0:0:1",
            "framework, ::ffff:172.18.0.2,     198.51.100.1,                   198.51.100.1",
            "none,      ::ffff:203.0.113.7,    198.51.100.1,                   203.0.113.7",
            // A proxy that writes something else than an address.
            "framework, 192.168.1.5,           evil.example,                   192.168.1.5",
            "framework, 192.168.1.5,           '198.51.100.1, unknown',        192.168.1.5",
            "framework, 192.168.1.5,           '198.51.100.1,',                192.168.1.5",
            "framework, 192.168.1.5,           '',                             192.168.1.5",
            "none,      -,                     198.51.100.1,                   unknown" })
    void withoutASettingOneProxyNextDoorCounts(String strategy, String remote, String forwardedFor, String expected) {
        MockHttpServletRequest request = forwardedFor == null ? request(remote) : request(remote, forwardedFor);
        assertEquals(expected, visitor(new IpAddressResolver("", strategy), request));
    }

    @ParameterizedTest
    @CsvSource(value = {
            "none,                         127.0.0.1,     198.51.100.1,                               127.0.0.1",
            "none,                         172.18.0.2,    198.51.100.1,                               172.18.0.2",
            "172.18.0.2,                   172.18.0.2,    198.51.100.1,                               198.51.100.1",
            "172.18.0.2,                   172.18.0.3,    198.51.100.1,                               172.18.0.3",
            "172.18.0.2,                   172.18.0.2,    '198.51.100.1, 192.168.1.5',                192.168.1.5",
            "private,                      172.18.0.2,    '9.9.9.9, 198.51.100.1, 172.18.0.5',        198.51.100.1",
            "private,                      172.18.0.2,    '192.168.1.5, 172.18.0.5',                  192.168.1.5",
            "'private, 104.16.0.0/13',     172.18.0.2,    '9.9.9.9, 198.51.100.1, 104.23.255.255',    198.51.100.1",
            "'private, 104.16.0.0/13',     172.18.0.2,    '9.9.9.9, 198.51.100.1, 104.24.0.0',        104.24.0.0",
            "'104.16.0.0/13,2400:cb00::/32', 2400:cb00:7::1, '9.9.9.9, 2001:db8::1',                  2001:db8:0:0:0:0:0:1",
            "'2400:cb00::/32',             2400:cb01::1,  2001:db8::1,                                2400:cb01:0:0:0:0:0:1",
            "0.0.0.0/0,                    203.0.113.7,   '198.51.100.1, 198.51.100.2',               198.51.100.1" })
    void theSettingNamesTheProxiesExactly(String setting, String remote, String forwardedFor, String expected) {
        assertEquals(expected, visitor(new IpAddressResolver(setting, "framework"), request(remote, forwardedFor)));
        assertEquals(expected, visitor(new IpAddressResolver(setting, "none"), request(remote, forwardedFor)));
    }

    @ParameterizedTest
    @ValueSource(strings = { "proxy.example.com", "172.18.0.2/33", "172.18.0.2/-1", "172.18.0.2/", "/8", "172.18.0.256", "private 10.0.0.1", "fd00::/129" })
    void aWrongSettingStopsTheServerAndIsNamed(String setting) {
        String message = assertThrows(IllegalArgumentException.class, () -> new IpAddressResolver(setting, "none")).getMessage();
        assertTrue(message.contains("CC_TRUSTED_PROXIES") && message.contains(setting), message);
    }

    @Test
    void aProxyThatAddsALineOfItsOwnIsHeardLast() {
        assertEquals("198.51.100.1", visitor(new IpAddressResolver("", "none"), request("127.0.0.1", "9.9.9.9", "8.8.8.8, 198.51.100.1")));
    }

    @Test
    void whatSpringMakesOfTheHeaderDoesNotCount() {
        HttpServletRequest wrapped = new HttpServletRequestWrapper(new HttpServletRequestWrapper(request("172.18.0.2", "9.9.9.9, 198.51.100.1"))) {
            @Override
            public String getRemoteAddr() {
                return "9.9.9.9";
            }
        };
        assertEquals("198.51.100.1", visitor(new IpAddressResolver("", "framework"), wrapped));
    }

    @ParameterizedTest
    @ValueSource(strings = { "Forwarded", "X-Real-IP", "Proxy-Client-IP", "WL-Proxy-Client-IP", "HTTP_X_FORWARDED_FOR", "HTTP_CLIENT_IP", "REMOTE_ADDR" })
    void noOtherHeaderCounts(String header) {
        MockHttpServletRequest request = request("172.18.0.2");
        request.addHeader(header, "Forwarded".equals(header) ? "for=9.9.9.9" : "9.9.9.9");
        assertEquals("172.18.0.2", visitor(new IpAddressResolver("private", "framework"), request));
    }

    @ParameterizedTest
    @CsvSource({
            "2001:db8:1:2::1,      2001:db8:1:2:9::9,    true", // One connection, many addresses.
            "2001:db8:1:2::1,      2001:db8:1:3::1,      false",
            "::1,                  ::2,                  true",
            "192.168.1.5,          192.168.1.6,          false",
            "203.0.113.7,          ::ffff:203.0.113.7,   true" })
    void addressesOfOneConnectionCountAsOne(String one, String other, boolean same) {
        IpAddressResolver resolver = new IpAddressResolver("", "none");
        assertEquals(same, resolver.limitKey(request(one)).equals(resolver.limitKey(request(other))));
    }

    @Test
    void forPlacesAllNetworksOfOneLineCountAsOne() {
        IpAddressResolver resolver = new IpAddressResolver("", "none");
        assertEquals("2001:db8:1::/48", resolver.placeKey("2001:db8:1:2::1", List.of()));
        assertEquals("2001:db8:1::/48", resolver.placeKey("127.0.0.1", List.of("2001:db8:9::9, 2001:db8:1:ff::1")));
        assertEquals("203.0.113.7", resolver.placeKey("203.0.113.7", List.of("192.0.2.1")));
    }

    @Test
    void theKeyCanBeRead() {
        IpAddressResolver resolver = new IpAddressResolver("", "none");
        assertEquals("2001:db8:0:2::/64", resolver.limitKey(request("2001:db8:0:2::1")));
        assertEquals("203.0.113.7", resolver.limitKey(request("203.0.113.7")));
        assertEquals("0.0.0.0", resolver.limitKey());
        assertEquals("0.0.0.0", resolver.getUserIpAddress());
    }
}
