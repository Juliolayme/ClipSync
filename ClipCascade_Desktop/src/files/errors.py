"""Why a transfer ended. Each reason has its text under "files_end.<reason>" in i18n.py."""


class TransferError(Exception):
    """Ends the transfer. `reason` names the text for the user."""

    def __init__(self, reason, file=None):
        super().__init__(reason)
        self.reason = reason
        self.file = file  # The one it is about, when that is not the one being sent.


# A line that broke. Devices that can go on later do not end a transfer for it.
LINE_LOST = ("stalled", "gone", "connection")
# What the other device is told in a "cancel" when a transfer ends here for this reason.
CANCEL_REASONS = {"cancelled_here": "user", "space_here": "space"}
# And what its "cancel" and "decline" mean here.
CANCELLED_THERE = {"user": "cancelled_there", "space": "space_there"}
DECLINED = {
    "off": "declined_off", "busy": "declined_busy", "space": "space_there",
    "invalid": "declined_invalid", "encryption": "encryption",
}
