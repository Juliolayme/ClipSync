#!/usr/bin/env python3
"""Manual Gate 1 helper for WIN-02 / WIN-03 (outside production code).

Places harmless dummy text on the real Windows clipboard alongside
CanIncludeInClipboardHistory=0 and/or CanUploadToCloudClipboard=0 (or
ExcludeClipboardContentFromMonitorProcessing) so a tester can verify that
ClipCascade Desktop skips syncing sensitive clipboard entries.

No passwords, secrets, or tokens are stored in this script.
"""
import argparse
import struct
import sys


def main() -> int:
    if sys.platform != "win32":
        print("This manual test helper must be run on Windows.", file=sys.stderr)
        return 1

    import win32clipboard
    import win32con

    parser = argparse.ArgumentParser(
        description="Set dummy text with Windows sensitive clipboard markers (WIN-02 / WIN-03)."
    )
    parser.add_argument(
        "--marker",
        choices=("history", "cloud", "exclude", "both"),
        default="both",
        help=(
            "Marker to attach: 'history' (CanIncludeInClipboardHistory=0), "
            "'cloud' (CanUploadToCloudClipboard=0), "
            "'exclude' (ExcludeClipboardContentFromMonitorProcessing=1), "
            "or 'both' (history=0 + cloud=0)."
        ),
    )
    parser.add_argument(
        "--text",
        default="GATE1_MANUAL_SENSITIVE_DUMMY_TEXT",
        help="Harmless dummy text to place on the clipboard.",
    )
    args = parser.parse_args()

    zero_dword = struct.pack("<I", 0)
    one_dword = struct.pack("<I", 1)

    cf_history = win32clipboard.RegisterClipboardFormat("CanIncludeInClipboardHistory")
    cf_cloud = win32clipboard.RegisterClipboardFormat("CanUploadToCloudClipboard")
    cf_exclude = win32clipboard.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing")

    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, args.text)
        if args.marker in ("history", "both"):
            win32clipboard.SetClipboardData(cf_history, zero_dword)
        if args.marker in ("cloud", "both"):
            win32clipboard.SetClipboardData(cf_cloud, zero_dword)
        if args.marker == "exclude":
            win32clipboard.SetClipboardData(cf_exclude, one_dword)
    finally:
        win32clipboard.CloseClipboard()

    print(f"Clipboard set with dummy text and marker={args.marker!r}.")
    print("Verify that ClipCascade Desktop does NOT sync this text to other devices.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
