package com.clipcascade.reading

import java.awt.image.BufferedImage
import java.io.File
import javax.imageio.ImageIO
import kotlin.system.measureTimeMillis

/** The grey levels of a picture without see-through parts, as Android's own decoder gives them to the app. */
internal fun greyOf(image: BufferedImage): Grey {
    val colours = image.getRGB(0, 0, image.width, image.height, null, 0, image.width)
    return Grey(image.width, image.height).also { Colours.toGrey(colours, colours.size, it, 0, 255) }
}

/** The library for this computer, built by scripts/v1/android_core_tests.sh. */
internal fun tesseract(): Tesseract? {
    System.load(System.getProperty("clipcascade.reading") ?: return null)
    return Tesseract(File(System.getProperty("clipcascade.root"), "ClipCascade_Desktop/src/tessdata/vie.traineddata").readBytes())
}

/** Reads every PNG of a folder and writes the text beside it. docs/v1/ocr_trial/read_trial.py counts the mistakes. */
fun main(args: Array<String>) {
    tesseract()!!.use { tesseract ->
        for (file in File(args[0]).listFiles { file -> file.extension == "png" }!!.sorted()) {
            val picture = greyOf(ImageIO.read(file))
            var text = ""
            val time = measureTimeMillis { text = Reading.read(tesseract, picture) }
            File(args[1], file.nameWithoutExtension + ".txt").writeText(text)
            File(args[1], "milliseconds").appendText("${file.nameWithoutExtension}\t$time\n")
        }
    }
}
