package com.clipcascade.cliphelper;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.os.PersistableBundle;
import android.widget.TextView;

/** Copies the text it was started with, marked as sensitive when asked. */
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
        ClipData clip = ClipData.newPlainText(null, getIntent().getStringExtra("text"));
        PersistableBundle extras = new PersistableBundle();
        extras.putBoolean("android.content.extra.IS_SENSITIVE", getIntent().getBooleanExtra("sensitive", false));
        clip.getDescription().setExtras(extras);
        ((ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(clip);
        TextView done = new TextView(this);
        done.setText("copied " + getIntent().getStringExtra("tag"));
        done.setPadding(48, 300, 48, 48);
        setContentView(done);
    }
}
