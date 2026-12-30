package com.acme.clipcascade.controller;

import java.net.InetAddress;
import java.net.UnknownHostException;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.service.DiscoveryService;
import com.acme.clipcascade.service.ServerIdentity;

import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletRequestWrapper;
import jakarta.servlet.http.HttpServletRequest;

/** Where an app asks whether this is the server it knows, before it sends anything else (docs/v1/GROUP3.md). */
@RestController
public class ServerIdentityController {

    private static final String HEADER = "X-ClipCascade-Find";

    private final DiscoveryService discoveryService;

    public ServerIdentityController(DiscoveryService discoveryService) {
        this.discoveryService = discoveryService;
    }

    @GetMapping("/server-identity")
    public ResponseEntity<ServerIdentity.Proof> identity(@RequestParam(name = "n", required = false) String nonce,
            HttpServletRequest wrapped) {
        // Spring puts what a proxy says in place of the caller and hides the header. The request below has both.
        ServletRequest below = wrapped;
        while (below instanceof ServletRequestWrapper wrapper) {
            below = wrapper.getRequest();
        }
        HttpServletRequest request = (HttpServletRequest) below;
        // The server's own end of the connection. The only thing that a false server in between cannot choose.
        String own = request.getLocalAddr();
        int port = request.getLocalPort();
        if (!"1".equals(request.getHeader(HEADER)) || request.getHeader("Sec-Fetch-Site") != null || isPassedOn(request)
                || !isHost(request, own, port)) {
            return ResponseEntity.notFound().build();
        }
        try {
            // Both are numbers, so no name is looked up.
            return discoveryService.prove(nonce, InetAddress.getByName(request.getRemoteAddr()), InetAddress.getByName(own), port,
                    request.isSecure() ? "https" : "http")
                    .map(proof -> ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(proof))
                    .orElseGet(() -> ResponseEntity.notFound().build());
        } catch (UnknownHostException e) {
            return ResponseEntity.notFound().build();
        }
    }

    /** A page in a browser can reach this server under a name of its own, but then the browser says that name. */
    private static boolean isHost(HttpServletRequest request, String own, int port) {
        List<String> hosts = Collections.list(request.getHeaders("Host"));
        return hosts.size() == 1 && (hosts.get(0).equals(own + ":" + port)
                || port == (request.isSecure() ? 443 : 80) && hosts.get(0).equals(own));
    }

    /** What comes through a proxy can come from anywhere. */
    private static boolean isPassedOn(HttpServletRequest request) {
        return request.getAttribute("org.apache.tomcat.request.forwarded") != null || Collections.list(request.getHeaderNames()).stream().map(name -> name.toLowerCase(Locale.ROOT))
                .anyMatch(name -> name.startsWith("x-forwarded") || name.equals("forwarded") || name.equals("via") || name.equals("x-real-ip"));
    }
}
