"""What the end-to-end check does with the file sharing of a running app, or of a computer without a window.

`service` is the FileService of the process this runs in. The window is checked
separately; these are the calls it makes.
"""
NOWHERE = "10.255.255.1"  # A home network address with nobody there.
_own_addresses = None


def _state(service, request):
    return {**service.snapshot(), "limit": service.signals.relay_limit}


def _send(service, request):
    device = next(found["id"] for found in service.signals.devices if found["name"] == request["to"])
    before = {transfer["id"] for transfer in service.snapshot()["transfers"]}
    refused = service.send(device, request["paths"])
    if refused is not None:
        raise RuntimeError(f"not queued: {refused}")
    return [transfer["id"] for transfer in service.snapshot()["transfers"]
            if transfer["direction"] == "send" and transfer["id"] not in before]


def _cancel(service, request):
    service.cancel(request["id"])


def _receive(service, request):
    return service.set_receiving(request["enabled"])


def _direct(service, request):
    """Whether this computer can be reached. Otherwise the others get an address that leads nowhere."""
    global _own_addresses
    from files import transfer
    _own_addresses = _own_addresses or transfer.own_addresses
    transfer.own_addresses = _own_addresses if request["enabled"] else lambda: [NOWHERE]
    return _own_addresses()


def _believe_limit(service, request):
    """Until it connects again, this app takes another limit for the server's."""
    service.signals.relay_limit = request["limit"]


_DO = {"state": _state, "send": _send, "cancel": _cancel, "receive": _receive, "direct": _direct,
       "believe_limit": _believe_limit}


def run(service, request):
    return _DO[request["do"]](service, request)
