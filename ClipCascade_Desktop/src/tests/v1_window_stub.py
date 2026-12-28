"""Stands in for the history window: a second process that records what it is told."""


def run(connection, options):
    connection.send({"op": "list", "seq": 1})
    answer = connection.recv()
    connection.send({"op": "copy", "seq": 2, "id": answer["value"]["items"][0]["id"]})
    connection.recv()
    while True:
        message = connection.recv()
        if message.get("event") == "focus":
            connection.send({"op": "pin", "seq": 3, "id": answer["value"]["items"][0]["id"], "pinned": True})
        elif message.get("event") == "close":
            return
