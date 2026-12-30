"""Which parts of a web address are only there to follow people.

The same lists as docs/v1/link_cleaner.json, which the Android app uses too. A test compares them;
here they are Python, so that every kind of package carries them by itself.
"""

EVERYWHERE = (
    "utm_*", "fbclid", "gclid", "gclsrc", "dclid", "gbraid", "wbraid", "msclkid", "twclid", "ttclid", "yclid",
    "igshid", "mc_cid", "mc_eid", "_hsenc", "_hsmi", "vero_id", "oly_anon_id", "oly_enc_id",
)
SITES = {
    "youtube.com": ("si", "feature", "pp"),
    "youtu.be": ("si", "feature"),
    "instagram.com": ("igsh",),
    "open.spotify.com": ("si",),
    "tiktok.com": ("_t", "_r", "is_from_webapp", "sender_device", "web_id"),
    "x.com": ("s", "t"),
    "twitter.com": ("s", "t"),
    "facebook.com": ("mibextid", "rdid", "share_url", "__cft__*", "__tn__"),
    "shopee.vn": ("sp_atk", "xptdk"),
    "lazada.vn": ("spm", "scm", "clickTrackInfo"),
}
# A link with one of these may be signed, or be somebody's key: it stays exactly as it is.
LEAVE_ALONE = (
    "sig", "signature", "sign", "token", "access_token", "auth", "key", "code", "state", "hash", "hmac",
    "checksum", "jwt", "id_token", "oauth_*", "vnp_*", "expires", "policy", "x-amz-*", "x-goog-*", "se", "sv",
)
