"""Compatibility fix for the aiortc version used by desktop clients."""

from functools import wraps

DTLS_1_2 = 0xFEFD


def limit_to_dtls_1_2() -> None:
    """Keep direct connections working with the OpenSSL that new installations get.

    aiortc writes each step of the handshake as one datagram. Recent OpenSSL
    also offers DTLS 1.3, and with it a first message too large for one, so no
    connection was ever made. Browsers and phones use DTLS 1.2 here as well.
    """
    from aiortc.rtcdtlstransport import RTCCertificate

    create = getattr(RTCCertificate, "_create_ssl_context", None)
    if create is None or getattr(create, "_clipcascade_limit", False):
        return

    @wraps(create)
    def limited(*args, **kwargs):
        context = create(*args, **kwargs)
        context.set_max_proto_version(DTLS_1_2)
        return context

    limited._clipcascade_limit = True
    RTCCertificate._create_ssl_context = limited
