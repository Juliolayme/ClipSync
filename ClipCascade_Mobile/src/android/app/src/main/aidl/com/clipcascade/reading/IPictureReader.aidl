package com.clipcascade.reading;

import android.os.ParcelFileDescriptor;
import com.clipcascade.reading.IReadingAnswer;

oneway interface IPictureReader {
    // The file of the picture comes through a pipe.
    void read(in ParcelFileDescriptor picture, IReadingAnswer answer);
}
