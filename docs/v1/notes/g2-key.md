# feat/g2-key: where this stands

30 December 2026. **Step 1 (design) is written. Step 2 (independent review) and step 3 (building) have not begun.** The session that wrote the design had no tool to start a reviewer, and was told to stop there. No product code is changed.

## Done

- `docs/v1/KEYS.md`, decisions D150 to D159, the line on PRE-03 in `SECURITY_STATUS.md`.
- `docs/v1/keys_vectors.json`, made by `scripts/v1/keys_vectors.py`, checked by `ClipCascade_Server/web-tests/keys-vectors.test.mjs` (WebCrypto) in V1 Server web. By hand also with Java 21: all passwords and all packets that open.

## Next

1. Somebody who has not written it gets `KEYS.md`, the code and one question: how do you break this, or lock people out? Without the author's opinion.
2. Correct the design and the vectors, write what was raised and how it was settled into section 14.
3. Build in the order of section 13. A second independent review, of the code.

## Beside other branches

- `feat/g2-devices` has the list of devices. The text beside "Đăng xuất máy này" has to say: a device in wrong hands means a new password (D159).
- `feat/g3-find` finds a server at a new address. "This account has moved" must stay with the account when the address changes, so it belongs to the saved login and not to the address.
- `feat/g1-*` has snippets, with a key of each device. Nothing to do there.
