"""Files that belong to one user of a computer that others use too."""
import logging
import os

FILE_PERSISTENT_ACLS = 0x8


def _has_permissions(path):
    """False on a FAT or exFAT drive, usually a USB stick, where files have neither owner nor permissions."""
    import win32api
    import win32file

    volume = win32file.GetVolumePathName(os.path.abspath(path))
    return bool(win32api.GetVolumeInformation(volume)[3] & FILE_PERSISTENT_ACLS)


def is_own_file(path):
    """Whether the current user made this file, as far as the drive can tell."""
    if os.name == "posix":
        return os.stat(path).st_uid == os.getuid()
    if not _has_permissions(path):
        return True
    import win32api
    import win32security

    owner = win32security.GetFileSecurity(
        path, win32security.OWNER_SECURITY_INFORMATION).GetSecurityDescriptorOwner()
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    # What an administrator makes can belong to the group of administrators.
    return owner in (win32security.GetTokenInformation(token, win32security.TokenUser)[0],
                     win32security.GetTokenInformation(token, win32security.TokenOwner))


def restrict_to_current_user(path):
    """Call this while the file is still empty. Raises when the protection cannot be set."""
    if os.name == "posix":
        os.chmod(path, 0o600)
        return
    import ntsecuritycon
    import win32api
    import win32security

    if not _has_permissions(path):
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
