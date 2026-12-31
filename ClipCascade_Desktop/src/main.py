#!/usr/bin/env python3

# ClipCascade - A seamless clipboard syncing utility
# Repository: https://github.com/Sathvik-Rao/ClipCascade
#
# Author: Sathvik Rao Poladi
# License: GPL-3.0
#
# This script serves as the entry point for the ClipCascade application,
# initializing and running the core application logic.

import multiprocessing
import sys


class Main:
    def __init__(self):
        # The history window is a second process that starts by importing this
        # file. Loading the application here keeps that window quick to open.
        from core.application import Application

        Application().run()

def main():
    if sys.platform == "win32":
        from gui.theme import enable_dpi_awareness

        enable_dpi_awareness()  # Must come before the first window.
    if sys.argv[1:2] == ["--self-test-history"]:
        from history.self_test import run_self_test

        sys.exit(run_self_test(sys.argv[2]))
    if sys.argv[1:2] == ["--self-test-files"]:
        from files.self_test import run_self_test

        sys.exit(run_self_test(sys.argv[2]))
    if sys.argv[1:2] == ["--self-test-link"]:
        from link.self_test import run_self_test

        sys.exit(run_self_test(sys.argv[2]))
    if sys.argv[1:2] == ["--self-test-updates"]:
        from utils.update_self_test import run_self_test

        sys.exit(run_self_test(sys.argv[2]))
    if sys.argv[1:2] == ["--self-test-reading"]:
        from ocr.self_test import run_self_test

        sys.exit(run_self_test(sys.argv[2]))
    try:
        Main()
    except KeyboardInterrupt:
        # Application.run() performs cleanup before the interrupt reaches here.
        # A console Ctrl+C is an expected exit, not an application error.
        sys.exit(130)

if __name__ == "__main__":
    multiprocessing.freeze_support()  # In the packaged app, the history window starts here.
    main()
