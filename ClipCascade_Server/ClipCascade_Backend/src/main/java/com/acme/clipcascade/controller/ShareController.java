package com.acme.clipcascade.controller;

import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ResponseBody;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.ShareWebSocketHandler;
import com.acme.clipcascade.utils.IpAddressResolver;
import com.fasterxml.jackson.annotation.JsonInclude;

import jakarta.servlet.http.HttpServletRequest;

/** The public page on which two devices pair with a code, see docs/v1/SHARE.md. */
@Controller
public class ShareController {

    /** The last two only when a connection from there is refused right now, or was a moment ago. */
    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record ShareInfo(int version, boolean enabled, String stunUrl, String refuses, Integer minutes) {
    }

    private final ClipCascadeProperties clipCascadeProperties;
    private final ShareWebSocketHandler shareWebSocketHandler;
    private final IpAddressResolver ipAddressResolver;

    public ShareController(ClipCascadeProperties clipCascadeProperties, ShareWebSocketHandler shareWebSocketHandler,
            IpAddressResolver ipAddressResolver) {
        this.clipCascadeProperties = clipCascadeProperties;
        this.shareWebSocketHandler = shareWebSocketHandler;
        this.ipAddressResolver = ipAddressResolver;
    }

    /** The page itself reads what follows the # in its address. It never reaches the server. */
    @GetMapping("/share")
    public String share(Model model) {
        model.addAttribute("shareEnabled", clipCascadeProperties.isShareEnabled());
        return "share"; // share.html
    }

    @GetMapping("/share-info")
    @ResponseBody
    public ResponseEntity<ShareInfo> shareInfo(HttpServletRequest request) {
        boolean enabled = clipCascadeProperties.isShareEnabled();
        ShareWebSocketHandler.Refused refused = enabled ? shareWebSocketHandler.whyRefused(ipAddressResolver.limitKey(request)) : null;
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(new ShareInfo(
                ShareWebSocketHandler.VERSION, enabled, enabled ? clipCascadeProperties.getP2pStunUrl() : "",
                refused == null ? null : refused.reason(), refused == null ? null : refused.minutes()));
    }
}
