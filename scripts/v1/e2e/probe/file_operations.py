"""What the end-to-end check does with the file sharing of a running app, or of a computer without a window.

`service` is the FileService of the process this runs in. The window is checked
separately; these are the calls it makes.
"""
import ipaddress
import os
import socket

NOWHERE = "10.255.255.1"  # A home network address with nobody there.
_own_addresses = None


def _state(service, request):
    return {**service.snapshot(), "limit": service.signals.relay_limit}


def _send(service, request):
    """`off`: to one of those that are off, for which the server keeps the files. `id`: to one that was in either list."""
    state = service.snapshot()
    devices = state["off"]["devices"] if request.get("off") else state["devices"]
    device = request.get("id") or next(found["id"] for found in devices if found["name"] == request["to"])
    before = {transfer["id"] for transfer in service.snapshot()["transfers"]}
    refused = service.send(device, request["paths"])
    if refused is not None:
        raise RuntimeError(f"not queued: {refused}")
    return [transfer["id"] for transfer in service.snapshot()["transfers"]
            if transfer["direction"] == "send" and transfer["id"] not in before]


def _look(service, request):
    """What the window does every ten seconds while it is open."""
    service.look()


def _cancel(service, request):
    service.cancel(request["id"])


# Links, by the names that the phone's program has for the same.

def _link(service, request):
    """For others who download these. Returns its id."""
    return _made(service.held.links.send(request["paths"], request["seconds"], request["downloads"]))


def _inbox(service, request):
    """With which others send files here. Returns its id."""
    return _made(service.held.links.create_inbox(request["seconds"], request["bytes"]))


def _made(answer):
    if answer["id"] is None:
        raise RuntimeError(f"no link: {answer['reason']}")
    return answer["id"]


def _address(service, request):
    """What the window shows and copies. None when there is nothing to show."""
    link = service.held.links.shown(request["id"])
    return link and link["text"]


def _seen(service, request):
    """The page with all links is closed."""
    links = service.held.links
    links.seen([row["id"] for row in links.snapshot()["rows"] if row["state"] not in ("ready", "deleting")])


def _receive(service, request):
    return service.set_receiving(request["enabled"])


def _direct(service, request):
    """Whether this computer can be reached. Otherwise the others get an address that leads nowhere."""
    global _own_addresses
    from files import network, transfer
    address = os.environ.get("E2E_ADDRESS")
    if address and _own_addresses is None:  # By hand, on a machine that has no private address.
        network._NEARBY.append(ipaddress.ip_network(address))
        transfer.own_addresses = lambda: [address]
    _own_addresses = _own_addresses or transfer.own_addresses
    transfer.own_addresses = _own_addresses if request["enabled"] else lambda: [NOWHERE]
    return _own_addresses()


def _wire(service, request):
    """Direct connections go through this port of the check, which can break them. None: as always."""
    from files import network
    network.socket = socket if request["port"] is None else _Through(request["port"])


class _Through:
    """The socket module, except that connecting takes the way through the check."""

    def __init__(self, port):
        self._port = port

    def __getattr__(self, name):
        return getattr(socket, name)

    def create_connection(self, address, timeout):
        connection = socket.create_connection(("127.0.0.1", self._port), timeout=timeout)
        connection.sendall("{} {}\n".format(*address).encode())
        return connection


def _believe_limit(service, request):
    """Until it connects again, this app takes another limit for the server's."""
    service.signals.relay_limit = request["limit"]


_DO = {"state": _state, "send": _send, "look": _look, "cancel": _cancel, "receive": _receive, "direct": _direct, "wire": _wire,
       "believe_limit": _believe_limit, "link": _link, "inbox": _inbox, "address": _address, "seen": _seen,
       "accept": lambda service, request: service.held.accept(request["id"]),
       "decline": lambda service, request: service.held.decline(request["id"]),
       "delete": lambda service, request: service.held.links.delete(request["id"]),
       "deleteAll": lambda service, request: service.held.links.delete_all()}


def run(service, request):
    return _DO[request["do"]](service, request)
