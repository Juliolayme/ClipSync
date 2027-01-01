"""All text the desktop windows, tray menu and notifications show, in English and Vietnamese.

Use t("key", name=value). For counts, tn("key", n) picks "key.one" or "key.other".
The terminal interface stays in English. Log lines are never translated.
"""
import logging
import os
import re
import sys

LANGUAGES = {"en": "English", "vi": "Tiếng Việt"}
AUTO = "auto"

STRINGS = {
    "en": {
        # Shared
        "ok": "OK",
        "cancel": "Cancel",
        "close": "Close",
        "error": "Something went wrong",
        "warning": "Please check",
        "info": "Information",
        "success": "Done",
        "dont_show_again": "Don't show this again",
        "preferences_not_saved": "Your settings could not be saved. Please try again.",
        "language": "Language",
        "language_auto": "Same as this computer",

        # Starting and signing in (core/application.py)
        "init_failed": "ClipCascade could not start.\n\nDetails: {error}",
        "already_running": "ClipCascade is already running. Look for its icon in the taskbar or menu bar.",
        "folder_not_created": "ClipCascade could not create its folder '{path}'.\n\nDetails: {error}",
        "saved_login_unavailable": (
            "ClipCascade is not connected because your saved sign-in could not be opened."
        ),
        "saved_login_detail": "Details: {detail}",
        "saved_login_retry_keyring": (
            "Try again may show a request from your computer to unlock or allow access. "
            "You can also sign in with your password."
        ),
        "saved_login_retry_file": (
            "Check the DATA file, then try again. You can also sign in with your password."
        ),
        "retry": "Try again",
        "sign_in": "Sign in",
        "exit": "Quit",
        "login_signed_out": (
            "This computer was signed out, perhaps on another device or because the password changed. Your clipboard "
            "history is still here. Sign in to go on syncing."
        ),
        "sign_in_success": (
            "You are signed in. ClipCascade now runs quietly in the taskbar or menu bar. "
            "Copy on one device, then paste on another."
        ),
        "login_not_saved": (
            "You are connected, but your sign-in could not be saved, so you may have to sign in again next time. "
            "What was saved before has not changed."
        ),
        "login_not_saved_keyring": (
            "Check that your computer's password store is on, unlocked, and allows ClipCascade."
        ),
        "login_not_saved_file": "Check that ClipCascade is allowed to write to its own folder.",
        "login_storage_question": (
            "You are connected, but this computer's password store could not be used, "
            "so your sign-in is not saved.\n\n"
            "Check that the store is on, unlocked and allows ClipCascade, then try again. "
            "Without saving, you sign in again next time.\n\n"
            "You can also keep it in a file in the ClipCascade folder. That file is not encrypted: "
            "a program you run on this computer could read it and use your account."
        ),
        "do_not_save": "Don't save",
        "save_in_file": "Save in a file",
        "login_moved": (
            "Your saved sign-in used to be in an unencrypted file in the ClipCascade folder. "
            "It is now in this computer's password store. You do not need to do anything.\n\n"
            "To change this, sign out and open Advanced settings in the sign-in window."
        ),
        "login_stays_refused": (
            "ClipCascade could not move your saved sign-in to this computer's password store. "
            "It stays in an unencrypted file in the ClipCascade folder and keeps working. "
            "ClipCascade will not ask again.\n\n"
            "To move it later, sign out, then turn on the password store under Advanced settings in the sign-in window."
        ),
        "login_stays_unavailable": (
            "This computer has no password store that ClipCascade can use now, "
            "so your saved sign-in stays in an unencrypted file in the ClipCascade folder. "
            "It keeps working. ClipCascade moves it by itself once a password store is available."
        ),
        "unexpected_error": (
            "ClipCascade ran into a problem and has to close. Open it again to continue.\n\n"
            "Details: {error}\nMore is written in the log file in the ClipCascade folder."
        ),

        # Sign-in errors
        "login_error.bad_credentials": "Wrong username or password. Check both, then try again.",
        "login_error.repeated_failures": (
            "Sign-in has failed {count} times. After many tries the server can block sign-in for a few minutes, "
            "even with the right password. Wait a few minutes, then try again, "
            "or ask the person who runs the server to check your account."
        ),
        "login_error.locked": (
            "Too many wrong tries. Try again in {minutes} min. Until then even the right password is refused."
        ),
        "login_error.too_many_attempts": "Too many tries. Wait a few minutes, then try again.",
        "login_error.invalid_address": (
            "This server address is not valid. It should look like https://clip.example.com "
            "or http://192.168.1.50:8080."
        ),
        "login_error.host_not_found": (
            "No server was found at this address. Check the spelling, and check that this computer is online."
        ),
        "login_error.offline": "This computer is not connected to a network. Check the Wi-Fi or cable, then try again.",
        "login_error.refused": (
            "The computer at this address answered, but ClipCascade is not running there. "
            "Check the number after the colon (the port), and that the server is turned on."
        ),
        "login_error.timeout": (
            "The server did not answer in time. Check the address, and that the server is turned on "
            "and on the same network or reachable from the internet."
        ),
        "login_error.unreachable": (
            "Could not reach the server. Check the address, your network, and that the server is turned on."
        ),
        "login_error.certificate": (
            "The security certificate of this server could not be verified, so your password was not sent. "
            "Check the address and the date and time on this computer. If the server uses its own certificate, "
            "choose the certificate file in Advanced settings."
        ),
        "login_error.no_tls": (
            "This server does not use a secure connection at this address. "
            "Check the port, or start the address with http:// instead of https://."
        ),
        "login_error.tls_required": (
            "This server needs a secure connection. Start the address with https:// instead of http://."
        ),
        "login_error.ca_file": (
            "The certificate file chosen in Advanced settings could not be used. Choose another file, or clear it."
        ),
        "login_error.not_clipcascade": (
            "There is a website at this address, but it is not a ClipCascade server. "
            "Check the address with the person who runs the server."
        ),
        "login_error.moved": (
            "This address leads to another one: {address}. Your password was not sent. "
            "If that is your server, press Sign in to use it. If you are not sure, "
            "ask the person who runs the server."
        ),
        "login_error.server_error": (
            "The server has a problem right now (code {status}). Try again later, "
            "or tell the person who runs the server."
        ),
        "login_error.unknown": "Could not sign in. Check the server address and your network, then try again.",
        "login_error.other_server": (
            "This is not the server you used at this address before. Your password was not sent. "
            "If you have just set up your server anew or changed its settings, sign in once more. If not, choose your server from the list."
        ),
        "login_error.sync_failed": (
            "Your username and password are right, but syncing could not start. "
            "If the server is behind another web server, it must also allow WebSocket connections."
        ),

        # Login window (gui/login.py)
        "app_tagline": "Copy on one device, paste on another.",
        "server_address": "Server address",
        "username": "Username",
        "password": "Password",
        "show": "Show",
        "hide": "Hide",
        "status_not_signed_in": "Not signed in",
        "status_signing_in": "Signing in…",
        "status_sign_in_failed": "Could not sign in",
        "advanced_show": "Advanced settings",
        "advanced_back": "Back to sign-in",
        "group_security": "Security",
        "group_sharing": "Clipboard sharing",
        "group_history": "Clipboard history",
        "group_notifications": "Notifications",
        "group_general": "General",
        "enable_encryption": "Encrypt what I copy (recommended)",
        "hash_rounds": "Key strength (rounds)",
        "salt": "Extra encryption text",
        "save_password": "Remember my password on this computer (only when encryption is off)",
        "use_keyring": "Keep my sign-in in this computer's password store",
        "ca_bundle": "Server certificate file",
        "size_limit": "Largest item to sync",
        "no_limit": "No limit",
        "send_clipboard": "Send what I copy to my other devices",
        "receive_clipboard": "Receive what I copy on my other devices",
        "send_images": "Send images",
        "send_files": "Send files",
        "download_folder": "Save received files to",
        "browse": "Choose…",
        "clear": "Clear",
        "history_enabled": "Keep a history of what I copy on this computer",
        "notify_connection": "When the connection is lost or restored",
        "notify_update": "Tell me when a new version is out",
        "notify_received": "When something is received from another device",
        "notify_download": "When received files are saved",
        "choose_download_folder": "Choose a folder for received files",
        "choose_ca_file": "Choose the server certificate file",
        "pem_files": "PEM certificates",
        "crt_files": "CRT certificates",
        "all_files": "All files",
        "picker_failed": "The file window could not be opened. You can type the path instead.\n\nDetails: {error}",
        "storage_choice_not_saved": (
            "This choice could not be saved. What was saved before has not changed. "
            "Check that ClipCascade is allowed to write to its own folder."
        ),
        "server_missing": "Enter the server address.",
        "username_missing": "Enter your username.",
        "password_missing": "Enter your password.",
        "invalid_rounds": "Key strength must be a whole number greater than 0.",
        "invalid_download_folder": "The folder for received files does not exist. Choose another one, or clear it.",
        "invalid_ca_file": "The server certificate file does not exist. Choose another one, or clear it.",
        "limit_number": "Enter a number greater than 0, or leave this blank for no limit.",
        "limit_range": "Choose a size between 1 byte and 8 PiB.",
        "limit_minimum": "The size must be at least 1 byte.",
        "limit_invalid": "This size is not valid.",

        # Servers found in the network
        "found_title": "Found in this network",
        "found_use": "Use",
        "found_known": "{address} · you used it before",
        "found_here": "{address} · this computer",
        "found_filled": "{address} · already filled in",
        "found_unnamed": "A server",
        "found_advice": (
            "Use this only in your own network. The address has to be one of those in the server's window."
        ),

        # Login window help
        "help_server": (
            "The address of your ClipCascade server. Ask the person who runs it if you do not know.\n\n"
            "Examples:\nhttps://clip.example.com\nhttp://192.168.1.50:8080"
        ),
        "help_username": "Use the same account on all devices that should share what you copy.",
        "help_password": (
            "The password of your ClipCascade account. With encryption on, it also protects what you copy, "
            "so use the same password on every device.\n\n"
            "After changing the password, sign in again on each device."
        ),
        "help_encryption": (
            "What you copy is encrypted on this computer before it is sent. "
            "All your devices need the same choice here, and the same password."
        ),
        "help_hash_rounds": (
            "Higher values make your password harder to guess, but signing in takes longer.\n\n"
            "Keep 664937 unless you need another value. It must be the same on every device."
        ),
        "help_salt": (
            "Optional. Extra text mixed into the encryption key.\n\n"
            "It must be exactly the same on every device, or they cannot read each other's items."
        ),
        "help_save_password": (
            "Signs you in automatically, unless this computer was signed out on another device. Works only when "
            "encryption is off. "
            "Do not use it on a shared computer."
        ),
        "help_keyring": (
            "Keeps your saved sign-in in Windows Credential Manager, macOS Keychain or the Linux keyring "
            "(recommended).\n\n"
            "If you turn this off, your sign-in is kept in a file in the ClipCascade folder that is not encrypted: "
            "any program you run could read it. "
            "Turning it off takes effect the next time you sign in with your password.\n\n"
            "Your computer may ask you to unlock the store or allow access."
        ),
        "help_ca_bundle": (
            "Only for servers that use their own certificate. Choose the certificate file (PEM) you were given.\n\n"
            "Leave this blank for normal servers."
        ),
        "help_size_limit": (
            "Larger items are neither sent nor received on this computer. The server can have its own limit.\n\n"
            "1 KiB is 1024 bytes, 1 MiB is 1024 KiB."
        ),
        "help_send": "Turn this off to only receive.",
        "help_receive": "Turn this off to only send.",
        "help_images": (
            "Turning this off also keeps images you copy here out of the history. "
            "Images from other devices are still received."
        ),
        "help_files": "Turning this off does not stop files from other devices.",
        "help_download_folder": (
            "Leave this blank to choose a folder each time. "
            "Files sent with “Send files…” then go to ClipCascade inside your downloads."
        ),
        "help_history": (
            "The history stays on this computer and is encrypted. Up to 1,000 items are kept for 30 days. "
            "Pinned items are not removed automatically, and your other devices get them too. What you copy is also kept while sync is stopped.\n\n"
            "A password is left out only if your password manager marks it as private. "
            "Any other password you copy is kept like normal text."
        ),
        "help_notify_received": "Shows a preview, which can also appear on your lock screen.",
        "help_notify_update": (
            "When it starts and once a day, the app looks on GitHub for a newer version. "
            "Your name and account are not sent."
        ),

        # Why the Share page cannot be opened (gui/share_window.py)
        "share_window_title": "Share with someone else",
        "share_check": "Check again",
        "share_title.checking": "Asking the server…",
        "share_text.checking": "In a moment you will see whether this server offers Share.",
        "share_title.off": "Share is switched off on this server",
        "share_text.off": (
            "Your own devices still sync as usual.\n\n"
            "If the server is your computer at home: close the server's window, then double-click start-server.bat in the folder “May chu”. "
            "It switches Share on.\n\n"
            "If someone else runs the server: ask them to set CC_SHARE_ENABLED=true and to start the server again."
        ),
        "share_title.older": "This server does not have Share yet",
        "share_text.older": (
            "Share needs a server of version 3.11.0 or newer. Your own devices still sync as usual.\n\n"
            "If the server is your computer at home: install the server from the newest kit, as its guide says.\n\n"
            "If someone else runs the server: ask them to update it and to set CC_SHARE_ENABLED=true."
        ),
        "share_title.newer": "This app is too old for Share here",
        "share_text.newer": "The server has a newer Share than this app knows. Install the newest ClipCascade on this computer, then try again.",
        "share_title.no_browser": "No browser opened",
        "share_text.no_browser": "Open this page in your browser yourself: {url}",
        "share_title.unknown": "The server has not answered",
        "share_text.unknown": "So it is not known yet whether it offers Share. Check that the server is running and that this computer is online, then try again.",

        # A newer version (gui/update_window.py)
        "update_window_title": "New version",
        "update_title.idle": "ClipCascade versions",
        "update_text.idle": "Version {current}",
        "update_title.checking": "Checking…",
        "update_text.checking": "Version {current}",
        "update_title.latest": "You have the latest version",
        "update_text.latest": "Version {current}",
        "update_title.failed": "Could not check",
        "update_text.failed": "You have version {current}. Check your internet connection, then try again.",
        "update_title.new": "ClipCascade {latest} is out",
        "update_text.new": (
            "You have version {current}. The app does not install anything itself: "
            "download the new version from its page and install it when it suits you."
        ),
        "update_notes_title": "What is new",
        "update_open": "Open download page",
        "update_later": "Later",
        "update_skip": "Skip this version",
        "update_check": "Check now",
        "update_see": "See",
        "update_notice_title": "A new version is out",
        "update_notice": "ClipCascade {latest} is out. Open the tray menu to see it.",

        # Tray menu (gui/tray.py)
        "tray_history": "Clipboard history…",
        "tray_status": "Sync: {status}",
        "status_connected": "Connected",
        "status_reconnecting": "Reconnecting…",
        "status_stopping": "Stopping…",
        "status_stopped": "Stopped",
        "status_disconnected": "Not connected",
        "status_sign_in_needed": "Sign in again",
        "tray_start_sync": "Start sync",
        "tray_stop_sync": "Stop sync",
        "tray_stopping": "Stopping… ({seconds} s)",
        "tray_download.one": "Save received file…",
        "tray_download.other": "Save {count} received files…",
        "tray_sync_pins": "Sync pinned items",
        "tray_language": "Language",
        "tray_logs": "Open log file",
        "tray_folder": "Open ClipCascade folder",
        "tray_help_menu": "Help",
        "tray_help": "Guide",
        "tray_homepage": "My server's web page",
        "tray_github": "GitHub",
        "tray_donate": "Donate",
        "tray_version": "Version {version}",
        "tray_version_latest": "Version {version} (latest)",
        "tray_update": "New version {latest}…",
        "tray_check_update": "Check for a new version…",
        "tray_logout": "Sign out and quit",
        "tray_quit": "Quit",
        "tray_logout_failed": "Signing out did not finish. Details: {error}",
        "browser_failed": "The browser could not be opened. The address is: {url}",
        "log_open_failed": "The log file could not be opened: {path}",
        "log_missing": "There is no log file yet: {path}",
        "folder_open_failed": "The ClipCascade folder could not be opened: {path}",
        "stats_peers.one": "{count} device connected",
        "stats_peers.other": "{count} devices connected",
        "stats_signaling": "finding devices…",
        "stats_sending": "sending {progress}",
        "stats_receiving": "receiving {progress}",
        "loading_image": "Preparing image…",
        "loading_files": "Preparing files…",

        # Saving received files
        "choose_save_folder.one": "Choose where to save the file",
        "choose_save_folder.other": "Choose where to save the files",
        "saving_progress.one": "Saving {saved} of {count} file…",
        "saving_progress.other": "Saving {saved} of {count} files…",
        "saved_to.one": "Saved {count} file to {folder}",
        "saved_to.other": "Saved {count} files to {folder}",
        "save_failed_partial": "Not all files were saved ({saved} of {count}). {error}",
        "save_failed": "The files could not be saved. {error}",
        "saving_to_app_folder": "The files are being saved to '{folder}'.",

        # Notifications
        "notify_text_received": "Text received",
        "notify_image_received": "Image received",
        "notify_files_received": "Files received",
        "notify_image_message": "Ready to paste ({width} × {height})",
        "notify_empty_text": "An empty text was received",
        "notify_files_message.one": "{count} file ready to save: {names}",
        "notify_files_message.other": "{count} files ready to save: {names}",
        "notify_more_files": "and {count} more",
        "notify_connection_lost": "Connection lost",
        "notify_connection_lost_message": "Check your network. ClipCascade keeps trying to reconnect.",
        "notify_server_moved": "Your server was found again",
        "notify_server_moved_message": "It has a new address: {server}. You do not need to do anything.",
        "notify_server_stranger": "Your server is not at its address",
        "notify_server_stranger_message": "Another device answers at {server}. ClipCascade sends it nothing and keeps looking. "
                                          "If you set up your server anew or changed its settings, choose “{menu}” and sign in again.",
        "notify_sign_in_needed": "This computer is signed out",
        "notify_sign_in_needed_message": "Perhaps you did it on another device, or changed the password. Your history is "
                                         "still here. Choose “{menu}” in the tray menu.",
        "notify_unreadable": "Could not read what another device sent",
        "notify_encryption_differs": (
            "Encryption is on for one device and off for another. Sign out on each device, open Advanced settings "
            "when signing in and choose the same everywhere."
        ),
        "notify_key_differs": (
            "Use the same password on all devices. Sign out and in again on each, and check that key strength and "
            "extra encryption text are the same in Advanced settings."
        ),
        "notify_too_large": "Not sent",
        "notify_too_large_message": "What you just copied is larger than {limit}, the most that can be sent at once.",
        "notify_connection_restored": "Connected again",
        "notify_connection_restored_message": "Copying and pasting between your devices works again.",
        "notify_download_done": "Files saved",
        "notify_download_failed": "Files not saved",
        "notify_download_folder": "Saving files",
        "notify_skipped_title": "Files skipped",
        "notify_skipped_sending.one": "Skipped {count} unsafe file while sending.",
        "notify_skipped_sending.other": "Skipped {count} unsafe files while sending.",
        "notify_skipped_receiving.one": "Skipped {count} unsafe file while receiving.",
        "notify_skipped_receiving.other": "Skipped {count} unsafe files while receiving.",

        # History window (gui/history_window.py)
        "history_title": "Clipboard history",
        "history_search": "Search",
        "history_keep": "Keep history",
        "history_pin": "Pin",
        "history_unpin": "Unpin",
        "history_pin_too_large": "Pinned on this computer only. It is too large for your other devices.",
        "history_pin_too_many": "Pinned on this computer only. Your devices share up to 1,000 pinned items.",
        "history_delete": "Delete",
        "history_clear_all": "Clear all",
        "history_pinned": "Pinned",
        "history_from_local": "From this device",
        "history_from_remote": "From another device",
        "history_image": "Image, {width} × {height}",
        "history_hint": "Enter to copy, Delete to remove, Esc to close",
        "history_count.one": "{count} item",
        "history_count.other": "{count} items",
        "history_copied": "Copied. Paste it where you need it.",
        "history_copy_failed": "This item could not be copied. Try again.",
        "history_empty_title": "Nothing here yet",
        "history_empty_text": "Copy some text or an image as usual and it will appear here.",
        "history_off_title": "History is off",
        "history_off_text": "Turn on “Keep history” and what you copy will appear here.",
        "history_no_match_title": "Nothing found",
        "history_no_match_text": "Try fewer or different words. You can type without accents.",
        "history_memory_only": (
            "The history cannot be saved on this computer right now, so new items are only kept until you quit."
        ),
        "history_clear_title": "Clear all history?",
        "history_clear_text": (
            "All items on this computer are deleted, pinned ones too. Your other devices keep theirs. This can't be undone."
        ),
        "history_clear_failed": "Some saved items could not be deleted. Close other programs, then try again.",
        "history_off_confirm_title": "Delete the old items too?",
        "history_off_confirm_text": (
            "New copies will no longer be kept. You can delete what is already in the list, or leave it there."
        ),
        "history_off_delete": "Delete them",
        "history_off_keep": "Leave them",
        "time_now": "just now",
        "time_minutes.one": "{count} minute ago",
        "time_minutes.other": "{count} minutes ago",
        "time_hours.one": "{count} hour ago",
        "time_hours.other": "{count} hours ago",
        "time_yesterday": "yesterday",
        "time_days.one": "{count} day ago",
        "time_days.other": "{count} days ago",

        # Sending files between devices (gui/files_window.py, files/present.py)
        "tray_files": "Send files…",
        "tray_files_sending": "Sending files to {device}",
        "tray_files_receiving": "Receiving files from {device}",
        "tray_files_paused_sending": "Waiting for the network to send to {device}",
        "tray_files_paused_receiving": "Waiting for the network to receive from {device}",
        "files_title": "Send files",
        "files_to": "Send to",
        "files_connecting_title": "Connecting to the server…",
        "files_connecting_text": "If this takes long, check the network on this computer.",
        "files_no_devices_title": "No other device yet",
        "files_no_devices_text": (
            "Open the newest ClipCascade on your phone or your other computer and sign in with the same account. "
            "It then appears here by itself."
        ),
        "files_needs_update_title": "The server needs an update",
        "files_needs_update_text": (
            "This server cannot send files between devices yet. Ask the person who runs it to update ClipCascade "
            "there. Copying and pasting works as before."
        ),
        "files_sign_in_title": "Sign in again",
        "files_sign_in_text": (
            "This computer is signed out, so it cannot send files. Choose “{menu}” in the tray menu."
        ),
        "files_choose": "Choose files…",
        "files_choose_title": "Choose files to send",
        "files_choose_folder": "Choose a folder…",
        "files_choose_folder_title": "Choose a folder to send",
        "files_picker_failed": "The file window could not be opened. Try again.\n\nDetails: {error}",
        "files_chosen.one": "{number} file, {size}",
        "files_chosen.other": "{number} files, {size}",
        "files_none_chosen": "No files chosen yet",
        "files_counting": "Counting the files…",
        "files_count.one": "{number} file",
        "files_count.other": "{number} files",
        "files_skipped.one": "{number} item was left out because it is a link or can't be read.",
        "files_skipped.other": "{number} items were left out because they are links or can't be read.",
        "files_send": "Send",
        "files_transfers": "Sent and received",
        "files_no_transfers": "Files you send and receive appear here.",
        "files_clear": "Clear finished",
        "files_open_folder": "Open folder",
        "files_folder_failed": "The folder could not be opened. It may have been moved or deleted.",
        "files_receive": "Receive files from your devices",
        "files_this_device": "This device: {name}",
        "files_rename": "Rename",
        "files_rename_title": "Name of this device",
        "files_rename_text": "Your other devices show this name when they send files here.",
        "files_name_more": "{name} and {count} more",
        "files_folder_more.one": "{name} and {count} more folder",
        "files_folder_more.other": "{name} and {count} more folders",
        "files_send_to": "To {device}",
        "files_receive_from": "From {device}",
        "files_state.waiting": "waiting for its turn",
        "files_state.asking": "waiting for an answer…",
        "files_state.connecting": "connecting…",
        "files_state.counting": "counting the files…",
        "files_state.moving": "{done} of {total}",
        "files_state.paused": "waiting for the network, will go on by itself",
        "files_state_count": "{finished} / {count} files",
        "files_waits": "for up to {left}",
        "files_seconds.one": "{count} second",
        "files_seconds.other": "{count} seconds",
        "files_minutes.one": "{count} minute",
        "files_minutes.other": "{count} minutes",
        "files_rate": "{size}/s",
        "files_left_seconds": "{count} s left",
        "files_left_minutes": "{count} min left",
        "files_left_hours": "{hours} h {minutes} min left",
        "files_end.sent": "Sent to {device}",
        "files_end.saved": "From {device}. Saved in {folder}",
        "files_end.cancelled_here": "Cancelled",
        "files_end.cancelled_there": "Cancelled on {device}",
        "files_end.failed_there": "{device} had to stop. See what it says there, then send again.",
        "files_end.connection": "The connection was lost. Check the network on both devices, then send again.",
        "files_end.stalled": (
            "Nothing moved for 30 seconds. Check the network and that both devices are awake, then send again."
        ),
        "files_end.no_answer": "{device} did not answer. Open ClipCascade there, then send again.",
        "files_end.signed_out": "This computer was signed out, so the transfer stopped. Sign in again, then try again.",
        "files_end.signed_out_there": "{device} was signed out, so the transfer stopped.",
        "files_end.gone": "{device} is no longer connected. Open ClipCascade there, then send again.",
        "files_end.unreachable": (
            "The two devices could not reach each other. Put them on the same Wi-Fi, then send again."
        ),
        "files_end.unreachable_limit": (
            "The two devices could not reach each other, and the server passes on {limit} at most. "
            "Put them on the same Wi-Fi, then send again."
        ),
        "files_end.too_large": (
            "The server passes on {limit} at most. Put both devices on the same Wi-Fi, then send again."
        ),
        "files_end.used_up": (
            "The server has passed on as much as it may for today or this month. "
            "Put both devices on the same Wi-Fi, then send again."
        ),
        "files_end.declined_off": "{device} does not take files. Turn on receiving files there, then send again.",
        "files_end.declined_busy": "{device} is still receiving other files. Send again when it is done.",
        "files_end.declined_invalid": (
            "{device} did not take these files. Rename files with unusual names, or update ClipCascade on both "
            "devices, then send again."
        ),
        "files_end.space_there": "{device} does not have enough free space. Make room there, then send again.",
        "files_end.space_here": "This computer does not have enough free space. Make room, then send again.",
        "files_end.folder": "The files could not be saved in {folder}. Check that this folder allows new files.",
        "files_end.encryption": (
            "The password or the encryption setting differs between the two devices. Sign in again on both with the "
            "same password and the same choice in Advanced settings."
        ),
        "files_end.changed": "“{file}” changed while it was being sent. Send it again.",
        "files_end.unreadable": (
            "“{file}” could not be opened. Check that it is still there and not in use, then send again."
        ),
        "files_end.damaged": "The files did not arrive intact, so they were not kept. Send them again.",
        "files_end.waited": (
            "The network did not come back within 10 minutes. Check it on both devices, then send again."
        ),
        "files_end.forgotten": (
            "ClipCascade was restarted on {device}, so this could not go on. Send it again from the start."
        ),
        "files_end.empty": "There are no files in this folder.",
        "files_end.too_many": (
            "There are too many files in there to send at once, or their names are very long. The most is 20,000 files. "
            "Pack the folder into a zip file and send that."
        ),
        "files_end.too_deep": (
            "Folders in there go too deep inside each other, or have very long names. "
            "Pack everything into a zip file and send that."
        ),
        "files_end.folders_there": (
            "{device} can't take folders yet. Update ClipCascade there, or pack the folder into a zip file and send that."
        ),
        "files_end.folders_server": (
            "The server can't pass on folders yet. Ask whoever runs it to update ClipCascade, "
            "or pack the folder into a zip file and send that."
        ),
        "files_some_sent.one": "{number} file was sent before that.",
        "files_some_sent.other": "{number} files were sent before that.",
        "files_some_saved.one": "{number} file was saved before that.",
        "files_some_saved.other": "{number} files were saved before that.",
        # What the server keeps for a device that is off (docs/v1/HELD.md, section 7)
        "files_off": "Off now",
        "files_off_all": "Show everything that is off ({count})",
        "files_off_held": "Off now. The server keeps the files for up to 24 hours",
        "files_off_how": (
            "Files are encrypted on this device. The server cannot read them and deletes them as soon as "
            "{device} has them."
        ),
        "files_held_sending": "Sending to the server",
        "files_held_waits": "Waiting for {device} to come on. {hours} h left.",
        "files_held_waits_on": "Waiting for {device} to receive it. {hours} h left.",
        "files_held_title": "The server has the files",
        "files_held_while_off": "Sent while this device was off",
        "files_held_cancel": "Cancel sending",
        "files_held_unnamed": "Files sent earlier",
        "files_held_other_device": "The other device",
        "files_state.cancelling": "cancelling…",
        "files_state.held_back": "waiting, because sync or receiving files is paused",
        "files_end.held_saved": "{device} has received it.",
        "files_end.held_expired": (
            "{device} did not receive the files within 24 hours, so the server deleted them. Send them "
            "again."
        ),
        "files_end.held_signed_out": "{device} was signed out, so it could not get these files.",
        "files_end.held_unreadable": (
            "{device} uses a different key and could not open the files. Sign out and in again "
            "there."
        ),
        "files_end.held_damaged": "The files were damaged on the way. Send them again.",
        "files_end.held_full": (
            "The server already keeps {used} of your {limit}. Cancel files that wait, or links, and try "
            "again."
        ),
        "files_end.held_too_large": "Too large. This server keeps up to {limit} for each account.",
        "files_end.held_too_many": "Too much is waiting on the server already. Cancel some of it and try again.",
        "files_end.held_server_full": "The server's disk is almost full, so it cannot take more now.",
        "files_end.held_used_up_day": "Today's traffic through the server is used up. Try again tomorrow.",
        "files_end.held_used_up_month": "This month's traffic through the server is used up. Try again next month.",
        "files_end.held_used_up_day_here": (
            "Today's traffic through the server is used up. The server still has the files. They come later."),
        "files_end.held_used_up_month_here": (
            "This month's traffic through the server is used up. The server still has the files. They come later."),
        "files_end.held_cannot_take": "Update ClipCascade on {device}, switch encryption on there, and open it once to use this.",
        "files_end.held_off": (
            "This server does not keep files. Whoever runs it can switch this on with "
            "CC_HELD_FILES_ACCOUNT_MiB."
        ),
        "files_end.held_old_server": "Update the server to send to a device that is off.",
        "files_end.held_encryption": "Switch encryption on to send to a device that is off.",
        "files_end.held_failed": (
            "The files did not get to the server. Check the network on this computer, then send them "
            "again."
        ),
        "files_end.held_gone": "The server no longer has these files. Send them again from {device}.",
        "files_end.held_lost": (
            "The server no longer has these files. If {device} has not received them, send them again."
        ),
        "files_end.held_space_here": (
            "This computer does not have enough free space. Make room. The server still has the files, and they "
            "come with the next connection."
        ),
        # Links, to download files and to send some here (docs/v1/HELD.md, sections 6 and 7)
        "tray_links": "My links…",
        "tray_link_moving": "Sending files to the server for a link",
        "tray_link_paused": "Waiting for the network to make a link",
        "tray_links_wait.one": "Somebody has sent you files",
        "tray_links_wait.other": "Files that others have sent wait for you ({count})",
        "links_choice": "Make a download link…",
        "links_how": "For people without ClipCascade. They open the link in a browser and download the files.",
        "links_make": "Next",
        "links_make_title": "Make a download link",
        "links_make_now": "Make link",
        "links_time_label": "The link works for",
        "links_time.3600": "1 hour",
        "links_time.86400": "1 day",
        "links_time.604800": "7 days",
        "links_downloads_label": "How many downloads",
        "links_no_limit": "No limit",
        "links_anybody": "Anybody with this link can download. Send it only to people you mean to have it.",
        "links_anybody_sends": (
            "Anybody with this link can send you files. Nothing comes to this computer before you press “Receive”."
        ),
        "links_here_only": "The server runs on this computer, so this link opens only here.",
        "links_not_kept": (
            "This computer's password store is missing or locked, so ClipCascade forgets this link when you quit. "
            "Copy it now."
        ),
        "links_book_closed": (
            "This computer's password store is missing or locked, so links made here before cannot be copied or "
            "opened now. Unlock or turn on the store, then open this page again."
        ),
        "links_making": "Making a download link",
        "links_made_title": "Your link is ready",
        "links_made_text": "Open “My links” to copy the link for {name}.",
        "links_not_made_title": "The link was not made",
        "links_until": "It works until {clock} on {day}.",
        "links_copy": "Copy link",
        "links_copied": "Copied",
        "links_show": "Show link",
        "links_code": "QR code",
        "links_mine": "My links",
        "links_none": (
            "No links yet. To make a download link, close this page, choose files and then “Make a download link…”."
        ),
        "links_receive": "Make a receive link…",
        "links_receive_title": "Make a receive link",
        "links_receive_how": "Others open the link in a browser and send files to this computer. They need no ClipCascade.",
        "links_receive_working": "Asking the server…",
        "links_most_label": "It takes at most",
        "links_all_room": "Maximum ({size})",
        "links_download": "Download link",
        "links_inbox": "Receive link",
        "links_inbox_elsewhere": "Receive link of another device",
        "links_elsewhere": "Link made on another device",
        "links_lasts": "{left} left",
        "links_hours.one": "{count} hour",
        "links_hours.other": "{count} hours",
        "links_days.one": "{count} day",
        "links_days.other": "{count} days",
        "links_downloads_left.one": "{count} download left",
        "links_downloads_left.other": "{count} downloads left",
        "links_no_downloads_left": "no downloads left",
        "links_takes_no_more": "takes no more files",
        "links_room": "{used} of {most} received",
        "links_waiting.one": "{count} waiting for you",
        "links_waiting.other": "{count} waiting for you",
        "links_state.deleting": "Deleting…",
        "links_state.expired": "Its time is over.",
        "links_state.usedUp": "All downloads have been used.",
        "links_state.lost": "It was deleted, or the server no longer has it.",
        "links_delete": "Delete",
        "links_delete_title": "Delete this receive link?",
        "links_delete_text.one": "What somebody has sent with it and you have not received is deleted too.",
        "links_delete_text.other": "The {count} times that somebody has sent files with it and you have not received them are deleted too.",
        "links_delete_all": "Delete all links",
        "links_delete_all_title": "Delete all links?",
        "links_delete_all_text": (
            "All download and receive links of your account stop working at once, also those from other devices. "
            "What you have not received yet is deleted too."
        ),
        "links_requests.one": "Waiting for you",
        "links_requests.other": "Waiting for you ({count})",
        "links_requests_all": "Show all ({count})",
        "links_somebody": "somebody with your link",
        "links_from": "From {name}",
        "links_careful": (
            "This comes from somebody with your receive link, not from a device of yours. Take it only if you expect it."
        ),
        "links_accept": "Receive",
        "links_decline": "Decline",
        "links_came": "Sent with your link",
        "links_waits_title": "Somebody has sent you files",
        "links_waits_text": "{sender}: {name}. Open “Send files” in ClipCascade to receive or decline.",
        "files_end.link_made": "The link is ready.",
        "files_end.link_old_server": "Update the server to make links.",
        "files_end.link_off": (
            "Links are switched off on this server. If it is your computer at home, start it again with start-server.bat. "
            "Otherwise, whoever runs it can set CC_LINKS_ENABLED=true."
        ),
        "files_end.link_too_large": "Too large. A link on this server takes up to {limit}.",
        "files_end.link_http": (
            "Others cannot open links from this server yet, because its address is http://. Links need a server with "
            "HTTPS."
        ),
        "files_end.link_not_kept": (
            "This computer's password store is missing or locked, so files sent with a receive link could not be "
            "opened later. Unlock or turn on the store, then try again."
        ),
        "files_end.link_too_many": "There are 10 receive links already. Delete one and try again.",
        "files_end.link_no_answer": "The server does not answer. Check the network on this computer, then try again.",
        "files_end.link_over": "This link no longer works.",
        "files_end.link_gone": "The server no longer has these files. Ask {device} to send them again.",
        "files_sent_title": "Files sent",
        "files_not_sent_title": "Files not sent",
        "files_from_to.one": "“{name}” from {device} is in {folder}",
        "files_from_to.other": "{count} files from {device} are in {folder}",
        "save": "Save",
        "device_name": "Name of this device",
        "help_device_name": (
            "What your other devices show when they send files here. Leave this blank to use the computer's name."
        ),
        "help_files_receive": (
            "For files sent with “Send files…”. They are saved by themselves in ClipCascade inside your "
            "downloads, or in the folder you chose for received files. They never replace a file and are never opened."
        ),

        # The devices that are signed in (gui/signed_in_window.py)
        "tray_devices": "Signed-in devices…",
        "tray_sign_in_again": "Sign in again…",
        "devices_title": "Signed-in devices",
        "devices_intro": "If there is one you do not know or no longer use, sign it out here.",
        "devices_loading": "Asking the server…",
        "devices_alone": "No other device is signed in.",
        "devices_this": "This device",
        "devices_connected": "Connected",
        "devices_last_used": "Last used {time}",
        "devices_signed_in": "Signed in {time}",
        "devices_today": "today at {time}",
        "devices_yesterday": "yesterday at {time}",
        "devices_on_day": "on {day} at {time}",
        "devices_browser": "Browser",
        "devices_browser_on": "{browser} on {system}",
        "devices_kind.windows": "Windows computer",
        "devices_kind.mac": "Mac",
        "devices_kind.linux": "Linux computer",
        "devices_kind.android": "Android device",
        "devices_kind.computer": "Computer",
        "devices_unnamed.windows": "Windows computer",
        "devices_unnamed.mac": "Mac",
        "devices_unnamed.linux": "Linux computer",
        "devices_unnamed.android": "Android device",
        "devices_unnamed.computer": "Computer without a name yet",
        "devices_unnamed.unknown": "Device without a name yet",
        "devices_show_all": "Show all {count} devices",
        "devices_sign_out": "Sign out this device",
        "devices_sign_out_others": "Sign out all other devices",
        "devices_ask": "Sign out {name}?",
        "devices_ask_text": (
            "It stops syncing right away and has to sign in again to go on. Its clipboard history, snippets and the "
            "old encryption key stay on it. If you have lost this device, change your password too."
        ),
        "devices_ask_others": "Sign out all other devices?",
        "devices_ask_others_text": (
            "Only this computer stays signed in. The others stop syncing right away and have to sign in again. "
            "Their clipboard history, snippets and the old encryption key stay on them. If you have lost a device, change "
            "your password too."
        ),
        "devices_done": "{name} is signed out.",
        "devices_done_others": "All other devices are signed out.",
        "devices_lost": (
            "If you have lost a device, change your password too, because the old encryption key is still on it."
        ),
        "devices_change_password": "Change the password on the web page",
        "devices_no_browser": "No browser opened. Open your server’s address in a browser to change the password.",
        "devices_error.connection": "The server did not answer. Check the network, then try again.",
        "devices_error.server": "That did not work on the server. Try again in a moment.",
        "devices_error.needs_update": "The server is older and cannot show this list. Update the server first.",
        "devices_error.sign_in": "This computer is signed out. Choose “{menu}” in the tray menu.",

        # Adding a phone with a QR code (gui/link_window.py)
        "tray_link": "Add a phone…",
        "tray_share": "Share with someone else…",
        "link_title": "Add a phone",
        "link_step.1": "Open ClipCascade on your phone and tap “Scan the code”, or use the phone’s camera.",
        "link_step.2": "If a page opens, tap “Open ClipCascade” there.",
        "link_step.3": "When both show the same number, come back here and press “Let it in”.",
        "link_same_wifi": "The phone has to be on the same Wi-Fi as this computer.",
        "link_cancelled": "The phone cancelled. Here is a new code.",
        "link_starting": "Making a code…",
        "link_renewing": "Making a new code…",
        "link_time_left": "This code works for another {time}",
        "link_new_code": "New code",
        "link_claimed_title": "A phone wants to sign in",
        "link_unnamed": "Phone without a name",
        "link_question": "Does your phone show this number?",
        "link_what_it_gets": (
            "A phone you let in uses your account and sees what you copy. If the numbers differ, do not let it in."
        ),
        "link_let_in": "Let it in",
        "link_not_mine": "Not my phone",
        "link_approved_title": "Signing in the phone…",
        "link_approved_text": "Keep this window open for a few seconds.",
        "link_done_title": "The phone is signed in",
        "link_done_text": "{name} now uses your account. Copy on one device, then paste on the other.",
        "link_end_title.expired": "The code has run out",
        "link_end_text.expired": "When your phone is ready, make a new code and scan it.",
        "link_end_title.refused": "Not let in",
        "link_end_text.refused": (
            "That phone did not get into your account. To add your own phone, make a new code and scan it."
        ),
        "link_end_title.left": "The phone is no longer waiting",
        "link_end_text.left": (
            "It was cancelled on the phone, or more than a minute went by. Make a new code and scan it again."
        ),
        "link_end_title.not_finished": "The phone did not finish",
        "link_end_text.not_finished": (
            "Look at the phone. If it is not signed in yet, make a new code and scan it again."
        ),
        "link_end_title.connection": "The server does not answer",
        "link_end_text.connection": (
            "Check the network on this computer, and that the server is turned on. Then try again."
        ),
        "link_end_title.server": "The server has a problem",
        "link_end_text.server": "Try again in a few minutes, or tell the person who runs the server.",
        "link_end_title.busy": "Too many codes at once",
        "link_end_text.busy": "The server is already waiting for many phones. Wait a few minutes, then try again.",
        "link_end_title.no_network": "This computer has no network",
        "link_end_text.no_network": "Connect it to the Wi-Fi that your phone uses, then try again.",
        "link_end_title.needs_update": "The server needs an update",
        "link_end_text.needs_update": (
            "This server cannot sign in phones with a code yet. Ask the person who runs it to update ClipCascade "
            "there. Until then, sign in on the phone with the server address and your password."
        ),

        # Pausing sync, and what stays on this device (gui/tray.py, gui/history_window.py)
        "tray_pause": "Pause",
        "pause_minutes": "{count} minutes",
        "pause_open_end": "Until I turn it back on",
        "tray_resume": "Resume sync",
        "tray_arrived": "Arrived while paused: {count}…",
        "pause_status": "Paused until {time}",
        "pause_status_open_end": "Paused until you turn it back on",
        "pause_left.one": "{count} minute left",
        "pause_left.other": "{count} minutes left",
        "pause_left_short": "less than a minute left",
        "pause_kept.one": "{count} item arrived and is in the history.",
        "pause_kept.other": "{count} items arrived and are in the history.",
        "pause_lost.one": "{count} item arrived but could not be kept.",
        "pause_lost.other": "{count} items arrived but could not be kept.",
        "pause_text": "Sync is paused, {left}.",
        "pause_text_open_end": "Sync is paused until you turn it back on.",
        "pause_resume": "Resume",
        "pause_not_saved": (
            "Sync is paused, but this could not be saved. After a restart of the app it would run again."
        ),
        "pause_over_title": "Sync is on again",
        "pause_over_text": "What you copy from now on goes to your other devices.",
        "status_and_pause": "{status} · {pause}",
        "tray_just_copied": "What I copy",
        "tray_just_copied_armed": "What I copy (the next copy stays here)",
        "tray_hold_next": "Do not send the next copy",
        "tray_plain_text": "Remove formatting from the last copy",
        "tray_clean_link": "Clean the last copied link…",
        "tray_programs": "Programs that are not synced…",
        "hold_files_title": "Files not sent",
        "hold_files_text": "The files you just copied stay on this computer, as you asked.",
        "plain_title": "Formatting removed",
        "plain_text": "Only the text is left. You can paste it now.",
        "plain_not_title": "Nothing was changed",
        "plain_not.image": "The last copy is an image, which has no text to keep.",
        "plain_not.files": "The last copy is files. Only text has formatting to remove.",
        "plain_not.private": "A program marked the last copy as private, so ClipCascade does not touch it.",
        "plain_not.busy": "Another program is using the clipboard. Try again in a moment.",
        "plain_not.empty": "There is nothing to work with. Copy some text first.",

        # Cleaning a link
        "link_title_clean": "Clean link",
        "link_old": "Before",
        "link_new": "After",
        "link_gone": "Taken away: {names}",
        "link_copy_clean": "Copy clean link",
        "link_nothing_title": "Nothing to clean",
        "link_nothing": "No tracking part that ClipCascade knows is in this link, so it stays as it is.",
        "link_none": "The last copy is not a single web address. Copy just the link, then try again.",

        # Filter, undo, and what may be sensitive (gui/history_parts.py)
        "filter.all": "All",
        "filter.text": "Text",
        "filter.link": "Links",
        "filter.image": "Images",
        "filter.pinned": "Pinned",
        "filter_keys": "Alt+← and Alt+→ change it from the keyboard",
        "filter_none_title": "Nothing here",
        "filter_none_text": "Only “{filter}” is shown now.",
        "filter_off": "Show all",
        "deleted": "Deleted.",
        "undo": "Undo",
        "undo_late": "It is too late to bring this item back.",
        "sensitive_name.otp": "May be a one-time code",
        "sensitive_name.card": "May be a card number",
        "sensitive_name.key": "May be a secret key",
        "sensitive_left.one": "Deleted in {count} minute",
        "sensitive_left.other": "Deleted in {count} minutes",
        "sensitive_left_short": "Deleted in less than a minute",
        "item_show": "Show",
        "item_hide": "Hide again",
        "item_not_sensitive": "Not sensitive",
        "item_is_ordinary": "This item is now like any other.",
        "sensitive_setting": "Content that may be sensitive",
        "sensitive_choice.hide": "Send, and keep for only 10 minutes",
        "sensitive_choice.skip": "Do not send, do not keep",
        "sensitive_choice.normal": "Like any other content",
        "sensitive_limits": (
            "One-time codes, card numbers and secret keys are recognized by how they are written, so some can be missed "
            "and some marked by mistake. What you have pasted elsewhere, or what is already on another device, is not "
            "removed."
        ),
        "tray_send_withheld": "Send the last copy all the same",
        "notify_withheld": "Not sent, not kept",
        "notify_withheld_message": "{kind}. To send it all the same, open the ClipCascade menu and choose “{entry}”.",
        "withheld_sent_title": "Sent",
        "withheld_gone_title": "Nothing was sent",
        "withheld_gone": "The clipboard holds something else now. Copy it again, then try once more.",

        # Text from an image
        "read_title": "Text in the image",
        "read_working": "Reading the image on this computer…",
        "read_stop": "Stop",
        "read_check": "Text read from an image can be wrong. Check amounts, phone numbers and names.",
        "read_nothing": "No text was found in this image.",
        "read_slow": "This image took longer than 30 seconds, so reading was stopped.",
        "read_failed": "This image could not be read.",
        "read_gone": "This image is no longer in the history.",

        # Snippets
        "tab_history": "History",
        "tab_snippets": "Snippets",
        "snippets_new": "New snippet",
        "snippets_empty_title": "No snippets yet",
        "snippets_empty_text": (
            "Save texts you use often, such as an address or a reply. "
            "They stay on this computer, also when you clear the history."
        ),
        "snippets_hint": "Only on this computer. Enter to copy, Tab for the history",
        "snippets_count.one": "{count} snippet",
        "snippets_count.other": "{count} snippets",
        "snippets_state_title.no_store": "Snippets cannot be saved here",
        "snippets_state_text.no_store": (
            "This computer's password store is missing or locked, and ClipCascade does not write snippets "
            "without protecting them. Unlock or turn on the store, then try again."
        ),
        "snippets_state_title.key_lost": "The old snippets cannot be opened",
        "snippets_state_text.key_lost": (
            "The key for them is no longer in this computer's password store. If the store was only changed or "
            "locked, try again. You can also begin a new list; the old file is kept."
        ),
        "snippets_state_title.damaged": "The old snippets cannot be opened",
        "snippets_state_text.damaged": "Their file is damaged. You can begin a new list; the old file is kept.",
        "snippets_state_title.newer": "A newer ClipCascade saved these snippets",
        "snippets_state_text.newer": "Install the newest version to see them. Nothing was changed.",
        "snippets_state_title.busy": "The snippets cannot be used right now",
        "snippets_state_text.busy": (
            "Check that the disk is not full and that ClipCascade is not running twice, then try again."
        ),
        "snippets_start_again": "Begin a new list",
        "snippets_clear_title": "Clear all snippets?",
        "snippets_clear_text": "All snippets on this computer are deleted. This can't be undone. The history stays.",
        "snippet_edit": "Edit",
        "snippet_edit_title": "Edit snippet",
        "snippet_title_label": "Title (optional)",
        "snippet_text_label": "Text",
        "snippet_text_help": (
            "{{ngày}}, {{giờ}}, {{date}} and {{time}} fill themselves in. For any other word in braces, such as "
            "{example}, you are asked when you use the snippet. Write {{{{ for a brace."
        ),
        "snippet_example": "name",
        "snippet_save": "Save",
        "snippet_unsaved": "This is not saved yet. Press Esc once more to discard it.",
        "snippet_error.empty": "Write some text first.",
        "snippet_error.long": "At most 80 characters for the title and 10,000 for the text.",
        "snippet_error.full": "There are already 500 snippets. Delete one you no longer need.",
        "snippet_error.gone": "This snippet is no longer there.",
        "snippet_too_long": "This text is longer than 10,000 characters, too long for a snippet.",
        "snippet_saved": "Saved",
        "snippet_delete_title": "Delete this snippet?",
        "snippet_delete_text": "“{name}” is deleted from this computer. This can't be undone.",
        "snippet_asks": "To fill in: {names}",
        "snippet_up": "Move up",
        "snippet_down": "Move down",
        "snippet_fill_title": "Fill in and copy",
        "snippet_preview": "What will be copied",

        # The menu of an item
        "item_more": "More",
        "item_copy": "Copy",
        "item_send": "Send to my other devices",
        "item_clean_link": "Clean link…",
        "item_to_snippet": "Save as snippet…",
        "item_read_image": "Get text from image…",
        "item_sent": "Sent to your other devices.",
        "item_not_sent": "Not sent. Check that sync is connected and sending is turned on.",
        "history_here": "Only on this device",
        "history_while_paused": "Arrived while paused",

        # Programs that are not synced (gui/programs_window.py)
        "programs_title": "Programs that are not synced",
        "programs_text": (
            "What you copy in these programs never leaves this computer. The system cannot always tell which "
            "program a copy comes from. Then it is synced as usual."
        ),
        "programs_empty": "No programs yet. Add one below.",
        "programs_add": "Add",
        "programs_type": "Choose a running program or type its name",
        "programs_keep": "Still keep it in the history",
        "programs_full": "The list is full. Remove a program you no longer need.",
        "programs_remove": "Remove",

        # The account's own key (docs/v1/KEYS.md, section 10)
        "tray_move_key": "Change to the new key…",
        "tray_not_encrypted": "Not encrypted: the server can read what you copy.",
        "status_server_older": "The server needs an update",
        "account_move_title": "Change to the new key?",
        "account_move_text": (
            "What you copy will be better protected, and you set a new password. Your other devices will be signed out "
            "and need to sign in once more. Update the app on them first, because older versions will say that the "
            "password is wrong even when it is right. The web page will no longer have a box for sending text, and "
            "encryption can no longer be turned off. Your history and files stay as they are."
        ),
        "account_old_protection": "This account still uses the old protection.",
        "account_current_password": "Current password",
        "account_new_password": "New password",
        "account_new_password_again": "New password again",
        "account_make_password": "Make a password for me",
        "account_password_made": (
            "Write this password down. On a phone you can scan the QR code instead of typing."
        ),
        "account_move_now": "Change now",
        "account_moved": "Your account uses the new key. Please sign in again on your other devices.",
        "account_moved_earlier": (
            "Your earlier try had worked, so the right password is the one you set then, not the one you typed just now. "
            "Use it to sign in on your other devices."),
        "account_moved_elsewhere": (
            "Another device has just changed your account. Sign in with the password that was set there."
        ),
        "account_making_key": "Making the key. An older device can take about a minute. Keep the app open.",
        "account_move_unknown": (
            "The server has not answered, so it is not known yet whether your account has changed. Check your network, "
            "then try again. Until then, keep both passwords."
        ),
        "account_changed": (
            "You need to sign in again. The password or the key of your account has changed, so this device has "
            "stopped syncing."
        ),
        "account_ask.older_way": (
            "This device has used the new key with this username, but the server now says that the account uses the "
            "old way. Go on only if this is another server, or if the server was just restored or its password was "
            "just reset. Use the password from the time of the backup. One that was set later is no longer right."
        ),
        "account_ask.first_on_http": (
            "The server says that this account uses the old way to sign in. This is an http:// address, so somebody "
            "on the same network could fake that answer to guess your password. If you have changed your account to "
            "the new key, do not go on."
        ),
        "account_ask.new_password": (
            "The server is using an old key again, perhaps because it was restored from a backup. Set a new "
            "password, so that a device you lost or removed cannot read what you copy."
        ),
        "account_ask.new_key": (
            "Your password is right, but the account's key on the server cannot be opened. You can make a new key. "
            "No data is lost; your other devices only need to sign in again."
        ),
        "account_yes.older_way": "Sign in anyway",
        "account_yes.first_on_http": "Sign in anyway",
        "account_yes.new_password": "Set the new password",
        "account_yes.new_key": "Make a new key",
        "account_field.wrong": "The current password is wrong. Type it again.",
        "account_field.missing": "Type your current password.",
        "account_field.same": "Choose a password that differs from the current one.",
        "account_field.characters": "This password has a character that cannot be used.",
        "account_field.short": "Use at least 10 characters.",
        "account_field.long": "Use at most 200 characters.",
        "account_field.common": "This password is common and easy to guess. Choose another one.",
        "account_field.different": "The two passwords are different. Type them again.",
        "account_easy_to_mistype": (
            "A password with accents, or with a space at either end, is easy to mistype on another device."
        ),
        "login_error.wait": "Too many wrong tries. Try again in {minutes} min.",
        "login_error.earlier_password": (
            "The new password that you set a moment ago counts, not the one you typed just now. Sign in with that one."),
        "login_error.asked_too_often": "This network has asked too often. Try again in a minute.",
        "notify_account_changed": "Sign in again",
        "notify_account_changed_message": (
            "The password or the key of your account has changed, so this device has stopped syncing. "
            "Choose “{menu}” in the tray menu."
        ),
        "notify_server_older": "The server needs an update",
        "notify_server_older_message": (
            "This server runs an older version that does not know your account's new key. Update the server."
        ),
        "notify_other_key": (
            "The other device uses a different key, so its content cannot be read. Sign out and in again on that device."
        ),
        "notify_account_moved": "Your account uses the new key",
        "notify_account_moved_message": "Please sign in again on your other devices.",

        # Shortcuts, and pasting from the history (gui/hotkey_settings.py)
        "tray_hotkeys": "Shortcuts…",
        "hotkeys_title": "Shortcuts",
        "hotkeys_text": "These work in every program. To change one, choose its field and press the new keys.",
        "hotkey_history": "Open the clipboard history",
        "hotkey_plain": "Remove formatting from the last copy",
        "hotkey_off": "Off",
        "hotkey_turn_off": "Turn off",
        "hotkey_use": "Use {hotkey}",
        "hotkey_press": "Press the new keys. Backspace turns it off, Esc keeps it as it was.",
        "hotkey_saved": "Saved: {hotkey}.",
        "hotkey_saved_off": "Turned off.",
        "hotkey_types": (
            "Saved: {hotkey}. But your keyboard types {character} with these keys, and from now on it cannot. "
            "If you need that character, choose other keys."
        ),
        "hotkey_not_working": "Another program uses {hotkey}, so it does nothing here. Choose other keys.",
        "hotkey_problem.key": "This key cannot be used. Choose a letter, a digit or F1 to F24.",
        "hotkey_problem.modifier": "Press it together with Ctrl, Alt or Win, for example Ctrl+Alt+{letter}.",
        "hotkey_problem.common": (
            "Many programs use {hotkey} themselves. Add one more key, for example Ctrl+Alt+{letter}. Nothing was changed."
        ),
        "hotkey_problem.same": "Your other shortcut is {hotkey} already. Nothing was changed.",
        "hotkey_problem.taken": "Another program uses {hotkey}. Nothing was changed.",
        "hotkey_problem.not_saved": "{hotkey} could not be saved. Nothing was changed. Please try again.",
        "paste_on_enter": "Enter pastes what I choose in the history",
        "help_paste_on_enter": (
            "When you open the history with its shortcut, Enter pastes into the program you were using. "
            "Ctrl+Enter only copies."
        ),
        "history_hint_paste": "Enter to paste, Ctrl+Enter to only copy, Esc to close",
        "snippets_hint_paste": "Only on this computer. Enter to paste, Ctrl+Enter to only copy",
        "item_paste": "Paste",
        "paste_not.by_hand": "Copied. Press Ctrl+V to paste.",
        "paste_not.lines": (
            "Copied. This has several lines, and a command window can run each of them at once. "
            "Press Ctrl+V if you want that."
        ),
        "paste_not.changed": "The clipboard has just changed, so nothing was pasted. Choose the item again.",

        # The file for reporting a fault (utils/fault_report.py)
        "tray_report": "Make a file about a problem…",
        "report_make": "Make a file about a problem…",
        "report_title": "File about a problem",
        "report_text": (
            "If ClipCascade does not work as it should, save this file and give it to whoever helps you. "
            "Everything in it is shown here. The app does not send it anywhere.\n\n"
            "Not in it: what you copied, names of files, snippets, your account, passwords, and the address of your server."
        ),
        "report_save": "Save…",
        "report_waiting": "Putting it together…",
        "report_saved": "Saved. You can send the file yourself now.",
        "report_not_saved": "The file could not be saved there. Choose another folder.",
        "report_failed": "The file could not be made. Close this window and try again.",
        "report_file_name": "ClipCascade-problem",

        # What is inside the app and its licences (utils/licences.py)
        "tray_licences": "Licences…",
        "licences_title": "Licences",
        "licences_text": (
            "ClipCascade is free software under the GPL-3.0. This version is based on ClipCascade by Sathvik Rao Poladi "
            "and was changed. Below is everything inside the app, with each licence in its own words."
        ),
        "licences_source": "Source of this version",
        "licences_original": "The original project",
        "licences_missing": "The file with the licences is missing. You can read them at the source of this version.",

        "text_files": "Text files",
        "report_part.version": "Version",
        "report_part.system": "System",
        "report_part.language": "Language",
        "report_part.settings": "Settings",
        "report_part.connection": "Connection",
        "report_part.errors": "Last errors",
        "report_part.permissions": "Permissions",
        "report_part.room": "Free disk space",
        "report_part.log": "Log of the app, filtered",
        "report_on": "on",
        "report_off": "off",
        "report_none": "none",
        "report_server": "server: {scheme}, {place}, {port}",
        "report_place.home": "home network",
        "report_place.internet": "Internet",
        "report_place.this_computer": "this computer",
        "report_port.usual": "usual port",
        "report_port.another": "another port",
        "report_store.yes": "password store: can be used",
        "report_store.no": "password store: cannot be used",
        "report_hotkey.yes": "{name}: works",
        "report_hotkey.no": "{name}: used by another program",
        "report_hotkey.off": "{name}: off",
        "report_room.less": "less than {size}",
        "report_room.more": "more than {size}",
        "report_room.unknown": "not known",
    },
    "vi": {
        # Dùng chung
        "ok": "OK",
        "cancel": "Hủy",
        "close": "Đóng",
        "error": "Có lỗi xảy ra",
        "warning": "Bạn cần kiểm tra",
        "info": "Thông tin",
        "success": "Xong",
        "dont_show_again": "Không hiện lại",
        "preferences_not_saved": "Chưa lưu được cài đặt. Bạn thử lại nhé.",
        "language": "Ngôn ngữ",
        "language_auto": "Theo máy này",

        # Khởi động và đăng nhập
        "init_failed": "ClipCascade không khởi động được.\n\nChi tiết: {error}",
        "already_running": "ClipCascade đang chạy rồi. Bạn tìm biểu tượng của app ở thanh tác vụ hoặc thanh menu.",
        "folder_not_created": "ClipCascade không tạo được thư mục '{path}'.\n\nChi tiết: {error}",
        "saved_login_unavailable": "ClipCascade chưa kết nối vì không mở được thông tin đăng nhập đã lưu.",
        "saved_login_detail": "Chi tiết: {detail}",
        "saved_login_retry_keyring": (
            "Khi thử lại, máy có thể hỏi bạn mở khóa hoặc cho phép truy cập. "
            "Bạn cũng có thể đăng nhập bằng mật khẩu."
        ),
        "saved_login_retry_file": (
            "Bạn kiểm tra tệp DATA rồi thử lại. Bạn cũng có thể đăng nhập bằng mật khẩu."
        ),
        "retry": "Thử lại",
        "sign_in": "Đăng nhập",
        "exit": "Thoát",
        "login_signed_out": (
            "Máy này đã bị đăng xuất, có thể từ thiết bị khác hoặc vì mật khẩu vừa đổi. Lịch sử sao chép vẫn còn. "
            "Bạn đăng nhập lại để đồng bộ tiếp."
        ),
        "sign_in_success": (
            "Bạn đã đăng nhập. ClipCascade sẽ chạy ở thanh tác vụ hoặc thanh menu. "
            "Bạn chép ở máy này rồi dán ở máy kia."
        ),
        "login_not_saved": (
            "Bạn đã kết nối, nhưng chưa lưu được thông tin đăng nhập nên lần sau có thể phải đăng nhập lại. "
            "Dữ liệu đã lưu trước đó vẫn giữ nguyên."
        ),
        "login_not_saved_keyring": (
            "Kiểm tra xem kho mật khẩu của máy đã bật, đã mở khóa và đã cho phép ClipCascade chưa."
        ),
        "login_not_saved_file": "Bạn kiểm tra ClipCascade có quyền ghi vào thư mục của app không.",
        "login_storage_question": (
            "Bạn đã kết nối, nhưng app không dùng được kho mật khẩu của máy "
            "nên chưa lưu thông tin đăng nhập.\n\n"
            "Bạn kiểm tra kho đã bật, đã mở khóa và cho phép ClipCascade chưa, rồi thử lại. "
            "Nếu không lưu, lần sau bạn đăng nhập lại.\n\n"
            "Bạn cũng có thể lưu vào một tệp trong thư mục ClipCascade. Tệp này không được mã hóa: "
            "chương trình khác chạy trên máy có thể đọc và dùng tài khoản của bạn."
        ),
        "do_not_save": "Không lưu",
        "save_in_file": "Lưu vào tệp",
        "login_moved": (
            "Trước đây thông tin đăng nhập nằm trong một tệp không mã hóa ở thư mục ClipCascade. "
            "App vừa chuyển sang kho mật khẩu của máy. Bạn không cần làm gì thêm.\n\n"
            "Muốn đổi lại, bạn đăng xuất rồi mở Cài đặt nâng cao ở cửa sổ đăng nhập."
        ),
        "login_stays_refused": (
            "ClipCascade chưa chuyển được thông tin đăng nhập sang kho mật khẩu của máy. "
            "Thông tin này vẫn nằm trong một tệp không mã hóa ở thư mục ClipCascade và vẫn dùng được. "
            "App sẽ không hỏi lại.\n\n"
            "Muốn chuyển sau này, bạn đăng xuất rồi bật kho mật khẩu trong Cài đặt nâng cao ở cửa sổ đăng nhập."
        ),
        "login_stays_unavailable": (
            "Lúc này máy không có kho mật khẩu nào ClipCascade dùng được, "
            "nên thông tin đăng nhập vẫn nằm trong một tệp không mã hóa ở thư mục ClipCascade. "
            "Bạn vẫn dùng app như thường. Khi máy có kho mật khẩu, app sẽ tự chuyển sang."
        ),
        "unexpected_error": (
            "ClipCascade gặp sự cố và phải đóng lại. Bạn mở lại app để dùng tiếp.\n\n"
            "Chi tiết: {error}\nThông tin thêm có trong tệp nhật ký ở thư mục ClipCascade."
        ),

        # Lỗi đăng nhập
        "login_error.bad_credentials": "Sai tên đăng nhập hoặc mật khẩu. Kiểm tra lại rồi thử lần nữa.",
        "login_error.repeated_failures": (
            "Đã đăng nhập sai {count} lần. Sai nhiều lần thì máy chủ có thể tạm khóa vài phút, "
            "kể cả khi mật khẩu đúng. Bạn đợi vài phút rồi thử lại, "
            "hoặc nhờ người quản lý máy chủ kiểm tra tài khoản."
        ),
        "login_error.locked": (
            "Bạn đã thử sai quá nhiều lần. Thử lại sau {minutes} phút. "
            "Trong lúc chờ, mật khẩu đúng cũng chưa vào được."
        ),
        "login_error.too_many_attempts": "Bạn đã thử quá nhiều lần. Đợi vài phút rồi thử lại.",
        "login_error.invalid_address": (
            "Địa chỉ máy chủ chưa đúng. Địa chỉ có dạng https://clip.example.com "
            "hoặc http://192.168.1.50:8080."
        ),
        "login_error.host_not_found": (
            "Không tìm thấy máy chủ ở địa chỉ này. Kiểm tra lại chính tả và kiểm tra máy đã có mạng chưa."
        ),
        "login_error.offline": "Máy này chưa có mạng. Kiểm tra Wi-Fi hoặc dây mạng rồi thử lại.",
        "login_error.refused": (
            "Có máy ở địa chỉ này nhưng ClipCascade không chạy trên đó. "
            "Kiểm tra số sau dấu hai chấm (cổng) và kiểm tra máy chủ đã bật chưa."
        ),
        "login_error.timeout": (
            "Máy chủ không trả lời. Kiểm tra lại địa chỉ, máy chủ đã bật chưa, "
            "và hai máy có cùng mạng hoặc máy chủ có vào được từ internet không."
        ),
        "login_error.unreachable": (
            "Không kết nối được với máy chủ. Kiểm tra địa chỉ, mạng của bạn và máy chủ đã bật chưa."
        ),
        "login_error.certificate": (
            "Không xác minh được chứng chỉ bảo mật của máy chủ nên mật khẩu chưa được gửi đi. "
            "Kiểm tra lại địa chỉ và ngày giờ trên máy này. Nếu máy chủ dùng chứng chỉ riêng, "
            "bạn chọn tệp chứng chỉ trong Cài đặt nâng cao."
        ),
        "login_error.no_tls": (
            "Máy chủ này không dùng kết nối bảo mật ở địa chỉ đã nhập. "
            "Kiểm tra lại cổng, hoặc bắt đầu địa chỉ bằng http:// thay cho https://."
        ),
        "login_error.tls_required": (
            "Máy chủ này cần kết nối bảo mật. Bắt đầu địa chỉ bằng https:// thay cho http://."
        ),
        "login_error.ca_file": (
            "Không dùng được tệp chứng chỉ trong Cài đặt nâng cao. Chọn tệp khác hoặc xóa trống ô đó."
        ),
        "login_error.not_clipcascade": (
            "Địa chỉ này có trang web nhưng không phải máy chủ ClipCascade. "
            "Hỏi lại địa chỉ với người quản lý máy chủ."
        ),
        "login_error.moved": (
            "Địa chỉ này dẫn sang một địa chỉ khác: {address}. Mật khẩu của bạn chưa được gửi đi. "
            "Nếu đó đúng là máy chủ của bạn, bấm Đăng nhập để dùng địa chỉ mới. "
            "Nếu không chắc, bạn hỏi người quản lý máy chủ."
        ),
        "login_error.server_error": (
            "Máy chủ đang gặp sự cố (mã {status}). Thử lại sau, hoặc báo cho người quản lý máy chủ."
        ),
        "login_error.unknown": "Chưa đăng nhập được. Kiểm tra địa chỉ máy chủ và mạng rồi thử lại.",
        "login_error.other_server": (
            "Đây không phải máy chủ bạn từng dùng ở địa chỉ này. Mật khẩu chưa được gửi đi. "
            "Nếu bạn vừa cài lại máy chủ hoặc đổi cài đặt của nó, hãy bấm đăng nhập lần nữa. Nếu không, hãy chọn máy chủ của bạn trong danh sách."
        ),
        "login_error.sync_failed": (
            "Tên đăng nhập và mật khẩu đúng, nhưng chưa bắt đầu đồng bộ được. "
            "Nếu máy chủ nằm sau một máy chủ web khác thì máy đó phải cho phép kết nối WebSocket."
        ),

        # Cửa sổ đăng nhập
        "app_tagline": "Chép ở máy này, dán ở máy kia.",
        "server_address": "Địa chỉ máy chủ",
        "username": "Tên đăng nhập",
        "password": "Mật khẩu",
        "show": "Hiện",
        "hide": "Ẩn",
        "status_not_signed_in": "Chưa đăng nhập",
        "status_signing_in": "Đang đăng nhập…",
        "status_sign_in_failed": "Chưa đăng nhập được",
        "advanced_show": "Cài đặt nâng cao",
        "advanced_back": "Quay lại đăng nhập",
        "group_security": "Bảo mật",
        "group_sharing": "Đồng bộ",
        "group_history": "Lịch sử sao chép",
        "group_notifications": "Thông báo",
        "group_general": "Chung",
        "enable_encryption": "Mã hóa nội dung sao chép (nên bật)",
        "hash_rounds": "Độ mạnh của khóa (số vòng)",
        "salt": "Chuỗi mã hóa thêm",
        "save_password": "Nhớ mật khẩu trên máy này (chỉ khi tắt mã hóa)",
        "use_keyring": "Cất thông tin đăng nhập trong kho mật khẩu của máy",
        "ca_bundle": "Tệp chứng chỉ của máy chủ",
        "size_limit": "Mục lớn nhất được đồng bộ",
        "no_limit": "Không giới hạn",
        "send_clipboard": "Gửi nội dung tôi chép sang thiết bị khác",
        "receive_clipboard": "Nhận nội dung tôi chép từ thiết bị khác",
        "send_images": "Gửi ảnh",
        "send_files": "Gửi tệp",
        "download_folder": "Lưu tệp nhận được vào",
        "browse": "Chọn…",
        "clear": "Xóa trống",
        "history_enabled": "Lưu lịch sử sao chép trên máy này",
        "notify_connection": "Khi mất kết nối hoặc kết nối lại được",
        "notify_update": "Báo khi có bản mới",
        "notify_received": "Khi nhận nội dung từ thiết bị khác",
        "notify_download": "Khi lưu xong tệp nhận được",
        "choose_download_folder": "Chọn thư mục lưu tệp nhận được",
        "choose_ca_file": "Chọn tệp chứng chỉ của máy chủ",
        "pem_files": "Chứng chỉ PEM",
        "crt_files": "Chứng chỉ CRT",
        "all_files": "Mọi tệp",
        "picker_failed": "Không mở được cửa sổ chọn tệp. Bạn có thể gõ đường dẫn.\n\nChi tiết: {error}",
        "storage_choice_not_saved": (
            "Chưa lưu được lựa chọn này. Dữ liệu đã lưu trước đó vẫn giữ nguyên. "
            "Kiểm tra ClipCascade có quyền ghi vào thư mục của app không."
        ),
        "server_missing": "Bạn chưa nhập địa chỉ máy chủ.",
        "username_missing": "Bạn chưa nhập tên đăng nhập.",
        "password_missing": "Bạn chưa nhập mật khẩu.",
        "invalid_rounds": "Độ mạnh của khóa phải là số nguyên lớn hơn 0.",
        "invalid_download_folder": "Thư mục lưu tệp nhận được không tồn tại. Chọn thư mục khác hoặc xóa trống.",
        "invalid_ca_file": "Tệp chứng chỉ của máy chủ không tồn tại. Chọn tệp khác hoặc xóa trống.",
        "limit_number": "Nhập một số lớn hơn 0, hoặc để trống nếu không giới hạn.",
        "limit_range": "Chọn dung lượng từ 1 byte đến dưới 8 PiB.",
        "limit_minimum": "Dung lượng ít nhất là 1 byte.",
        "limit_invalid": "Dung lượng này không hợp lệ.",

        # Máy chủ tìm thấy trong mạng
        "found_title": "Tìm thấy máy chủ trong mạng này",
        "found_use": "Dùng",
        "found_known": "{address} · bạn đã dùng",
        "found_here": "{address} · chính máy này",
        "found_filled": "{address} · đã điền sẵn",
        "found_unnamed": "Một máy chủ",
        "found_advice": (
            "Chỉ dùng trong mạng của bạn. Hãy so địa chỉ này với địa chỉ ghi trong cửa sổ máy chủ."
        ),

        # Giải thích trong cửa sổ đăng nhập
        "help_server": (
            "Địa chỉ máy chủ ClipCascade của bạn. Nếu chưa biết, bạn hỏi người quản lý máy chủ.\n\n"
            "Ví dụ:\nhttps://clip.example.com\nhttp://192.168.1.50:8080"
        ),
        "help_username": "Dùng cùng một tài khoản trên mọi thiết bị cần chép và dán với nhau.",
        "help_password": (
            "Mật khẩu tài khoản ClipCascade. Khi bật mã hóa, mật khẩu này cũng bảo vệ nội dung bạn chép, "
            "nên hãy dùng cùng mật khẩu trên mọi thiết bị.\n\n"
            "Sau khi đổi mật khẩu, bạn đăng nhập lại trên từng thiết bị."
        ),
        "help_encryption": (
            "Nội dung được mã hóa trên máy này trước khi gửi đi. "
            "Mọi thiết bị của bạn cần chọn giống nhau ở đây và dùng cùng mật khẩu."
        ),
        "help_hash_rounds": (
            "Số càng lớn thì mật khẩu càng khó bị đoán, nhưng đăng nhập lâu hơn.\n\n"
            "Cứ để 664937 nếu không có lý do để đổi. Mọi thiết bị phải dùng cùng một số."
        ),
        "help_salt": (
            "Không bắt buộc. Đây là chuỗi trộn thêm vào khóa mã hóa.\n\n"
            "Phải nhập giống hệt nhau trên mọi thiết bị, nếu không các máy sẽ không đọc được nội dung của nhau."
        ),
        "help_save_password": (
            "Tự đăng nhập khi mở app, trừ khi máy này đã bị đăng xuất từ thiết bị khác. Chỉ dùng được khi tắt mã hóa. "
            "Không nên bật trên máy dùng chung."
        ),
        "help_keyring": (
            "Cất thông tin đăng nhập trong Windows Credential Manager, macOS Keychain hoặc kho khóa của Linux "
            "(nên bật).\n\n"
            "Nếu tắt, thông tin đăng nhập nằm trong một tệp không mã hóa ở thư mục ClipCascade: "
            "chương trình khác trên máy có thể đọc được. "
            "Việc tắt có hiệu lực từ lần sau bạn đăng nhập bằng mật khẩu.\n\n"
            "Máy có thể hỏi bạn mở khóa kho hoặc cho phép truy cập."
        ),
        "help_ca_bundle": (
            "Chỉ cần khi máy chủ dùng chứng chỉ riêng. Chọn tệp chứng chỉ (PEM) do người quản lý máy chủ đưa.\n\n"
            "Máy chủ thông thường thì để trống."
        ),
        "help_size_limit": (
            "Máy này không gửi và không nhận mục lớn hơn mức này. Máy chủ có thể có giới hạn riêng.\n\n"
            "1 KiB là 1024 byte, 1 MiB là 1024 KiB."
        ),
        "help_send": "Tắt mục này nếu bạn chỉ muốn nhận.",
        "help_receive": "Tắt mục này nếu bạn chỉ muốn gửi.",
        "help_images": (
            "Khi tắt, ảnh bạn chép trên máy này cũng không vào lịch sử. "
            "Máy vẫn nhận ảnh từ thiết bị khác."
        ),
        "help_files": "Khi tắt, máy vẫn nhận tệp từ thiết bị khác.",
        "help_download_folder": (
            "Để trống nếu bạn muốn chọn thư mục mỗi lần lưu. "
            "Khi đó, tệp gửi bằng “Gửi tệp…” nằm trong ClipCascade ở thư mục tải xuống."
        ),
        "help_history": (
            "Lịch sử chỉ nằm trên máy này và được mã hóa. App giữ tối đa 1.000 mục trong 30 ngày. "
            "Mục đã ghim không tự xóa, và các máy khác của bạn cũng có. Khi đã dừng đồng bộ, app vẫn lưu nội dung bạn chép. Khi tạm dừng thì không lưu.\n\n"
            "App chỉ bỏ qua mật khẩu khi trình quản lý mật khẩu đánh dấu đó là nội dung riêng tư. "
            "Mật khẩu chép từ nơi khác vẫn được lưu như chữ thường."
        ),
        "help_notify_received": "Thông báo có đoạn xem trước, có thể hiện cả trên màn hình khóa.",
        "help_notify_update": (
            "Khi mở và mỗi ngày một lần, app xem trên GitHub đã có bản mới chưa. "
            "App không gửi tên hay tài khoản của bạn."
        ),

        # Vì sao chưa mở được trang Chia sẻ
        "share_window_title": "Chia sẻ với người khác",
        "share_check": "Kiểm tra lại",
        "share_title.checking": "Đang hỏi máy chủ…",
        "share_text.checking": "Lát nữa bạn sẽ biết máy chủ này có Chia sẻ hay không.",
        "share_title.off": "Máy chủ này đang tắt Chia sẻ",
        "share_text.off": (
            "Các thiết bị của bạn vẫn đồng bộ bình thường.\n\n"
            "Nếu máy chủ là máy tính ở nhà bạn: đóng cửa sổ máy chủ, rồi bấm đúp start-server.bat trong thư mục “May chu”. "
            "Tệp này bật sẵn Chia sẻ.\n\n"
            "Nếu người khác quản lý máy chủ: nhờ họ đặt CC_SHARE_ENABLED=true rồi khởi động lại máy chủ."
        ),
        "share_title.older": "Máy chủ này chưa có Chia sẻ",
        "share_text.older": (
            "Chia sẻ cần máy chủ từ bản 3.11.0 trở lên. Các thiết bị của bạn vẫn đồng bộ bình thường.\n\n"
            "Nếu máy chủ là máy tính ở nhà bạn: cài máy chủ trong bộ cài mới nhất, theo hướng dẫn đi kèm.\n\n"
            "Nếu người khác quản lý máy chủ: nhờ họ cập nhật và đặt CC_SHARE_ENABLED=true."
        ),
        "share_title.newer": "App này quá cũ để dùng Chia sẻ ở đây",
        "share_text.newer": "Máy chủ có bản Chia sẻ mới hơn app này. Cài ClipCascade bản mới nhất trên máy tính này rồi thử lại.",
        "share_title.no_browser": "Chưa mở được trình duyệt",
        "share_text.no_browser": "Bạn tự mở trang này trong trình duyệt: {url}",
        "share_title.unknown": "Máy chủ chưa trả lời",
        "share_text.unknown": "Vì vậy chưa biết máy chủ này có Chia sẻ hay không. Kiểm tra máy chủ đang chạy và máy tính này có mạng, rồi thử lại.",

        # Bản mới hơn
        "update_window_title": "Bản mới",
        "update_title.idle": "Phiên bản ClipCascade",
        "update_text.idle": "Phiên bản {current}",
        "update_title.checking": "Đang kiểm tra…",
        "update_text.checking": "Phiên bản {current}",
        "update_title.latest": "Bạn đang dùng bản mới nhất",
        "update_text.latest": "Phiên bản {current}",
        "update_title.failed": "Không kiểm tra được",
        "update_text.failed": "Bạn đang dùng bản {current}. Kiểm tra mạng rồi thử lại.",
        "update_title.new": "Đã có ClipCascade {latest}",
        "update_text.new": (
            "Bạn đang dùng bản {current}. App không tự cài. "
            "Bạn tải bản mới ở trang tải rồi cài lúc nào tiện."
        ),
        "update_notes_title": "Có gì mới",
        "update_open": "Mở trang tải",
        "update_later": "Để sau",
        "update_skip": "Bỏ qua bản này",
        "update_check": "Kiểm tra ngay",
        "update_see": "Xem",
        "update_notice_title": "Đã có bản mới",
        "update_notice": "ClipCascade {latest} đã ra. Mở menu ở khay để xem.",

        # Menu ở khay
        "tray_history": "Lịch sử sao chép…",
        "tray_status": "Đồng bộ: {status}",
        "status_connected": "Đã kết nối",
        "status_reconnecting": "Đang kết nối lại…",
        "status_stopping": "Đang dừng…",
        "status_stopped": "Đã dừng",
        "status_disconnected": "Chưa kết nối",
        "status_sign_in_needed": "Cần đăng nhập lại",
        "tray_start_sync": "Bật đồng bộ",
        "tray_stop_sync": "Dừng đồng bộ",
        "tray_stopping": "Đang dừng… ({seconds} giây)",
        "tray_download.one": "Lưu tệp nhận được…",
        "tray_download.other": "Lưu {count} tệp nhận được…",
        "tray_sync_pins": "Đồng bộ mục đã ghim",
        "tray_language": "Ngôn ngữ",
        "tray_logs": "Mở tệp nhật ký",
        "tray_folder": "Mở thư mục ClipCascade",
        "tray_help_menu": "Trợ giúp",
        "tray_help": "Hướng dẫn",
        "tray_homepage": "Trang web máy chủ của tôi",
        "tray_github": "GitHub",
        "tray_donate": "Ủng hộ",
        "tray_version": "Phiên bản {version}",
        "tray_version_latest": "Phiên bản {version} (mới nhất)",
        "tray_update": "Có bản mới {latest}…",
        "tray_check_update": "Kiểm tra bản mới…",
        "tray_logout": "Đăng xuất và thoát",
        "tray_quit": "Thoát",
        "tray_logout_failed": "Chưa đăng xuất xong. Chi tiết: {error}",
        "browser_failed": "Không mở được trình duyệt. Địa chỉ là: {url}",
        "log_open_failed": "Không mở được tệp nhật ký: {path}",
        "log_missing": "Chưa có tệp nhật ký: {path}",
        "folder_open_failed": "Không mở được thư mục ClipCascade: {path}",
        "stats_peers.one": "{count} thiết bị đang kết nối",
        "stats_peers.other": "{count} thiết bị đang kết nối",
        "stats_signaling": "đang tìm thiết bị…",
        "stats_sending": "đang gửi {progress}",
        "stats_receiving": "đang nhận {progress}",
        "loading_image": "Đang chuẩn bị ảnh…",
        "loading_files": "Đang chuẩn bị tệp…",

        # Lưu tệp nhận được
        "choose_save_folder.one": "Chọn nơi lưu tệp",
        "choose_save_folder.other": "Chọn nơi lưu các tệp",
        "saving_progress.one": "Đang lưu {saved}/{count} tệp…",
        "saving_progress.other": "Đang lưu {saved}/{count} tệp…",
        "saved_to.one": "Đã lưu {count} tệp vào {folder}",
        "saved_to.other": "Đã lưu {count} tệp vào {folder}",
        "save_failed_partial": "Chưa lưu hết tệp ({saved}/{count}). {error}",
        "save_failed": "Không lưu được tệp. {error}",
        "saving_to_app_folder": "Đang lưu tệp vào '{folder}'.",

        # Thông báo
        "notify_text_received": "Đã nhận đoạn chữ",
        "notify_image_received": "Đã nhận ảnh",
        "notify_files_received": "Đã nhận tệp",
        "notify_image_message": "Bạn có thể dán ngay ({width} × {height})",
        "notify_empty_text": "Đã nhận một đoạn chữ trống",
        "notify_files_message.one": "Có {count} tệp chờ lưu: {names}",
        "notify_files_message.other": "Có {count} tệp chờ lưu: {names}",
        "notify_more_files": "và {count} tệp nữa",
        "notify_connection_lost": "Mất kết nối",
        "notify_connection_lost_message": "Kiểm tra mạng của bạn. ClipCascade đang tự kết nối lại.",
        "notify_server_moved": "Đã tìm lại được máy chủ",
        "notify_server_moved_message": "Máy chủ của bạn có địa chỉ mới: {server}. Bạn không cần làm gì.",
        "notify_server_stranger": "Máy chủ không còn ở địa chỉ cũ",
        "notify_server_stranger_message": "Một thiết bị khác đang trả lời ở {server}. ClipCascade không gửi gì tới đó và vẫn đang tìm. "
                                          "Nếu bạn vừa cài lại máy chủ hoặc đổi cài đặt của nó, hãy chọn “{menu}” rồi đăng nhập lại.",
        "notify_sign_in_needed": "Máy này đã bị đăng xuất",
        "notify_sign_in_needed_message": "Có thể bạn đã đăng xuất từ thiết bị khác, hoặc vừa đổi mật khẩu. Lịch sử sao chép vẫn còn. "
                                         "Bạn chọn “{menu}” trong menu ở khay.",
        "notify_unreadable": "Không đọc được nội dung từ thiết bị khác",
        "notify_encryption_differs": (
            "Có máy bật mã hóa, có máy tắt. Trên từng thiết bị, bạn đăng xuất, mở Cài đặt nâng cao "
            "khi đăng nhập lại và chọn giống nhau."
        ),
        "notify_key_differs": (
            "Mọi thiết bị cần dùng cùng mật khẩu. Bạn đăng xuất rồi đăng nhập lại trên từng máy, và kiểm tra độ mạnh "
            "của khóa cùng chuỗi mã hóa thêm trong Cài đặt nâng cao có giống nhau không."
        ),
        "notify_too_large": "Chưa gửi được",
        "notify_too_large_message": "Nội dung bạn vừa chép lớn hơn {limit}, mức tối đa cho mỗi lần gửi.",
        "notify_connection_restored": "Đã kết nối lại",
        "notify_connection_restored_message": "Bạn lại chép và dán giữa các thiết bị được rồi.",
        "notify_download_done": "Đã lưu tệp",
        "notify_download_failed": "Chưa lưu được tệp",
        "notify_download_folder": "Đang lưu tệp",
        "notify_skipped_title": "Có tệp bị bỏ qua",
        "notify_skipped_sending.one": "Đã bỏ qua {count} tệp không an toàn khi gửi.",
        "notify_skipped_sending.other": "Đã bỏ qua {count} tệp không an toàn khi gửi.",
        "notify_skipped_receiving.one": "Đã bỏ qua {count} tệp không an toàn khi nhận.",
        "notify_skipped_receiving.other": "Đã bỏ qua {count} tệp không an toàn khi nhận.",

        # Cửa sổ lịch sử
        "history_title": "Lịch sử sao chép",
        "history_search": "Tìm kiếm",
        "history_keep": "Lưu lịch sử",
        "history_pin": "Ghim",
        "history_unpin": "Bỏ ghim",
        "history_pin_too_large": "Chỉ ghim trên máy này. Mục này quá lớn để gửi sang máy khác.",
        "history_pin_too_many": "Chỉ ghim trên máy này. Các máy dùng chung tối đa 1.000 mục ghim.",
        "history_delete": "Xóa",
        "history_clear_all": "Xóa tất cả",
        "history_pinned": "Đã ghim",
        "history_from_local": "Từ máy này",
        "history_from_remote": "Từ thiết bị khác",
        "history_image": "Ảnh, {width} × {height}",
        "history_hint": "Enter để chép, Delete để xóa, Esc để đóng",
        "history_count.one": "{count} mục",
        "history_count.other": "{count} mục",
        "history_copied": "Đã chép. Bạn dán vào nơi cần dùng nhé.",
        "history_copy_failed": "Chưa chép được mục này. Bạn thử lại nhé.",
        "history_empty_title": "Chưa có gì ở đây",
        "history_empty_text": "Bạn cứ chép chữ hoặc ảnh như bình thường, nội dung sẽ hiện ở đây.",
        "history_off_title": "Lịch sử đang tắt",
        "history_off_text": "Bật “Lưu lịch sử” thì nội dung bạn chép sẽ hiện ở đây.",
        "history_no_match_title": "Không tìm thấy",
        "history_no_match_text": "Thử ít từ hơn hoặc từ khác. Bạn có thể gõ không dấu.",
        "history_memory_only": (
            "Lúc này app chưa lưu được lịch sử trên máy, nên mục mới chỉ giữ đến khi bạn thoát app."
        ),
        "history_clear_title": "Xóa tất cả lịch sử?",
        "history_clear_text": (
            "Mọi mục trên máy này sẽ bị xóa, kể cả mục đã ghim. Các máy khác giữ nguyên. Bạn không lấy lại được."
        ),
        "history_clear_failed": "Chưa xóa được hết các mục đã lưu. Bạn đóng bớt chương trình khác rồi thử lại.",
        "history_off_confirm_title": "Xóa luôn các mục cũ?",
        "history_off_confirm_text": (
            "Từ giờ nội dung mới không được lưu nữa. Bạn có thể xóa các mục đang có hoặc để lại."
        ),
        "history_off_delete": "Xóa luôn",
        "history_off_keep": "Để lại",
        "time_now": "vừa xong",
        "time_minutes.one": "{count} phút trước",
        "time_minutes.other": "{count} phút trước",
        "time_hours.one": "{count} giờ trước",
        "time_hours.other": "{count} giờ trước",
        "time_yesterday": "hôm qua",
        "time_days.one": "{count} ngày trước",
        "time_days.other": "{count} ngày trước",

        # Gửi tệp giữa các thiết bị
        "tray_files": "Gửi tệp…",
        "tray_files_sending": "Đang gửi tệp đến {device}",
        "tray_files_receiving": "Đang nhận tệp từ {device}",
        "tray_files_paused_sending": "Đang chờ mạng để gửi tiếp đến {device}",
        "tray_files_paused_receiving": "Đang chờ mạng để nhận tiếp từ {device}",
        "files_title": "Gửi tệp",
        "files_to": "Gửi đến",
        "files_connecting_title": "Đang kết nối với máy chủ…",
        "files_connecting_text": "Nếu chờ lâu, bạn kiểm tra mạng của máy này nhé.",
        "files_no_devices_title": "Chưa thấy thiết bị nào khác",
        "files_no_devices_text": (
            "Bạn mở ClipCascade bản mới nhất trên điện thoại hoặc máy tính kia rồi đăng nhập cùng tài khoản. "
            "Thiết bị đó sẽ tự hiện ở đây."
        ),
        "files_needs_update_title": "Máy chủ cần bản mới hơn",
        "files_needs_update_text": (
            "Máy chủ này chưa gửi được tệp giữa các thiết bị. Bạn nhờ người quản lý máy chủ cập nhật ClipCascade. "
            "Việc chép và dán vẫn như cũ."
        ),
        "files_sign_in_title": "Cần đăng nhập lại",
        "files_sign_in_text": (
            "Máy này đã bị đăng xuất nên chưa gửi tệp được. Bạn chọn “{menu}” trong menu ở khay."
        ),
        "files_choose": "Chọn tệp…",
        "files_choose_title": "Chọn tệp để gửi",
        "files_choose_folder": "Chọn thư mục…",
        "files_choose_folder_title": "Chọn thư mục để gửi",
        "files_picker_failed": "Không mở được cửa sổ chọn tệp. Bạn thử lại nhé.\n\nChi tiết: {error}",
        "files_chosen.one": "{number} tệp, {size}",
        "files_chosen.other": "{number} tệp, {size}",
        "files_none_chosen": "Chưa chọn tệp nào",
        "files_counting": "Đang đếm tệp…",
        "files_count.one": "{number} tệp",
        "files_count.other": "{number} tệp",
        "files_skipped.one": "Bỏ qua {number} mục vì là liên kết hoặc không đọc được.",
        "files_skipped.other": "Bỏ qua {number} mục vì là liên kết hoặc không đọc được.",
        "files_send": "Gửi",
        "files_transfers": "Đã gửi và nhận",
        "files_no_transfers": "Tệp bạn gửi và nhận sẽ hiện ở đây.",
        "files_clear": "Xóa mục đã xong",
        "files_open_folder": "Mở thư mục",
        "files_folder_failed": "Không mở được thư mục. Có thể thư mục đã bị chuyển đi hoặc bị xóa.",
        "files_receive": "Nhận tệp từ thiết bị của bạn",
        "files_this_device": "Máy này: {name}",
        "files_rename": "Đổi tên",
        "files_rename_title": "Tên của máy này",
        "files_rename_text": "Các thiết bị khác của bạn thấy tên này khi gửi tệp đến đây.",
        "files_name_more": "{name} và {count} tệp nữa",
        "files_folder_more.one": "{name} và {count} thư mục nữa",
        "files_folder_more.other": "{name} và {count} thư mục nữa",
        "files_send_to": "Gửi đến {device}",
        "files_receive_from": "Nhận từ {device}",
        "files_state.waiting": "đang chờ đến lượt",
        "files_state.asking": "đang chờ trả lời…",
        "files_state.connecting": "đang kết nối…",
        "files_state.counting": "đang đếm tệp…",
        "files_state.moving": "{done} / {total}",
        "files_state.paused": "đang chờ mạng, sẽ tự gửi tiếp",
        "files_state_count": "{finished} / {count} tệp",
        "files_waits": "chờ thêm tối đa {left}",
        "files_seconds.one": "{count} giây",
        "files_seconds.other": "{count} giây",
        "files_minutes.one": "{count} phút",
        "files_minutes.other": "{count} phút",
        "files_rate": "{size}/giây",
        "files_left_seconds": "còn {count} giây",
        "files_left_minutes": "còn {count} phút",
        "files_left_hours": "còn {hours} giờ {minutes} phút",
        "files_end.sent": "Đã gửi đến {device}",
        "files_end.saved": "Nhận từ {device}. Đã lưu vào {folder}",
        "files_end.cancelled_here": "Đã hủy",
        "files_end.cancelled_there": "{device} đã hủy",
        "files_end.failed_there": "{device} phải dừng lại. Bạn xem máy đó báo gì rồi gửi lại.",
        "files_end.connection": "Mất kết nối giữa chừng. Bạn kiểm tra mạng của cả hai máy rồi gửi lại.",
        "files_end.stalled": (
            "Đã 30 giây không có gì được truyền. Bạn kiểm tra mạng và xem hai máy có đang ngủ không rồi gửi lại."
        ),
        "files_end.no_answer": "{device} không trả lời. Bạn mở ClipCascade trên máy đó rồi gửi lại.",
        "files_end.signed_out": "Máy này đã bị đăng xuất nên việc chuyển tệp dừng lại. Bạn đăng nhập lại rồi thử lại.",
        "files_end.signed_out_there": "{device} đã bị đăng xuất nên việc chuyển tệp dừng lại.",
        "files_end.gone": "{device} không còn kết nối. Bạn mở ClipCascade trên máy đó rồi gửi lại.",
        "files_end.unreachable": (
            "Hai máy không nối được với nhau. Bạn cho cả hai vào cùng một Wi-Fi rồi gửi lại."
        ),
        "files_end.unreachable_limit": (
            "Hai máy không nối được với nhau, còn máy chủ chỉ chuyển giúp tối đa {limit}. "
            "Bạn cho cả hai vào cùng một Wi-Fi rồi gửi lại."
        ),
        "files_end.too_large": (
            "Máy chủ chỉ chuyển giúp tối đa {limit}. Bạn cho cả hai máy vào cùng một Wi-Fi rồi gửi lại."
        ),
        "files_end.used_up": (
            "Máy chủ đã chuyển hết mức cho phép của hôm nay hoặc tháng này. "
            "Bạn cho cả hai máy vào cùng một Wi-Fi rồi gửi lại."
        ),
        "files_end.declined_off": "{device} đang tắt nhận tệp. Bạn bật nhận tệp trên máy đó rồi gửi lại.",
        "files_end.declined_busy": "{device} đang nhận tệp khác. Bạn đợi xong rồi gửi lại.",
        "files_end.declined_invalid": (
            "{device} không nhận các tệp này. Bạn đổi tên tệp có ký tự lạ, hoặc cập nhật ClipCascade trên cả hai máy, "
            "rồi gửi lại."
        ),
        "files_end.space_there": "{device} không đủ chỗ trống. Bạn dọn bớt trên máy đó rồi gửi lại.",
        "files_end.space_here": "Máy này không đủ chỗ trống. Bạn dọn bớt rồi gửi lại.",
        "files_end.folder": "Không lưu được tệp vào {folder}. Bạn kiểm tra thư mục này có cho ghi tệp mới không.",
        "files_end.encryption": (
            "Hai máy khác nhau về mật khẩu hoặc mã hóa. Bạn đăng nhập lại trên cả hai với cùng mật khẩu "
            "và cùng lựa chọn trong Cài đặt nâng cao."
        ),
        "files_end.changed": "“{file}” bị thay đổi trong lúc gửi. Bạn gửi lại nhé.",
        "files_end.unreadable": (
            "Không mở được “{file}”. Bạn kiểm tra tệp còn đó và không bị chương trình khác giữ rồi gửi lại."
        ),
        "files_end.damaged": "Tệp đến nơi không còn nguyên vẹn nên không được giữ lại. Bạn gửi lại nhé.",
        "files_end.waited": "Đã chờ 10 phút mà vẫn chưa có mạng. Bạn kiểm tra mạng của cả hai máy rồi gửi lại.",
        "files_end.forgotten": "ClipCascade trên {device} đã mở lại nên không gửi tiếp được. Bạn gửi lại từ đầu nhé.",
        "files_end.empty": "Thư mục này không có tệp nào.",
        "files_end.too_many": (
            "Trong đó có quá nhiều tệp để gửi một lần, hoặc tên quá dài. Mỗi lần gửi được nhiều nhất 20.000 tệp. "
            "Bạn nén thư mục thành một tệp zip rồi gửi tệp đó."
        ),
        "files_end.too_deep": (
            "Trong đó có thư mục con lồng nhau quá sâu hoặc tên quá dài. "
            "Bạn nén thư mục thành một tệp zip rồi gửi tệp đó."
        ),
        "files_end.folders_there": (
            "{device} chưa nhận được thư mục. Bạn cập nhật ClipCascade trên máy đó, "
            "hoặc nén thư mục thành một tệp zip rồi gửi tệp đó."
        ),
        "files_end.folders_server": (
            "Máy chủ chưa hỗ trợ gửi thư mục. Bạn nhờ người quản lý máy chủ cập nhật ClipCascade, "
            "hoặc nén thư mục thành một tệp zip rồi gửi tệp đó."
        ),
        "files_some_sent.one": "Trước đó đã gửi xong {number} tệp.",
        "files_some_sent.other": "Trước đó đã gửi xong {number} tệp.",
        "files_some_saved.one": "Trước đó đã lưu xong {number} tệp.",
        "files_some_saved.other": "Trước đó đã lưu xong {number} tệp.",
        # Tệp máy chủ giữ giúp khi máy kia tắt (docs/v1/HELD.md, mục 7)
        "files_off": "Đang tắt",
        "files_off_all": "Hiện mọi máy đang tắt ({count})",
        "files_off_held": "Đang tắt, máy chủ giữ giúp tối đa 24 giờ",
        "files_off_how": "Tệp được mã hóa trên máy này. Máy chủ không đọc được, và xóa ngay khi {device} nhận xong.",
        "files_held_sending": "Đang gửi lên máy chủ",
        "files_held_waits": "Đang chờ {device} bật lên. Còn {hours} giờ.",
        "files_held_waits_on": "Đang chờ {device} nhận. Còn {hours} giờ.",
        "files_held_title": "Máy chủ đang giữ tệp",
        "files_held_while_off": "Gửi lúc máy này đang tắt",
        "files_held_cancel": "Hủy gửi",
        "files_held_unnamed": "Tệp đã gửi trước đó",
        "files_held_other_device": "Máy kia",
        "files_state.cancelling": "đang hủy…",
        "files_state.held_back": "đang chờ vì đồng bộ hoặc nhận tệp đang tạm dừng",
        "files_end.held_saved": "{device} đã nhận.",
        "files_end.held_expired": "{device} chưa nhận trong 24 giờ nên máy chủ đã xóa tệp. Hãy gửi lại.",
        "files_end.held_signed_out": "{device} đã đăng xuất nên không nhận được tệp này.",
        "files_end.held_unreadable": (
            "{device} không mở được tệp vì dùng khóa khác. Đăng xuất rồi đăng nhập lại trên máy "
            "đó."
        ),
        "files_end.held_damaged": "Tệp bị hỏng trên đường. Hãy gửi lại.",
        "files_end.held_full": (
            "Máy chủ đang giữ {used} trong mức {limit} của bạn. Hủy bớt tệp đang chờ hoặc link rồi thử "
            "lại."
        ),
        "files_end.held_too_large": "Tệp quá lớn. Máy chủ này giữ tối đa {limit} cho mỗi tài khoản.",
        "files_end.held_too_many": "Đang có quá nhiều lần gửi chờ ở máy chủ. Hủy bớt rồi thử lại.",
        "files_end.held_server_full": "Ổ đĩa của máy chủ gần đầy nên chưa nhận thêm được.",
        "files_end.held_used_up_day": "Hôm nay đã hết mức truyền qua máy chủ. Hãy thử lại ngày mai.",
        "files_end.held_used_up_month": "Tháng này đã hết mức truyền qua máy chủ. Hãy thử lại tháng sau.",
        "files_end.held_used_up_day_here": (
            "Hôm nay đã hết mức truyền qua máy chủ. Máy chủ vẫn giữ tệp, tệp sẽ tự về sau."),
        "files_end.held_used_up_month_here": (
            "Tháng này đã hết mức truyền qua máy chủ. Máy chủ vẫn giữ tệp, tệp sẽ tự về sau."),
        "files_end.held_cannot_take": "Cập nhật ClipCascade trên {device}, bật mã hóa ở đó, rồi mở app một lần để dùng được.",
        "files_end.held_off": (
            "Máy chủ này chưa bật việc giữ tệp. Người quản lý máy chủ bật bằng "
            "CC_HELD_FILES_ACCOUNT_MiB."
        ),
        "files_end.held_old_server": "Hãy cập nhật máy chủ để gửi được khi máy kia đang tắt.",
        "files_end.held_encryption": "Bật mã hóa để gửi được khi máy kia đang tắt.",
        "files_end.held_failed": "Chưa gửi được tệp lên máy chủ. Bạn kiểm tra mạng của máy này rồi gửi lại.",
        "files_end.held_gone": "Máy chủ không còn giữ tệp này. Bạn gửi lại từ {device} nhé.",
        "files_end.held_lost": "Máy chủ không còn giữ tệp này. Nếu {device} chưa nhận được thì bạn gửi lại nhé.",
        "files_end.held_space_here": (
            "Máy này không đủ chỗ trống. Bạn dọn bớt nhé. Máy chủ vẫn giữ tệp, lần kết nối sau tệp sẽ tự "
            "về."
        ),
        # Link tải và link nhận tệp (docs/v1/HELD.md, mục 6 và 7)
        "tray_links": "Link của tôi…",
        "tray_link_moving": "Đang gửi tệp lên máy chủ để tạo link",
        "tray_link_paused": "Đang chờ mạng để tạo link",
        "tray_links_wait.one": "Có người gửi tệp cho bạn",
        "tray_links_wait.other": "Có {count} lần gửi tệp chờ bạn nhận",
        "links_choice": "Tạo link tải…",
        "links_how": "Dành cho người không cài ClipCascade. Họ mở link bằng trình duyệt và tải tệp về.",
        "links_make": "Tiếp",
        "links_make_title": "Tạo link tải",
        "links_make_now": "Tạo link",
        "links_time_label": "Link dùng được trong",
        "links_time.3600": "1 giờ",
        "links_time.86400": "1 ngày",
        "links_time.604800": "7 ngày",
        "links_downloads_label": "Số lượt tải",
        "links_no_limit": "Không giới hạn",
        "links_anybody": "Ai có link này đều tải được. Chỉ gửi cho người bạn muốn.",
        "links_anybody_sends": "Ai có link này đều gửi được tệp cho bạn. Chưa có gì về máy này trước khi bạn bấm “Nhận”.",
        "links_here_only": "Máy chủ chạy trên chính máy này, nên link chỉ mở được ở đây.",
        "links_not_kept": (
            "Kho mật khẩu của máy không có hoặc đang khóa, nên app sẽ quên link này khi bạn thoát. "
            "Bạn chép link ngay nhé."
        ),
        "links_book_closed": (
            "Kho mật khẩu của máy không có hoặc đang khóa, nên chưa chép hay mở được link đã tạo ở đây trước đó. "
            "Bạn mở khóa hoặc bật kho rồi mở lại trang này."
        ),
        "links_making": "Tạo link tải",
        "links_made_title": "Link đã sẵn sàng",
        "links_made_text": "Mở “Link của tôi” để chép link của {name}.",
        "links_not_made_title": "Chưa tạo được link",
        "links_until": "Dùng được đến {clock} ngày {day}.",
        "links_copy": "Sao chép link",
        "links_copied": "Đã sao chép",
        "links_show": "Xem link",
        "links_code": "Mã QR",
        "links_mine": "Link của tôi",
        "links_none": "Chưa có link nào. Muốn tạo link tải, bạn đóng trang này, chọn tệp rồi chọn “Tạo link tải…”.",
        "links_receive": "Tạo link nhận tệp…",
        "links_receive_title": "Tạo link nhận tệp",
        "links_receive_how": "Người khác mở link bằng trình duyệt và gửi tệp về máy này. Họ không cần cài ClipCascade.",
        "links_receive_working": "Đang hỏi máy chủ…",
        "links_most_label": "Nhận tối đa",
        "links_all_room": "Hết mức ({size})",
        "links_download": "Link tải",
        "links_inbox": "Link nhận tệp",
        "links_inbox_elsewhere": "Link nhận tệp của máy khác",
        "links_elsewhere": "Link tạo trên máy khác",
        "links_lasts": "còn {left}",
        "links_hours.one": "{count} giờ",
        "links_hours.other": "{count} giờ",
        "links_days.one": "{count} ngày",
        "links_days.other": "{count} ngày",
        "links_downloads_left.one": "còn {count} lượt tải",
        "links_downloads_left.other": "còn {count} lượt tải",
        "links_no_downloads_left": "hết lượt tải",
        "links_takes_no_more": "không nhận thêm",
        "links_room": "đã nhận {used} / {most}",
        "links_waiting.one": "{count} lần gửi chờ bạn",
        "links_waiting.other": "{count} lần gửi chờ bạn",
        "links_state.deleting": "Đang xóa…",
        "links_state.expired": "Đã hết hạn.",
        "links_state.usedUp": "Đã hết lượt tải.",
        "links_state.lost": "Đã bị xóa, hoặc máy chủ không còn giữ.",
        "links_delete": "Xóa",
        "links_delete_title": "Xóa link nhận này?",
        "links_delete_text.one": "Tệp người khác đã gửi qua link mà bạn chưa nhận cũng bị xóa.",
        "links_delete_text.other": "{count} lần gửi qua link mà bạn chưa nhận cũng bị xóa.",
        "links_delete_all": "Xóa tất cả link",
        "links_delete_all_title": "Xóa tất cả link?",
        "links_delete_all_text": (
            "Mọi link tải và link nhận của tài khoản ngừng dùng được ngay, cả link tạo trên máy khác. "
            "Tệp bạn chưa nhận cũng bị xóa."
        ),
        "links_requests.one": "Chờ bạn nhận",
        "links_requests.other": "Chờ bạn nhận ({count})",
        "links_requests_all": "Hiện tất cả ({count})",
        "links_somebody": "người có link của bạn",
        "links_from": "Từ {name}",
        "links_careful": (
            "Tệp này đến từ người có link nhận của bạn, không phải từ máy của bạn. Chỉ nhận nếu bạn đang chờ."
        ),
        "links_accept": "Nhận",
        "links_decline": "Không nhận",
        "links_came": "Gửi qua link của bạn",
        "links_waits_title": "Có người gửi tệp cho bạn",
        "links_waits_text": "{sender}: {name}. Mở “Gửi tệp” trong ClipCascade để nhận hoặc từ chối.",
        "files_end.link_made": "Link đã sẵn sàng.",
        "files_end.link_old_server": "Hãy cập nhật máy chủ để tạo được link.",
        "files_end.link_off": (
            "Máy chủ này chưa bật link. Nếu đó là máy tính ở nhà bạn, hãy mở lại máy chủ bằng start-server.bat. "
            "Nếu không, người quản lý máy chủ đặt CC_LINKS_ENABLED=true."
        ),
        "files_end.link_too_large": "Tệp quá lớn. Mỗi link trên máy chủ này chứa tối đa {limit}.",
        "files_end.link_http": (
            "Người khác chưa mở được link từ máy chủ này, vì địa chỉ của nó là http://. Link cần máy chủ có HTTPS."
        ),
        "files_end.link_not_kept": (
            "Kho mật khẩu của máy không có hoặc đang khóa, nên sau này không mở được tệp gửi qua link nhận. "
            "Bạn mở khóa hoặc bật kho rồi thử lại."
        ),
        "files_end.link_too_many": "Bạn đang có 10 link nhận. Xóa bớt rồi thử lại.",
        "files_end.link_no_answer": "Máy chủ không trả lời. Bạn kiểm tra mạng của máy này rồi thử lại.",
        "files_end.link_over": "Link này không còn dùng được.",
        "files_end.link_gone": "Máy chủ không còn giữ tệp này. Bạn nhờ {device} gửi lại nhé.",
        "files_sent_title": "Đã gửi tệp",
        "files_not_sent_title": "Chưa gửi được tệp",
        "files_from_to.one": "“{name}” từ {device} nằm trong {folder}",
        "files_from_to.other": "{count} tệp từ {device} nằm trong {folder}",
        "save": "Lưu",
        "device_name": "Tên của máy này",
        "help_device_name": (
            "Các thiết bị khác của bạn thấy tên này khi gửi tệp đến đây. Để trống thì app dùng tên của máy tính."
        ),
        "help_files_receive": (
            "Dành cho tệp gửi bằng “Gửi tệp…”. Tệp tự lưu vào ClipCascade trong thư mục tải xuống, "
            "hoặc vào thư mục bạn đã chọn để lưu tệp nhận được. Tệp không đè lên tệp cũ và không tự mở."
        ),

        # Các thiết bị đang đăng nhập (gui/signed_in_window.py)
        "tray_devices": "Thiết bị đang đăng nhập…",
        "tray_sign_in_again": "Đăng nhập lại…",
        "devices_title": "Thiết bị đang đăng nhập",
        "devices_intro": "Thấy máy nào lạ hoặc không còn dùng nữa thì bạn đăng xuất máy đó ở đây.",
        "devices_loading": "Đang hỏi máy chủ…",
        "devices_alone": "Chưa có máy nào khác đăng nhập.",
        "devices_this": "Máy này",
        "devices_connected": "Đang kết nối",
        "devices_last_used": "Dùng gần nhất {time}",
        "devices_signed_in": "Đăng nhập {time}",
        "devices_today": "hôm nay lúc {time}",
        "devices_yesterday": "hôm qua lúc {time}",
        "devices_on_day": "ngày {day} lúc {time}",
        "devices_browser": "Trình duyệt",
        "devices_browser_on": "{browser} trên {system}",
        "devices_kind.windows": "Máy tính Windows",
        "devices_kind.mac": "Máy Mac",
        "devices_kind.linux": "Máy tính Linux",
        "devices_kind.android": "Máy Android",
        "devices_kind.computer": "Máy tính",
        "devices_unnamed.windows": "Máy tính Windows",
        "devices_unnamed.mac": "Máy Mac",
        "devices_unnamed.linux": "Máy tính Linux",
        "devices_unnamed.android": "Máy Android",
        "devices_unnamed.computer": "Máy tính chưa rõ tên",
        "devices_unnamed.unknown": "Thiết bị chưa rõ tên",
        "devices_show_all": "Hiện cả {count} thiết bị",
        "devices_sign_out": "Đăng xuất máy này",
        "devices_sign_out_others": "Đăng xuất mọi máy khác",
        "devices_ask": "Đăng xuất {name}?",
        "devices_ask_text": (
            "Máy đó ngừng đồng bộ ngay và phải đăng nhập lại mới dùng tiếp được. Lịch sử sao chép, mẫu câu và khóa "
            "mã hóa cũ vẫn còn trên máy đó. Nếu bạn bị mất máy, hãy đổi mật khẩu nữa."
        ),
        "devices_ask_others": "Đăng xuất mọi máy khác?",
        "devices_ask_others_text": (
            "Chỉ máy tính này còn đăng nhập. Các máy kia ngừng đồng bộ ngay và phải đăng nhập lại mới dùng tiếp được. "
            "Lịch sử sao chép, mẫu câu và khóa mã hóa cũ vẫn còn trên các máy đó. Nếu bạn bị mất máy, hãy đổi mật khẩu nữa."
        ),
        "devices_done": "Đã đăng xuất {name}.",
        "devices_done_others": "Đã đăng xuất mọi máy khác.",
        "devices_lost": "Nếu bạn bị mất máy, hãy đổi mật khẩu nữa, vì khóa mã hóa cũ vẫn còn trên máy đó.",
        "devices_change_password": "Đổi mật khẩu trên trang web",
        "devices_no_browser": "Chưa mở được trình duyệt. Bạn mở địa chỉ máy chủ trong trình duyệt để đổi mật khẩu.",
        "devices_error.connection": "Máy chủ không trả lời. Bạn kiểm tra mạng rồi thử lại.",
        "devices_error.server": "Máy chủ chưa làm được việc này. Bạn thử lại sau ít phút.",
        "devices_error.needs_update": "Máy chủ đang dùng bản cũ nên chưa có danh sách này. Bạn cập nhật máy chủ trước.",
        "devices_error.sign_in": "Máy tính này đã bị đăng xuất. Bạn chọn “{menu}” trong menu ở khay.",

        # Thêm điện thoại bằng mã QR
        "tray_link": "Thêm điện thoại…",
        "tray_share": "Chia sẻ với người khác…",
        "link_title": "Thêm điện thoại",
        "link_step.1": "Mở ClipCascade trên điện thoại rồi bấm “Quét mã”, hoặc dùng camera của điện thoại.",
        "link_step.2": "Nếu có trang web hiện ra, bấm “Mở ClipCascade” ở đó.",
        "link_step.3": "Khi hai máy hiện cùng một số, quay lại đây và bấm “Cho vào”.",
        "link_same_wifi": "Điện thoại cần dùng cùng Wi-Fi với máy này.",
        "link_cancelled": "Điện thoại đã hủy. Đây là mã mới.",
        "link_starting": "Đang tạo mã…",
        "link_renewing": "Đang tạo mã mới…",
        "link_time_left": "Mã này còn dùng được {time}",
        "link_new_code": "Tạo mã mới",
        "link_claimed_title": "Có điện thoại muốn đăng nhập",
        "link_unnamed": "Điện thoại chưa có tên",
        "link_question": "Điện thoại của bạn có hiện số này không?",
        "link_what_it_gets": (
            "Điện thoại được cho vào sẽ dùng tài khoản của bạn và thấy những gì bạn sao chép. "
            "Nếu hai số khác nhau thì đừng cho vào."
        ),
        "link_let_in": "Cho vào",
        "link_not_mine": "Không phải máy của tôi",
        "link_approved_title": "Điện thoại đang đăng nhập…",
        "link_approved_text": "Bạn để cửa sổ này mở thêm vài giây nhé.",
        "link_done_title": "Điện thoại đã đăng nhập xong",
        "link_done_text": "{name} đang dùng tài khoản của bạn. Bạn sao chép ở máy này rồi dán ở máy kia.",
        "link_end_title.expired": "Mã đã hết hạn",
        "link_end_text.expired": "Khi có sẵn điện thoại trong tay, bạn tạo mã mới rồi quét.",
        "link_end_title.refused": "Đã từ chối",
        "link_end_text.refused": (
            "Máy đó không vào được tài khoản của bạn. Để thêm điện thoại của mình, bạn tạo mã mới rồi quét."
        ),
        "link_end_title.left": "Điện thoại không còn chờ nữa",
        "link_end_text.left": (
            "Có thể trên điện thoại đã bấm hủy, hoặc đã quá 1 phút. Bạn tạo mã mới rồi quét lại nhé."
        ),
        "link_end_title.not_finished": "Điện thoại chưa đăng nhập xong",
        "link_end_text.not_finished": (
            "Bạn xem lại điện thoại. Nếu máy đó vẫn chưa đăng nhập, bạn tạo mã mới rồi quét lại."
        ),
        "link_end_title.connection": "Máy chủ không trả lời",
        "link_end_text.connection": (
            "Bạn kiểm tra mạng của máy này và xem máy chủ có đang bật không, rồi thử lại."
        ),
        "link_end_title.server": "Máy chủ đang gặp lỗi",
        "link_end_text.server": "Bạn thử lại sau vài phút, hoặc báo cho người quản lý máy chủ.",
        "link_end_title.busy": "Đang có quá nhiều mã",
        "link_end_text.busy": "Máy chủ đang chờ nhiều điện thoại cùng lúc. Bạn đợi vài phút rồi thử lại.",
        "link_end_title.no_network": "Máy này chưa có mạng",
        "link_end_text.no_network": "Bạn nối máy này vào Wi-Fi mà điện thoại đang dùng, rồi thử lại.",
        "link_end_title.needs_update": "Máy chủ cần bản mới hơn",
        "link_end_text.needs_update": (
            "Máy chủ này chưa cho điện thoại đăng nhập bằng mã. Bạn nhờ người quản lý cập nhật ClipCascade trên "
            "máy chủ. Trong lúc chờ, bạn đăng nhập trên điện thoại bằng địa chỉ máy chủ và mật khẩu."
        ),

        # Tạm dừng, và những gì chỉ ở lại máy này
        "tray_pause": "Tạm dừng",
        "pause_minutes": "{count} phút",
        "pause_open_end": "Đến khi tôi bật lại",
        "tray_resume": "Tiếp tục đồng bộ",
        "tray_arrived": "Nhận khi tạm dừng: {count} mục…",
        "pause_status": "Tạm dừng đến {time}",
        "pause_status_open_end": "Tạm dừng đến khi bạn bật lại",
        "pause_left.one": "còn {count} phút",
        "pause_left.other": "còn {count} phút",
        "pause_left_short": "còn chưa đến 1 phút",
        "pause_kept.one": "{count} mục đã đến, đang nằm trong lịch sử.",
        "pause_kept.other": "{count} mục đã đến, đang nằm trong lịch sử.",
        "pause_lost.one": "{count} mục đã đến nhưng không giữ lại được.",
        "pause_lost.other": "{count} mục đã đến nhưng không giữ lại được.",
        "pause_text": "Đang tạm dừng đồng bộ, {left}.",
        "pause_text_open_end": "Đang tạm dừng đồng bộ đến khi bạn bật lại.",
        "pause_resume": "Tiếp tục",
        "pause_not_saved": (
            "Đã tạm dừng, nhưng app chưa ghi nhớ được. Nếu mở lại app, đồng bộ sẽ chạy lại."
        ),
        "pause_over_title": "Đồng bộ đã bật lại",
        "pause_over_text": "Từ giờ, nội dung bạn chép sẽ lại được gửi sang các máy khác.",
        "status_and_pause": "{status} · {pause}",
        "tray_just_copied": "Nội dung tôi chép",
        "tray_just_copied_armed": "Nội dung tôi chép (lần tới không gửi)",
        "tray_hold_next": "Không gửi lần chép tới",
        "tray_plain_text": "Bỏ định dạng nội dung vừa chép",
        "tray_clean_link": "Làm sạch link vừa chép…",
        "tray_programs": "Chương trình không đồng bộ…",
        "hold_files_title": "Không gửi tệp",
        "hold_files_text": "Các tệp bạn vừa chép chỉ ở trên máy này, đúng như bạn chọn.",
        "plain_title": "Đã bỏ định dạng",
        "plain_text": "Chỉ còn lại chữ. Bạn dán được rồi.",
        "plain_not_title": "Không có gì thay đổi",
        "plain_not.image": "Nội dung vừa chép là ảnh, không có chữ để giữ lại.",
        "plain_not.files": "Nội dung vừa chép là tệp. Chỉ chữ mới có định dạng để bỏ.",
        "plain_not.private": "Một chương trình đánh dấu nội dung vừa chép là riêng tư, nên app không đụng tới.",
        "plain_not.busy": "Chương trình khác đang dùng bảng nhớ tạm. Bạn đợi một chút rồi thử lại.",
        "plain_not.empty": "Chưa có gì để xử lý. Bạn chép một đoạn chữ trước nhé.",

        # Làm sạch link
        "link_title_clean": "Làm sạch link",
        "link_old": "Trước",
        "link_new": "Sau",
        "link_gone": "Phần bỏ đi: {names}",
        "link_copy_clean": "Chép link sạch",
        "link_nothing_title": "Không có gì để làm sạch",
        "link_nothing": "Link này không có phần theo dõi nào mà app biết, nên app giữ nguyên.",
        "link_none": "Nội dung vừa chép không phải là một link. Bạn chép riêng link rồi thử lại.",

        # Lọc, hoàn tác, và nội dung có thể nhạy cảm
        "filter.all": "Tất cả",
        "filter.text": "Chữ",
        "filter.link": "Link",
        "filter.image": "Ảnh",
        "filter.pinned": "Đã ghim",
        "filter_keys": "Alt+← và Alt+→ để đổi bằng bàn phím",
        "filter_none_title": "Không có mục nào",
        "filter_none_text": "Bạn đang chỉ xem “{filter}”.",
        "filter_off": "Xem tất cả",
        "deleted": "Đã xóa.",
        "undo": "Hoàn tác",
        "undo_late": "Đã quá lúc hoàn tác, mục này không lấy lại được.",
        "sensitive_name.otp": "Có thể là mã OTP",
        "sensitive_name.card": "Có thể là số thẻ",
        "sensitive_name.key": "Có thể là khóa bí mật",
        "sensitive_left.one": "Tự xóa sau {count} phút",
        "sensitive_left.other": "Tự xóa sau {count} phút",
        "sensitive_left_short": "Tự xóa trong chưa đầy 1 phút",
        "item_show": "Hiện",
        "item_hide": "Ẩn lại",
        "item_not_sensitive": "Không phải nội dung nhạy cảm",
        "item_is_ordinary": "Từ giờ mục này như mọi mục khác.",
        "sensitive_setting": "Nội dung có thể nhạy cảm",
        "sensitive_choice.hide": "Gửi, và xóa khỏi lịch sử sau 10 phút",
        "sensitive_choice.skip": "Không gửi, không lưu",
        "sensitive_choice.normal": "Như nội dung khác",
        "sensitive_limits": (
            "App nhận ra mã OTP, số thẻ và khóa bí mật qua cách viết, nên có lúc bỏ sót hoặc nhầm. Những gì bạn đã dán "
            "ở nơi khác hoặc đã sang máy khác thì app không xóa được."
        ),
        "tray_send_withheld": "Vẫn gửi nội dung vừa chép",
        "notify_withheld": "Không gửi, không lưu",
        "notify_withheld_message": "{kind}. Nếu vẫn muốn gửi, bạn mở menu của ClipCascade rồi chọn “{entry}”.",
        "withheld_sent_title": "Đã gửi",
        "withheld_gone_title": "Chưa gửi gì",
        "withheld_gone": "Bảng nhớ tạm đã có nội dung khác. Bạn chép lại rồi thử lần nữa.",

        # Lấy chữ từ ảnh
        "read_title": "Chữ trong ảnh",
        "read_working": "Đang đọc chữ trong ảnh, ngay trên máy này…",
        "read_stop": "Dừng",
        "read_check": "Chữ đọc từ ảnh có thể sai. Bạn kiểm tra lại số tiền, số điện thoại và tên nhé.",
        "read_nothing": "Không thấy chữ nào trong ảnh này.",
        "read_slow": "Đọc ảnh này mất hơn 30 giây nên app đã dừng.",
        "read_failed": "Chưa đọc được ảnh này.",
        "read_gone": "Ảnh này không còn trong lịch sử.",

        # Mẫu câu
        "tab_history": "Lịch sử",
        "tab_snippets": "Mẫu câu",
        "snippets_new": "Mẫu câu mới",
        "snippets_empty_title": "Chưa có mẫu câu nào",
        "snippets_empty_text": (
            "Lưu những đoạn bạn hay dùng, ví dụ địa chỉ hoặc câu trả lời. "
            "Mẫu câu nằm trên máy này, xóa lịch sử cũng không mất."
        ),
        "snippets_hint": "Chỉ trên máy này. Enter để chép, Tab về lịch sử",
        "snippets_count.one": "{count} mẫu câu",
        "snippets_count.other": "{count} mẫu câu",
        "snippets_state_title.no_store": "Máy này chưa lưu được mẫu câu",
        "snippets_state_text.no_store": (
            "Kho mật khẩu của máy không có hoặc đang khóa, nên app chưa lưu mẫu câu an toàn được. "
            "Bạn mở khóa hoặc bật kho rồi thử lại."
        ),
        "snippets_state_title.key_lost": "Không mở được mẫu câu cũ",
        "snippets_state_text.key_lost": (
            "Khóa để mở mẫu câu không còn trong kho mật khẩu của máy. Nếu kho đang khóa hoặc vừa bị đổi, bạn thử lại. "
            "Bạn cũng có thể tạo danh sách mới, tệp cũ vẫn được giữ."
        ),
        "snippets_state_title.damaged": "Không mở được mẫu câu cũ",
        "snippets_state_text.damaged": "Tệp bị hỏng. Bạn có thể tạo danh sách mới, tệp cũ vẫn được giữ.",
        "snippets_state_title.newer": "Mẫu câu do bản ClipCascade mới hơn lưu",
        "snippets_state_text.newer": "Bạn cài bản mới nhất để xem. App không thay đổi gì trong đó.",
        "snippets_state_title.busy": "Lúc này chưa dùng được mẫu câu",
        "snippets_state_text.busy": (
            "Bạn xem ổ đĩa có đầy không và ClipCascade có đang mở hai lần không, rồi thử lại."
        ),
        "snippets_start_again": "Tạo danh sách mới",
        "snippets_clear_title": "Xóa tất cả mẫu câu?",
        "snippets_clear_text": "Mọi mẫu câu trên máy này sẽ bị xóa và bạn không lấy lại được. Lịch sử sao chép vẫn còn.",
        "snippet_edit": "Sửa",
        "snippet_edit_title": "Sửa mẫu câu",
        "snippet_title_label": "Tên (không bắt buộc)",
        "snippet_text_label": "Nội dung",
        "snippet_text_help": (
            "{{ngày}}, {{giờ}}, {{date}} và {{time}} tự điền. Với từ khác trong ngoặc nhọn, ví dụ {example}, "
            "app hỏi bạn khi dùng. Muốn có dấu ngoặc nhọn thì gõ {{{{."
        ),
        "snippet_example": "tên",
        "snippet_save": "Lưu",
        "snippet_unsaved": "Bạn chưa lưu. Bấm Esc lần nữa để bỏ.",
        "snippet_error.empty": "Bạn viết nội dung trước nhé.",
        "snippet_error.long": "Tên dài tối đa 80 ký tự, nội dung tối đa 10.000 ký tự.",
        "snippet_error.full": "Đã có 500 mẫu câu. Bạn xóa bớt một mẫu không còn dùng.",
        "snippet_error.gone": "Mẫu câu này không còn nữa.",
        "snippet_too_long": "Đoạn này dài hơn 10.000 ký tự nên không lưu thành mẫu câu được.",
        "snippet_saved": "Đã lưu",
        "snippet_delete_title": "Xóa mẫu câu này?",
        "snippet_delete_text": "“{name}” sẽ bị xóa khỏi máy này. Bạn không lấy lại được.",
        "snippet_asks": "Cần điền: {names}",
        "snippet_up": "Chuyển lên",
        "snippet_down": "Chuyển xuống",
        "snippet_fill_title": "Điền rồi chép",
        "snippet_preview": "Nội dung sẽ chép",

        # Menu của một mục
        "item_more": "Khác",
        "item_copy": "Sao chép",
        "item_send": "Gửi đi",
        "item_clean_link": "Làm sạch link…",
        "item_to_snippet": "Lưu thành mẫu câu…",
        "item_read_image": "Lấy chữ từ ảnh…",
        "item_sent": "Đã gửi sang các máy khác của bạn.",
        "item_not_sent": "Chưa gửi được. Bạn kiểm tra xem đã kết nối và đã bật gửi chưa.",
        "history_here": "Chỉ trên máy này",
        "history_while_paused": "Nhận khi tạm dừng",

        # Chương trình không đồng bộ
        "programs_title": "Chương trình không đồng bộ",
        "programs_text": (
            "Nội dung bạn chép trong các chương trình này ở lại trên máy. Đôi khi máy không cho biết bạn chép từ "
            "chương trình nào, khi đó nội dung vẫn được đồng bộ như thường."
        ),
        "programs_empty": "Chưa có chương trình nào. Bạn thêm ở dưới.",
        "programs_add": "Thêm",
        "programs_type": "Chọn chương trình đang chạy hoặc gõ tên",
        "programs_keep": "Vẫn lưu trong lịch sử",
        "programs_full": "Danh sách đã đầy. Bạn bỏ bớt một chương trình không còn cần.",
        "programs_remove": "Bỏ",

        # Khóa riêng của tài khoản
        "tray_move_key": "Chuyển sang khóa mới…",
        "tray_not_encrypted": "Không mã hóa: máy chủ đọc được nội dung bạn chép.",
        "status_server_older": "Máy chủ cần cập nhật",
        "account_move_title": "Chuyển sang khóa mới?",
        "account_move_text": (
            "Nội dung bạn chép sẽ được bảo vệ tốt hơn, và bạn đặt một mật khẩu mới. Các máy khác sẽ bị đăng xuất và "
            "phải đăng nhập lại một lần. Hãy cập nhật app trên các máy đó trước, vì bản cũ sẽ báo sai mật khẩu dù bạn "
            "gõ đúng. Trang web sẽ không còn ô gửi chữ, và không tắt mã hóa được nữa. Lịch sử và tệp vẫn còn nguyên."
        ),
        "account_old_protection": "Tài khoản này còn dùng cách bảo vệ cũ.",
        "account_current_password": "Mật khẩu hiện tại",
        "account_new_password": "Mật khẩu mới",
        "account_new_password_again": "Gõ lại mật khẩu mới",
        "account_make_password": "Tạo mật khẩu giúp mình",
        "account_password_made": "Hãy ghi mật khẩu này lại. Trên điện thoại, bạn quét mã QR thì không phải gõ.",
        "account_move_now": "Chuyển ngay",
        "account_moved": "Tài khoản đã dùng khóa mới. Bạn đăng nhập lại trên các máy khác nhé.",
        "account_moved_earlier": (
            "Lần chuyển trước đã thành công, nên mật khẩu đúng là mật khẩu bạn đặt lần đó, không phải mật khẩu vừa gõ. "
            "Hãy dùng mật khẩu đó để đăng nhập trên các máy khác."),
        "account_moved_elsewhere": (
            "Một máy khác vừa chuyển tài khoản. Đăng nhập bằng mật khẩu đã đặt trên máy đó."
        ),
        "account_making_key": "Đang tạo khóa. Máy cũ có thể mất khoảng một phút, đừng đóng app.",
        "account_move_unknown": (
            "Máy chủ chưa trả lời nên chưa biết tài khoản đã chuyển xong chưa. Bạn kiểm tra mạng rồi thử lại. "
            "Trong lúc đó hãy giữ cả hai mật khẩu."
        ),
        "account_changed": (
            "Bạn cần đăng nhập lại. Mật khẩu hoặc khóa của tài khoản đã đổi, nên máy này tạm ngừng đồng bộ."
        ),
        "account_ask.older_way": (
            "Máy này từng dùng khóa mới với tên đăng nhập này, nhưng máy chủ lại nói tài khoản dùng cách cũ. Chỉ tiếp "
            "tục nếu đây là một máy chủ khác, hoặc máy chủ vừa được khôi phục hay vừa đặt lại mật khẩu. Hãy dùng mật "
            "khẩu của lúc sao lưu. Mật khẩu đặt sau đó không còn đúng."
        ),
        "account_ask.first_on_http": (
            "Máy chủ nói tài khoản này dùng cách đăng nhập cũ. Địa chỉ này là http://, nên người khác trong cùng mạng "
            "có thể giả câu trả lời đó để dò mật khẩu. Nếu bạn đã chuyển tài khoản sang khóa mới thì đừng tiếp tục."
        ),
        "account_ask.new_password": (
            "Máy chủ đang dùng lại một khóa cũ, có thể vì vừa được khôi phục từ bản sao lưu. Hãy đặt mật khẩu mới để "
            "máy đã mất hoặc đã bỏ không đọc được nội dung của bạn."
        ),
        "account_ask.new_key": (
            "Mật khẩu đúng, nhưng không mở được khóa của tài khoản trên máy chủ. Bạn có thể tạo khóa mới. Không mất dữ "
            "liệu nào, chỉ cần đăng nhập lại trên các máy khác."
        ),
        "account_yes.older_way": "Vẫn đăng nhập",
        "account_yes.first_on_http": "Vẫn đăng nhập",
        "account_yes.new_password": "Đặt mật khẩu mới",
        "account_yes.new_key": "Tạo khóa mới",
        "account_field.wrong": "Mật khẩu hiện tại chưa đúng. Hãy gõ lại.",
        "account_field.missing": "Hãy gõ mật khẩu hiện tại.",
        "account_field.same": "Hãy chọn mật khẩu khác với mật khẩu hiện tại.",
        "account_field.characters": "Mật khẩu có ký tự không dùng được.",
        "account_field.short": "Cần ít nhất 10 ký tự.",
        "account_field.long": "Nhiều nhất 200 ký tự.",
        "account_field.common": "Mật khẩu này hay gặp nên dễ bị đoán. Hãy chọn mật khẩu khác.",
        "account_field.different": "Hai mật khẩu không giống nhau. Hãy gõ lại.",
        "account_easy_to_mistype": "Mật khẩu có dấu hoặc dấu cách ở đầu, cuối dễ gõ nhầm trên máy khác.",
        "login_error.wait": "Bạn đã thử sai quá nhiều lần. Thử lại sau {minutes} phút.",
        "login_error.earlier_password": (
            "Mật khẩu mới bạn đặt lúc nãy đã được nhận, không phải mật khẩu vừa gõ. Hãy đăng nhập bằng mật khẩu đó."),
        "login_error.asked_too_often": "Mạng này vừa hỏi quá nhiều lần. Thử lại sau một phút.",
        "notify_account_changed": "Bạn cần đăng nhập lại",
        "notify_account_changed_message": (
            "Mật khẩu hoặc khóa của tài khoản đã đổi, nên máy này tạm ngừng đồng bộ. Bạn chọn “{menu}” trong menu ở khay."
        ),
        "notify_server_older": "Máy chủ cần cập nhật",
        "notify_server_older_message": (
            "Máy chủ này đang chạy bản cũ, chưa hiểu khóa mới của tài khoản. Hãy cập nhật máy chủ."
        ),
        "notify_other_key": (
            "Máy kia đang dùng khóa khác nên chưa đọc được nội dung. Bạn đăng xuất rồi đăng nhập lại trên máy đó."
        ),
        "notify_account_moved": "Tài khoản đã dùng khóa mới",
        "notify_account_moved_message": "Bạn đăng nhập lại trên các máy khác nhé.",

        # Phím tắt, và dán từ lịch sử (gui/hotkey_settings.py)
        "tray_hotkeys": "Phím tắt…",
        "hotkeys_title": "Phím tắt",
        "hotkeys_text": "Dùng được trong mọi chương trình. Muốn đổi thì chọn ô rồi nhấn tổ hợp phím mới.",
        "hotkey_history": "Mở lịch sử sao chép",
        "hotkey_plain": "Bỏ định dạng nội dung vừa chép",
        "hotkey_off": "Đang tắt",
        "hotkey_turn_off": "Tắt",
        "hotkey_use": "Dùng {hotkey}",
        "hotkey_press": "Nhấn tổ hợp phím mới. Backspace để tắt, Esc để giữ như cũ.",
        "hotkey_saved": "Đã lưu: {hotkey}.",
        "hotkey_saved_off": "Đã tắt phím này.",
        "hotkey_types": (
            "Đã lưu: {hotkey}. Nhưng bàn phím của bạn dùng tổ hợp này để gõ {character}, và từ giờ không gõ được nữa. "
            "Nếu cần ký tự đó thì bạn chọn tổ hợp khác."
        ),
        "hotkey_not_working": "Chương trình khác đang dùng {hotkey} nên phím này chưa chạy. Bạn chọn tổ hợp khác nhé.",
        "hotkey_problem.key": "Không dùng được phím này. Bạn chọn một chữ cái, chữ số hoặc F1 đến F24.",
        "hotkey_problem.modifier": "Nhấn cùng với Ctrl, Alt hoặc Win, ví dụ Ctrl+Alt+{letter}.",
        "hotkey_problem.common": (
            "Nhiều chương trình đã dùng {hotkey}. Bạn thêm một phím nữa, ví dụ Ctrl+Alt+{letter}. Phím cũ vẫn giữ nguyên."
        ),
        "hotkey_problem.same": "Phím tắt kia đã là {hotkey}. Phím cũ vẫn giữ nguyên.",
        "hotkey_problem.taken": "Chương trình khác đang dùng {hotkey}. Phím cũ vẫn giữ nguyên.",
        "hotkey_problem.not_saved": "Chưa lưu được {hotkey}. Phím cũ vẫn giữ nguyên, bạn thử lại nhé.",
        "paste_on_enter": "Nhấn Enter trong lịch sử là dán luôn",
        "help_paste_on_enter": (
            "Khi bạn mở lịch sử bằng phím tắt, Enter sẽ dán vào chương trình bạn đang dùng. "
            "Ctrl+Enter thì chỉ chép."
        ),
        "history_hint_paste": "Enter để dán, Ctrl+Enter để chỉ chép, Esc để đóng",
        "snippets_hint_paste": "Chỉ trên máy này. Enter để dán, Ctrl+Enter để chỉ chép",
        "item_paste": "Dán",
        "paste_not.by_hand": "Đã chép. Bấm Ctrl+V để dán.",
        "paste_not.lines": (
            "Đã chép. Nội dung này có nhiều dòng, và cửa sổ lệnh có thể chạy ngay từng dòng. "
            "Nếu đúng ý bạn thì bấm Ctrl+V."
        ),
        "paste_not.changed": "Bảng nhớ tạm vừa đổi nên app chưa dán. Bạn chọn lại mục đó nhé.",

        # Tệp báo lỗi (utils/fault_report.py)
        "tray_report": "Tạo tệp báo lỗi…",
        "report_make": "Tạo tệp báo lỗi…",
        "report_title": "Tệp báo lỗi",
        "report_text": (
            "Khi ClipCascade chạy không đúng, bạn lưu tệp này rồi đưa cho người giúp bạn. "
            "Mọi thứ trong tệp đều hiện ở đây. App không tự gửi đi đâu.\n\n"
            "Trong tệp không có: nội dung bạn chép, tên tệp, mẫu câu, tài khoản, mật khẩu và địa chỉ máy chủ."
        ),
        "report_save": "Lưu…",
        "report_waiting": "Đang chuẩn bị…",
        "report_saved": "Đã lưu. Giờ bạn tự gửi tệp này được rồi.",
        "report_not_saved": "Không lưu được vào đó. Bạn chọn thư mục khác nhé.",
        "report_failed": "Chưa tạo được tệp. Bạn đóng cửa sổ này rồi thử lại.",
        "report_file_name": "ClipCascade-bao-loi",

        # Trong app có gì và giấy phép của chúng (utils/licences.py)
        "tray_licences": "Giấy phép…",
        "licences_title": "Giấy phép",
        "licences_text": (
            "ClipCascade là phần mềm tự do theo giấy phép GPL-3.0. Bản này dựa trên ClipCascade của Sathvik Rao Poladi "
            "và đã được sửa đổi. Bên dưới là mọi phần có trong app, kèm nguyên văn giấy phép của từng phần."
        ),
        "licences_source": "Mã nguồn của bản này",
        "licences_original": "Dự án gốc",
        "licences_missing": "Thiếu tệp giấy phép. Bạn có thể đọc ở trang mã nguồn của bản này.",

        "text_files": "Tệp văn bản",
        "report_part.version": "Phiên bản",
        "report_part.system": "Hệ thống",
        "report_part.language": "Ngôn ngữ",
        "report_part.settings": "Cài đặt",
        "report_part.connection": "Kết nối",
        "report_part.errors": "Lỗi gần đây",
        "report_part.permissions": "Quyền",
        "report_part.room": "Ổ đĩa còn trống",
        "report_part.log": "Nhật ký của app, đã lọc",
        "report_on": "bật",
        "report_off": "tắt",
        "report_none": "không có",
        "report_server": "máy chủ: {scheme}, {place}, {port}",
        "report_place.home": "mạng trong nhà",
        "report_place.internet": "Internet",
        "report_place.this_computer": "chính máy này",
        "report_port.usual": "cổng thường dùng",
        "report_port.another": "cổng khác",
        "report_store.yes": "kho mật khẩu của máy: dùng được",
        "report_store.no": "kho mật khẩu của máy: không dùng được",
        "report_hotkey.yes": "{name}: chạy được",
        "report_hotkey.no": "{name}: chương trình khác đang dùng",
        "report_hotkey.off": "{name}: đang tắt",
        "report_room.less": "ít hơn {size}",
        "report_room.more": "hơn {size}",
        "report_room.unknown": "không rõ",
    },
}

_language = "en"


def system_language():
    """Vietnamese if the computer uses it, otherwise English."""
    names = []
    try:
        if sys.platform == "win32":
            import ctypes
            kernel32 = ctypes.windll.kernel32
            # Many people in Vietnam keep Windows in English with Vietnamese
            # regional formats, so either one counts.
            if kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x2A:  # LANG_VIETNAMESE
                return "vi"
            buffer = ctypes.create_unicode_buffer(85)
            if kernel32.GetUserDefaultLocaleName(buffer, len(buffer)):
                names.append(buffer.value)
        elif sys.platform == "darwin":
            from Foundation import NSLocale
            names.extend(str(name) for name in list(NSLocale.preferredLanguages())[:1])
        else:
            # The first variable that is set decides, as for other programs.
            names.extend([
                value for value in (
                    os.environ.get(name) for name in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE")
                ) if value
            ][:1])
    except Exception as error:
        logging.warning("Could not detect the system language (%s)", type(error).__name__)
    return "vi" if any(re.split("[-_.:]", name.lower())[0] == "vi" for name in names) else "en"


def resolve_language(preference):
    return preference if preference in LANGUAGES else system_language()


# The terminal app has another menu, in English only, and no history (cli/tray.py).
TERMINAL_WORDS = {
    "tray_logout": "Logoff and Quit",
    "tray_sign_in_again": "Logoff and Quit",
    "notify_sign_in_needed_message": "Perhaps you did it on another device, or changed the password. "
                                     "Choose “{menu}” in the menu, then start ClipCascade again.",
}


def use_terminal_words():
    STRINGS["en"].update(TERMINAL_WORDS)


def set_language(preference):
    """Apply auto, en or vi. Text already on screen changes when it is drawn again."""
    global _language
    _language = resolve_language(preference)
    return _language


def current_language():
    return _language


def t(key, **values):
    text = STRINGS[_language][key]
    return text.format(**values) if values else text


def tn(key, count, **values):
    """Text for a count; English needs a different word for one."""
    return t(f"{key}.{'one' if count == 1 else 'other'}", count=count, **values)
