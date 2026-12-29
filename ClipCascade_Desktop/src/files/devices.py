"""Knowing a device again. It gets another id from the server with each connection."""


def alike(one, other):
    return (one["name"], one["kind"]) == (other["name"], other["kind"])


def is_only_one(device, devices):
    """Whether its name and kind are enough to tell it from the others."""
    return sum(alike(found, device) for found in devices) == 1


def find_again(device, devices, by_name):
    """The device as it is listed now; None while it is away. `by_name` allows for another id."""
    same = next((found for found in devices if found["id"] == device["id"]), None)
    if same is None and by_name and is_only_one(device, devices):
        same = next(found for found in devices if alike(found, device))
    return same
