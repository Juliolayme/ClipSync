# feat/more-desktop

Done:
- sensitive_rules.json and sensitive_vectors.json. Checked with Python and with Node: all examples come out the same.

For the Android app (rules):
- How to use them is in "about" of the rules file. JavaScript: flag `u`, `g` where all matches are wanted.
- "max_chars" counts code points. Cheap way: `text.length > 8000` is too long for sure, else `[...text].length`.
- Later changes to the two files are listed here:

Next: the same in Python, the history store, the setting, the window, filter, undo.
