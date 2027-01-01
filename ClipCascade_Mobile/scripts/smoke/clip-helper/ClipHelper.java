package com.clipcascade.cliphelper;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.os.PersistableBundle;
import android.widget.TextView;

/** Copies the text it was started with, marked as sensitive when asked. With "show" it shows what was copied last instead, with "hint" as well whether that is marked. */
public class ClipHelper extends Activity {
    private boolean copied;

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        copied = false;
        if (hasWindowFocus()) copy();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus && !copied) copy();
    }

    private void copy() {
        copied = true;
        if (getIntent().getBooleanExtra("show", false)) {
            ClipData last = ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).getPrimaryClip();
            if (getIntent().getBooleanExtra("hint", false)) {
                PersistableBundle more = last == null ? null : last.getDescription().getExtras();
                show("hint " + getIntent().getStringExtra("tag") + ": "
                        + (more != null && more.getBoolean("android.content.extra.IS_SENSITIVE", false)));
                return;
            }
            show("clipboard " + getIntent().getStringExtra("tag") + ": " + (last == null ? "" : last.getItemAt(0).coerceToText(this)));
            return;
        }
        ClipData clip = ClipData.newPlainText(null, getIntent().getStringExtra("text"));
        PersistableBundle extras = new PersistableBundle();
        extras.putBoolean("android.content.extra.IS_SENSITIVE", getIntent().getBooleanExtra("sensitive", false));
        clip.getDescription().setExtras(extras);
        ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(clip);
        show("copied " + getIntent().getStringExtra("tag"));
    }

    private void show(String text) {
        TextView done = new TextView(this);
        done.setText(text);
        done.setPadding(48, 300, 48, 48);
        setContentView(done);
    }
}
