"""Looks for servers in the networks this computer is in. See docs/v1/GROUP3.md, "The question"."""
import base64
import ipaddress
import json
import logging
import os
import re
import selectors
import socket
import time
from typing import NamedTuple

from files.network import own_addresses

PORT = 8765
ASK_AT_SEC = (0, 0.5, 1.2)
LISTEN_SEC = 2
MAX_NETWORKS = 8
MAX_ANSWERS = 32
MAX_NAME = 40
_QUESTION_BYTES = 256
_MAX_ANSWER_BYTES = 1024
_HOME = [ipaddress.ip_network(text) for text in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
_ID = re.compile("[A-Za-z0-9_-]{43}")
# A name is somebody's own word. These could hide a part of it or turn it around.
_NOT_SHOWN = re.compile("[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff\ud800-\udfff]")
_EVERYBODY = "255.255.255.255"


class Answer(NamedTuple):
    name: str
    id: str
    url: str


def is_home_address(text):
    """Whether this is an IPv4 address that only exists inside homes and offices."""
    try:
        address = ipaddress.IPv4Address(text)
    except ValueError:
        return False
    return any(address in network for network in _HOME)


def home_networks():
    """This computer's own addresses at home with their networks, as IPv4Interface. Also those of a VPN or of
    virtual machines: nobody answers there, and asking costs nothing."""
    try:
        import ifaddr  # Comes with aiortc, like in files/network.py.

        found = [(ip.ip, ip.network_prefix) for adapter in ifaddr.get_adapters() for ip in adapter.ips if ip.is_IPv4]
    except (ImportError, OSError) as error:
        logging.warning("Could not list the networks (%s)", type(error).__name__)
        found = [(address, 24) for address in own_addresses() if ":" not in address]
    usable = {ipaddress.ip_interface(f"{address}/{prefix}") for address, prefix in found
              if 8 <= prefix <= 30 and is_home_address(address)}
    # The network that leads outside first. It is the one people mean.
    order = {address: place for place, address in enumerate(own_addresses())}
    return sorted(usable, key=lambda own: (order.get(str(own.ip), len(order)), own))[:MAX_NETWORKS]


def new_nonce():
    return base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode()


def question(nonce):
    text = json.dumps({"q": "clipcascade", "v": 1, "n": nonce, "pad": ""}, separators=(",", ":"))
    return text.replace('"pad":"', '"pad":"' + "." * (_QUESTION_BYTES - len(text))).encode()


def read_answer(data, nonce):
    """The answer without its sender as (name, id, port, https), or None for anything else."""
    try:
        said = json.loads(data)
        if (said["a"], said["n"]) != ("clipcascade", nonce) or type(said["v"]) is not int or said["v"] != 1:
            return None
        name, server_id, port, https = said["name"], said["id"], said["port"], said["https"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if (type(name) is not str or type(server_id) is not str or not _ID.fullmatch(server_id)
            or type(port) is not int or not 1 <= port <= 65535 or type(https) is not bool):
        return None
    return _NOT_SHOWN.sub("", name).strip()[:MAX_NAME].strip(), server_id, port, https


def _open(own):
    line = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        line.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        line.bind((str(own.ip), 0))  # So that the question leaves through this network, and the answers come back here.
        line.setblocking(False)
    except OSError:
        line.close()
        raise
    return line


def look_around(networks=None, port=PORT):
    """Yields every new answer as it comes, for about two seconds. Never raises: finding nothing is normal."""
    nonce, seen, taken = new_nonce(), set(), 0
    asked = question(nonce)
    networks = home_networks() if networks is None else networks
    lines = {}
    with selectors.DefaultSelector() as selector:
        try:
            for own in networks:
                try:
                    lines[own] = _open(own)
                except OSError as error:
                    logging.debug("One network cannot be asked (%s)", type(error).__name__)
                else:
                    selector.register(lines[own], selectors.EVENT_READ, own)
            if not lines:
                return
            started, waves = time.monotonic(), list(ASK_AT_SEC)
            while (now := time.monotonic() - started) < LISTEN_SEC:
                if waves and now >= waves[0]:
                    waves.pop(0)
                    for own, line in lines.items():
                        for target in (str(own.network.broadcast_address), _EVERYBODY):
                            try:
                                line.sendto(asked, (target, port))
                            except OSError:
                                pass  # That network does not take it, or has just gone.
                until = min(waves[0] if waves else LISTEN_SEC, LISTEN_SEC)
                for key, _ in selector.select(max(0.001, until - now)):
                    try:
                        data, (sender, _) = key.fileobj.recvfrom(_MAX_ANSWER_BYTES + 1)
                    except OSError:
                        continue  # Windows says here that nobody listens somewhere.
                    if not is_home_address(sender) or ipaddress.ip_address(sender) not in key.data.network:
                        continue
                    if len(data) > _MAX_ANSWER_BYTES or (answer := read_answer(data, nonce)) is None:
                        continue
                    name, server_id, server_port, https = answer
                    found = Answer(name, server_id, f"{'https' if https else 'http'}://{sender}:{server_port}")
                    if found in seen:
                        continue
                    seen.add(found)
                    taken += 1
                    yield found
                    if taken >= MAX_ANSWERS:
                        return
        finally:
            for line in lines.values():
                line.close()
