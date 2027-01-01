package com.clipcascade.reading;

oneway interface IReadingAnswer {
    void done(String text);
    void failed();
}
