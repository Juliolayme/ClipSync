"""Let only the current user open a file that holds login data."""
import logging
import os

FILE_PERSISTENT_ACLS = 0x8


def restrict_to_current_user(path):
    """Call this while the file is still empty. Raises when the protection cannot be set."""
    if os.name == "posix":
        os.chmod(path, 0o600)
        return
    import ntsecuritycon
    import win32api
    import win32file
    import win32security

    volume = win32file.GetVolumePathName(os.path.abspath(path))
    if not win32api.GetVolumeInformation(volume)[3] & FILE_PERSISTENT_ACLS:
        # A FAT or exFAT drive, usually a USB stick, has no permissions at all.
        logging.warning("The drive of the ClipCascade folder cannot limit who opens the DATA file")
        return
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    user = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    acl = win32security.ACL()
    acl.AddAccessAllowedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, user)
    # "Protected" drops what the folder would pass on, such as access for other users.
    win32security.SetNamedSecurityInfo(
        path, win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
        None, None, acl, None)
