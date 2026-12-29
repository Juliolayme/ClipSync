package com.acme.clipcascade.controller;

import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ResponseBody;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.config.ShareWebSocketHandler;

/** The public page on which two devices pair with a code, see docs/v1/SHARE.md. */
@Controller
public class ShareController {

    public record ShareInfo(int version, boolean enabled, String stunUrl) {
    }

    private final ClipCascadeProperties clipCascadeProperties;

    public ShareController(ClipCascadeProperties clipCascadeProperties) {
        this.clipCascadeProperties = clipCascadeProperties;
    }

    /** The page itself reads what follows the # in its address. It never reaches the server. */
    @GetMapping("/share")
    public String share(Model model) {
        model.addAttribute("shareEnabled", clipCascadeProperties.isShareEnabled());
        return "share"; // share.html
    }

    @GetMapping("/share-info")
    @ResponseBody
    public ResponseEntity<ShareInfo> shareInfo() {
        boolean enabled = clipCascadeProperties.isShareEnabled();
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(new ShareInfo(
                ShareWebSocketHandler.VERSION, enabled, enabled ? clipCascadeProperties.getP2pStunUrl() : ""));
    }
}
