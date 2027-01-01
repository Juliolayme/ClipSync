# feat/more-desktop

Done:
- sensitive_rules.json and sensitive_vectors.json. Checked with Python and with Node: all examples come out the same.

For the Android app (rules):
- How to use them is in "about" of the rules file. JavaScript: flag `u`, `g` where all matches are wanted.
- "max_chars" counts code points. Cheap way: `text.length > 8000` is too long for sure, else `[...text].length`.
- Later changes to the two files are listed here:
  - Second version: "your Instagram code", units after six digits, round numbers (000 at the end) are amounts,
    `id = 1234`, contract numbers. 10 more examples. The way to use the file is the same.


What the computer does where the specification leaves it open (so that both apps agree):
- Items from before this version are not judged. An item is judged when it is copied or arrives (also once more).
- The 10 minutes are kept in the start of the 30 days: an unpinned item that may be sensitive begins with 10 minutes
  left. So the version before removes it too, and everything that looks after a changed clock works for it.
- Unpinning one starts new 10 minutes. Choosing "like other content" takes the mark off what is marked.
- Search finds such an item by what its row says ("mã OTP"), not by its content.
- Text read from a picture that may be sensitive is shown to the person who asked, and is not kept on the picture.
- "Do not send, do not keep": an item that the person called "not sensitive" goes out as always.
- Filter "Chữ" shows what is hidden too. "Link" never does.
- Undo is a stack: each deletion has its own 8 seconds, "Hoàn tác" brings back the last one, then the one before.

Next: tests of the store, the tray and the pins, decisions D260 to D269, measured times.
