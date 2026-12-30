# feat/g2-devices

Done: server (`/my-devices`, `SignedInDevices`, `SessionService.endLogins`, `SIGNED_OUT` on `/filesharing`), its tests.
Done too: web page, desktop window and "Đăng nhập lại…".
Next: Android screen, API.md, DECISIONS D140 to D149, e2e and emulator steps.
Decided: the row id is a hash of the session id (no write, works for old sessions). Both apps show the list themselves,
because a phone that was added by QR has no browser that is signed in and its owner may never have typed a password.
