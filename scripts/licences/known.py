"""What people have looked up about the parts inside the packages, where the parts do not say it themselves.

A key is "pypi:name", "npm:name", "maven:group:artifact" or a name of our own, and may hold `*`.
"""

# Licences whose words are the same for everybody. They are in the folder `texts`, the GPL-3.0 is the repository's.
STANDARD = {
    "Apache-2.0": "Apache-2.0", "BSL-1.0": "BSL-1.0", "MPL-2.0": "MPL-2.0", "Unicode-3.0": "Unicode-3.0",
    "EPL-1.0": "EPL-1.0", "EPL-2.0": "EPL-2.0",
    "GPL-2.0": "GPL-2.0", "GPL-2.0-only": "GPL-2.0", "GPL-2.0-or-later": "GPL-2.0",
    "GPL-3.0": "GPL-3.0", "GPL-3.0-only": "GPL-3.0", "GPL-3.0-or-later": "GPL-3.0",
    "LGPL-2.0-or-later": "LGPL-2.0", "LGPL-2.1": "LGPL-2.1", "LGPL-2.1-only": "LGPL-2.1",
    "LGPL-2.1-or-later": "LGPL-2.1", "LGPL-3.0": "LGPL-3.0", "LGPL-3.0-or-later": "LGPL-3.0",
    "GCC-exception-3.1": "GCC-exception-3.1", "Classpath-exception-2.0": "Classpath-exception-2.0",
    "LLVM-exception": "LLVM-exception",
    "Public-Domain": None,  # There is nothing to pass on.
}

# With these, every project has words or a line about copyright of its own, so its text has to be found.
IDS = set(STANDARD) | {
    "0BSD", "Apache-1.1", "BSD", "BSD-2-Clause", "BSD-3-Clause", "FTL", "HPND", "ICU", "IJG", "ISC", "MIT", "MIT-0",
    "MIT-CMU", "MS-PL", "NCSA", "OFL-1.1", "OpenSSL", "PSF-2.0", "TCL", "Unlicense", "X11", "Zlib", "bzip2-1.0.6",
    "curl", "libpng-2.0", "libtiff",
    # Microsoft's own terms, not a free licence. See docs/v1/LICENSE_NOTE.md.
    "Microsoft-Visual-C++-Runtime",
}

# How packages write it -> the short names. In small letters.
NAMES = {
    "apache 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0", "apache license 2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0", "the apache license, version 2.0": "Apache-2.0",
    "the apache software license, version 2.0": "Apache-2.0", "apache software license": "Apache-2.0",
    "apache license version 2.0": "Apache-2.0", "apache 2": "Apache-2.0", "apache-2": "Apache-2.0", "apache2": "Apache-2.0",
    "apache license": "Apache-2.0", "apache software license - version 2.0": "Apache-2.0",
    "the apache software license, version 2.0 and eclipse public license 1.0": "Apache-2.0 AND EPL-1.0",
    "http://www.apache.org/licenses/license-2.0": "Apache-2.0",
    "http://www.apache.org/licenses/license-2.0.txt": "Apache-2.0",
    "https://www.apache.org/licenses/license-2.0": "Apache-2.0",
    "https://www.apache.org/licenses/license-2.0.txt": "Apache-2.0",
    "https://repository.jboss.org/licenses/apache-2.0.txt": "Apache-2.0",
    "the mit license": "MIT", "mit license": "MIT", "the mit license (mit)": "MIT", "mit": "MIT",
    "https://opensource.org/license/mit": "MIT", "https://opensource.org/licenses/mit": "MIT",
    "http://www.opensource.org/licenses/mit-license.php": "MIT",
    "mit-0": "MIT-0", "mit no attribution": "MIT-0",
    "bsd": "BSD-3-Clause", "bsd license": "BSD-3-Clause", "bsd-3-clause license": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause", "the 3-clause bsd license": "BSD-3-Clause", "3-clause bsd license": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause", "bsd, public domain": "BSD-2-Clause AND Public-Domain",
    "edl 1.0": "BSD-3-Clause", "eclipse distribution license - v 1.0": "BSD-3-Clause",
    "eclipse distribution license v. 1.0": "BSD-3-Clause",
    "http://www.eclipse.org/org/documents/edl-v10.php": "BSD-3-Clause",
    "epl 2.0": "EPL-2.0", "eclipse public license - v 2.0": "EPL-2.0", "eclipse public license v. 2.0": "EPL-2.0",
    "eclipse public license - v 1.0": "EPL-1.0", "eclipse public license 1.0": "EPL-1.0",
    "gpl2 w/ cpe": "GPL-2.0-only WITH Classpath-exception-2.0",
    "gnu lesser general public license": "LGPL-2.1-or-later", "lgplv3": "LGPL-3.0-or-later",
    "gnu library general public license v2.1 or later": "LGPL-2.1-or-later",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0", "mozilla public license, version 2.0": "MPL-2.0",
    "psf": "PSF-2.0", "python software foundation license": "PSF-2.0", "mpl-2.0": "MPL-2.0", "isc": "ISC",
    "gplv2-or-later with a special exception which allows to use pyinstaller to build and distribute non-free "
    "programs (including commercial ones)": "GPL-2.0-or-later",
}

COMPONENTS = {
    # ------------------------------------------------------------------ the computer
    "python": {"licence": "PSF-2.0", "texts": ["python-more"], "url": "https://www.python.org"},
    "pypi:pyinstaller": {"note": "Only its starter and loader are inside. Its licence has an exception for that."},
    "pypi:pystray": {"note": "Called as a library, not changed."},
    "pypi:pycryptodome": {"licence": "BSD-2-Clause AND Public-Domain"},
    "pypi:aiortc": {"url": "https://github.com/aiortc/aiortc"},
    "cargo:asn1*": {"texts": ["rust-asn1"]},
    "cargo:openssl-sys": {"texts": ["rust-openssl-sys"]},
    "cargo:pem": {"texts": ["rust-pem"]},
    "pypi:pyobjc-*": {"texts": ["pyobjc"]},
    "system:msvc": {"licence": "Microsoft-Visual-C++-Runtime", "url": "https://visualstudio.microsoft.com"},
    # ------------------------------------------------------------------ the phone
    "maven:app.notifee:core": {"licence": "Apache-2.0", "url": "https://github.com/invertase/notifee",
                               "note": "Comes ready-made inside the package @notifee/react-native."},
    # Their sources say: "the LICENSE file in the root directory", which is the one of react-native.
    "npm:@react-native/*": {"texts": ["react-native"]},
    "npm:metro-runtime": {"texts": ["react-native"]},
    "npm:react-native-html-parser": {"licence": "MIT OR LGPL-2.1-or-later"},
    "maven:com.facebook.react:*": {"texts": ["react-native"]},
    "maven:com.facebook.react:hermes-android": {"licence": "MIT", "texts": ["hermes"]},
    "npm:@react-native-community/checkbox": {"texts": ["react-native-checkbox"]},
    "maven:com.facebook.yoga:*": {"texts": ["react-native"]},
    "maven:com.facebook.infer.annotation:*": {"texts": ["infer"]},
    "maven:com.parse.bolts:*": {"texts": ["bolts", "bolts-patents"]},
    "maven:com.madgag.spongycastle:*": {"licence": "MIT", "texts": ["spongycastle"]},
    "maven:dev.rikka.shizuku:*": {"texts": ["shizuku"]},
    "maven:com.facebook.fresco:*": {"texts": ["react-native"]},
    "maven:org.jitsi:webrtc": {"licence": "BSD-3-Clause", "texts": ["webrtc", "webrtc-patents"],
                               "url": "https://github.com/jitsi/webrtc"},
    # ------------------------------------------------------------------ the server
    "maven:com.h2database:h2": {"licence": "MPL-2.0 OR EPL-1.0", "texts": ["h2"],
                                "url": "https://github.com/h2database/h2database"},
    "maven:ch.qos.logback:*": {"licence": "EPL-1.0 OR LGPL-2.1", "texts": ["logback"]},
    "maven:org.hibernate.orm:hibernate-core": {
        "licence": "LGPL-2.1-or-later", "url": "https://github.com/hibernate/hibernate-orm",
        "note": "Used as a library, not changed."},
    "maven:org.hibernate.common:hibernate-commons-annotations": {"url": "https://hibernate.org/orm/"},
    "maven:com.sun.istack:*": {"texts": ["edl-1.0"]},
    "maven:org.springframework.boot:spring-boot-jarmode-tools": {"licence": "Apache-2.0"},
    "maven:org.antlr:antlr4-runtime": {"licence": "BSD-3-Clause", "texts": ["antlr"]},
    "maven:com.github.oshi:*": {"licence": "MIT", "texts": ["oshi"]},
    "maven:org.reactivestreams:*": {"licence": "MIT-0", "texts": ["reactive-streams"]},
    "maven:org.aspectj:aspectjweaver": {"licence": "EPL-2.0 AND BSD-3-Clause AND Apache-1.1"},
    "maven:net.java.dev.jna:*": {"licence": "Apache-2.0 OR LGPL-2.1-or-later"},
    "maven:jakarta.annotation:*": {"licence": "EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0"},
    "maven:jakarta.transaction:*": {"licence": "EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0"},
    "maven:jakarta.persistence:*": {"licence": "EPL-2.0 OR BSD-3-Clause"},
    "maven:org.postgresql:postgresql": {"licence": "BSD-2-Clause"},
}


def part(name, licence, *texts, files=(), own=(), url="", note="", always=False):
    """Something built into another part. `files`: the files that hold it, without them or with `always` it is there.
    `own`: where its licence is among the files of the part around it. `texts`: otherwise, in our folder."""
    return {"name": name, "licence": licence, "texts": texts, "files": files, "own": own, "url": url, "note": note,
            "always": always or not files}


FFMPEG_NOTE = "Built with --enable-gpl --enable-version3, x264 and x265, which makes it GPL-3.0-or-later. Unchanged."
OPENSSL = part("OpenSSL", "Apache-2.0", url="https://www.openssl.org")

INSIDE = {
    "pypi:av": [
        part("FFmpeg", "GPL-3.0-or-later", "ffmpeg", url="https://github.com/PyAV-Org/pyav-ffmpeg", note=FFMPEG_NOTE,
             files=["*avcodec*", "*avdevice*", "*avfilter*", "*avformat*", "*avutil*", "*postproc*", "*swresample*",
                    "*swscale*"]),
        part("x264", "GPL-2.0-or-later", files=["libx264*"], url="https://www.videolan.org/developers/x264.html"),
        part("x265", "GPL-2.0-or-later", files=["libx265*"], url="https://bitbucket.org/multicoreware/x265_git"),
        part("LAME", "LGPL-2.0-or-later", files=["libmp3lame*"], url="https://lame.sourceforge.io"),
        part("TwoLAME", "LGPL-2.1-or-later", files=["libtwolame*"], url="https://www.twolame.org"),
        part("GMP", "LGPL-3.0-or-later OR GPL-2.0-or-later", files=["libgmp*"], url="https://gmplib.org"),
        part("GnuTLS", "LGPL-2.1-or-later", files=["libgnutls*"], url="https://www.gnutls.org"),
        part("Nettle", "LGPL-3.0-or-later OR GPL-2.0-or-later", files=["libnettle*", "libhogweed*"],
             url="https://www.lysator.liu.se/~nisse/nettle/"),
        part("libunistring", "LGPL-3.0-or-later OR GPL-2.0-or-later", files=["libunistring*"],
             url="https://www.gnu.org/software/libunistring/"),
        part("libiconv", "LGPL-2.1-or-later", files=["libiconv*"], url="https://www.gnu.org/software/libiconv/"),
        part("GCC runtime (libgcc, libstdc++)", "GPL-3.0-or-later WITH GCC-exception-3.1",
             files=["libgcc_s*", "libstdc++*"], url="https://gcc.gnu.org"),
        part("libwinpthread (MinGW-w64)", "MIT AND BSD-3-Clause", "winpthreads", files=["libwinpthread*"],
             url="https://www.mingw-w64.org"),
        part("AOM", "BSD-2-Clause", "aom", "aom-patents", files=["libaom*"], url="https://aomedia.googlesource.com/aom"),
        part("dav1d", "BSD-2-Clause", "dav1d", files=["libdav1d*"], url="https://code.videolan.org/videolan/dav1d"),
        part("liblzma (XZ Utils)", "0BSD", "liblzma", files=["liblzma*"], url="https://tukaani.org/xz/"),
        part("Ogg", "BSD-3-Clause", "ogg", files=["libogg*"], url="https://xiph.org"),
        part("Vorbis", "BSD-3-Clause", "vorbis", files=["libvorbis*"], url="https://xiph.org"),
        part("Opus", "BSD-3-Clause", "opus", files=["libopus*"], url="https://opus-codec.org"),
        part("Speex", "BSD-3-Clause", "speex", files=["libspeex*"], url="https://www.speex.org"),
        part("OpenCORE AMR", "Apache-2.0", files=["libopencore-amr*"], url="https://opencore-amr.sourceforge.io"),
        part("libvpx", "BSD-3-Clause", "libvpx", "libvpx-patents", files=["libvpx*"], url="https://www.webmproject.org"),
        part("WebP", "BSD-3-Clause", "libwebp", "libwebp-patents", files=["libwebp*", "libsharpyuv*"],
             url="https://developers.google.com/speed/webp"),
        part("libxml2", "MIT", "libxml2", files=["libxml2*"], url="https://gitlab.gnome.org/GNOME/libxml2"),
        part("zlib", "Zlib", "zlib", files=["zlib*", "libz.*"], url="https://zlib.net"),
    ],
    "pypi:aiortc": [
        part("libvpx", "BSD-3-Clause", "libvpx", "libvpx-patents", url="https://www.webmproject.org"),
        part("Opus", "BSD-3-Clause", "opus", url="https://opus-codec.org"),
    ],
    "pypi:pylibsrtp": [part("libsrtp", "BSD-3-Clause", "libsrtp", url="https://github.com/cisco/libsrtp"), OPENSSL],
    "pypi:cryptography": [OPENSSL],  # And what its own list names, see desktop.py.
    "pypi:google-crc32c": [
        part("crc32c", "BSD-3-Clause", "crc32c", files=["libcrc32c*"], always=True,
             url="https://github.com/google/crc32c"),
    ],
    "pypi:cffi": [part("libffi", "MIT", "libffi", url="https://github.com/libffi/libffi")],
    "pypi:xxhash": [part("xxHash", "BSD-2-Clause", "xxhash", url="https://github.com/Cyan4973/xxHash")],
    # What its own file has is there with it. These are missing in that file.
    "pypi:pillow": [
        part("Raqm", "MIT", "raqm", url="https://github.com/HOST-Oman/libraqm"),
        part("AOM", "BSD-2-Clause", "aom", "aom-patents", url="https://aomedia.googlesource.com/aom"),
        part("dav1d", "BSD-2-Clause", "dav1d", url="https://code.videolan.org/videolan/dav1d"),
        part("libyuv", "BSD-3-Clause", "libyuv", url="https://chromium.googlesource.com/libyuv/libyuv/"),
        part("FreeType", "FTL OR GPL-2.0-or-later", url="https://freetype.org", own=["LICENSE"]),
        part("Brotli, HarfBuzz, Little CMS, libavif, libjpeg-turbo, libpng, libtiff, WebP, OpenJPEG, XZ, zlib-ng "
             "(on a Mac also libxcb and libXau)",
             "MIT AND BSD-2-Clause AND BSD-3-Clause AND IJG AND libpng-2.0 AND libtiff AND 0BSD AND Zlib",
             own=["LICENSE"], always=True,
             files=["libXau*", "libxcb*", "libavif*", "libbrotli*", "libfreetype*", "libharfbuzz*", "libjpeg*",
                    "liblcms2*", "liblzma*", "libopenjp2*", "libpng*", "libsharpyuv*", "libtiff*", "libwebp*", "libz*"]),
    ],
    "pypi:tesserocr": [
        part("Tesseract", "Apache-2.0", files=["tesseract*"], own=["tesseract/*"],
             url="https://github.com/tesseract-ocr/tesseract"),
        part("Leptonica", "BSD-2-Clause", files=["leptonica*"], own=["leptonica/*"], url="http://www.leptonica.org"),
        part("bzip2", "bzip2-1.0.6", files=["*bz2*"], own=["bzip2/*"], url="https://sourceware.org/bzip2/"),
        part("giflib", "MIT", files=["gif*"], own=["giflib/*"], url="https://giflib.sourceforge.net"),
        part("ICU", "Unicode-3.0", files=["icu*"], own=["icu/*"], url="https://icu.unicode.org"),
        part("LERC", "Apache-2.0", files=["Lerc*"], own=["lerc/*"], url="https://github.com/Esri/lerc"),
        part("libarchive", "BSD-2-Clause", files=["archive*"], own=["libarchive/*"], url="https://www.libarchive.org"),
        part("curl", "curl", files=["libcurl*"], own=["libcurl/*", "krb5/*"], url="https://curl.se"),
        part("libdeflate", "MIT", files=["deflate*"], own=["libdeflate/*"],
             url="https://github.com/ebiggers/libdeflate"),
        part("libiconv", "LGPL-2.1-or-later", files=["iconv*", "charset*"], own=["libiconv/*"],
             url="https://www.gnu.org/software/libiconv/", note="A file of its own inside the app, unchanged."),
        part("libjpeg-turbo", "IJG AND BSD-3-Clause AND Zlib", files=["jpeg*"], own=["libjpeg-turbo/*"],
             url="https://libjpeg-turbo.org"),
        part("liblzma (XZ Utils)", "0BSD", files=["liblzma*"], own=["liblzma/*"], url="https://tukaani.org/xz/"),
        part("libpng", "libpng-2.0", files=["libpng*"], own=["libpng/*"], url="http://www.libpng.org"),
        part("libpsl", "MIT", files=["psl*"], own=["libpsl/*"], url="https://github.com/rockdaboot/libpsl"),
        part("libssh2", "BSD-3-Clause", files=["libssh2*"], own=["libssh2/*"], url="https://libssh2.org"),
        part("libtiff", "libtiff", files=["tiff*"], own=["libtiff/*"], url="https://libtiff.gitlab.io/libtiff/"),
        part("WebP", "BSD-3-Clause", files=["libwebp*", "libsharpyuv*"], own=["libwebp-base/*"],
             url="https://developers.google.com/speed/webp"),
        part("libxml2", "MIT", files=["libxml2*"], own=["libxml2*/*"], url="https://gitlab.gnome.org/GNOME/libxml2"),
        part("zlib", "Zlib", files=["zlib*"], own=["libzlib/*"], url="https://zlib.net"),
        part("LZ4", "BSD-2-Clause", files=["lz4*"], own=["lz4-c/*"], url="https://github.com/lz4/lz4"),
        part("OpenJPEG", "BSD-2-Clause", files=["openjp2*"], own=["openjpeg/*"], url="https://www.openjpeg.org"),
        part("OpenSSL", "Apache-2.0", files=["libcrypto*", "libssl*"], own=["openssl/*"], url="https://www.openssl.org"),
        part("Zstandard", "BSD-3-Clause", files=["zstd*"], own=["zstd/*"], url="https://github.com/facebook/zstd"),
        part("Microsoft Visual C++ runtime", "Microsoft-Visual-C++-Runtime",
             files=["msvcp*", "vcruntime*", "vcomp*", "concrt*"], own=["vc14_runtime/*", "vcomp14/*", "ucrt/*"],
             url="https://visualstudio.microsoft.com"),
    ],
    "python": [
        part("OpenSSL", "Apache-2.0", files=["libcrypto*", "libssl*"], url="https://www.openssl.org"),
        part("libffi", "MIT", "libffi", files=["libffi*"], url="https://github.com/libffi/libffi"),
        part("Tcl", "TCL", "tcl", files=["tcl8*", "libtcl8*", "Tcl"], url="https://www.tcl-lang.org"),
        part("Tk", "TCL", "tk", files=["tk8*", "libtk8*", "Tk"], url="https://www.tcl-lang.org"),
        part("SQLite", "Public-Domain", files=["sqlite3*", "libsqlite3*"], url="https://sqlite.org"),
        part("zlib", "Zlib", "zlib", files=["zlib1*"], url="https://zlib.net"),
        part("ncurses", "X11", "ncurses", files=["libncurses*", "libpanel*", "libmenu*", "libform*"],
             url="https://invisible-island.net/ncurses/"),
        part("bzip2, expat, mpdecimal, XZ and others that Python is built with", "MIT AND BSD-2-Clause AND 0BSD",
             "python-more"),
    ],
    "maven:com.facebook.react:react-android": [
        part("Yoga, JSI and the rest of React Native's own C++", "MIT", "react-native"),
        part("Boost", "BSL-1.0", url="https://www.boost.org"),
        part("double-conversion", "BSD-3-Clause", "double-conversion", url="https://github.com/google/double-conversion"),
        part("fast_float", "MIT", "fast_float", url="https://github.com/fastfloat/fast_float"),
        part("fmt", "MIT", "fmt", url="https://github.com/fmtlib/fmt"),
        part("Folly", "Apache-2.0", url="https://github.com/facebook/folly"),
        part("glog", "BSD-3-Clause", "glog", url="https://github.com/google/glog"),
        part("libc++ (Android NDK)", "Apache-2.0 WITH LLVM-exception", "libcxx", url="https://libcxx.llvm.org"),
    ],
    "maven:com.facebook.react:hermes-android": [
        part("LLVM (llvh)", "NCSA AND Apache-2.0 WITH LLVM-exception", "llvh", url="https://llvm.org"),
        part("dtoa", "MIT", "dtoa", url="https://netlib.org/fp/"),
        part("zip and miniz", "Unlicense", "zip", url="https://github.com/kuba--/zip"),
    ],
    "maven:com.facebook.fresco:nativeimagetranscoder": [
        part("libjpeg-turbo", "IJG AND BSD-3-Clause AND Zlib", "libjpeg-ijg", "libjpeg-turbo",
             url="https://libjpeg-turbo.org"),
    ],
    # The list of WebRTC's own tool for this, tools_webrtc/libs/generate_licenses.py, without what only builds it.
    "maven:org.jitsi:webrtc": [
        part("Abseil", "Apache-2.0", url="https://abseil.io"),
        part("BoringSSL", "Apache-2.0 AND OpenSSL AND ISC AND MIT", "boringssl", url="https://boringssl.googlesource.com"),
        part("Chromium's base and JNI code", "BSD-3-Clause", "chromium", url="https://www.chromium.org"),
        part("crc32c", "BSD-3-Clause", "crc32c", url="https://github.com/google/crc32c"),
        part("dav1d", "BSD-2-Clause", "dav1d", url="https://code.videolan.org/videolan/dav1d"),
        part("AOM", "BSD-2-Clause", "aom", "aom-patents", url="https://aomedia.googlesource.com/aom"),
        part("jsoncpp", "MIT OR Public-Domain", "jsoncpp", url="https://github.com/open-source-parsers/jsoncpp"),
        part("libc++, libc++abi, libunwind", "Apache-2.0 WITH LLVM-exception", "libcxx", url="https://libcxx.llvm.org"),
        part("libevent", "BSD-3-Clause", "libevent", url="https://libevent.org"),
        part("libsrtp", "BSD-3-Clause", "libsrtp", url="https://github.com/cisco/libsrtp"),
        part("libvpx", "BSD-3-Clause", "libvpx", "libvpx-patents", url="https://www.webmproject.org"),
        part("libyuv", "BSD-3-Clause", "libyuv", url="https://chromium.googlesource.com/libyuv/libyuv/"),
        part("Opus", "BSD-3-Clause", "opus", url="https://opus-codec.org"),
        part("PFFFT", "BSD-3-Clause", "pffft", url="https://github.com/marton78/pffft"),
        part("Protocol Buffers", "BSD-3-Clause", "protobuf", url="https://protobuf.dev"),
        part("RNNoise", "BSD-3-Clause", "rnnoise", url="https://github.com/xiph/rnnoise"),
        part("zlib", "Zlib", "zlib", url="https://zlib.net"),
        part("Smaller parts: base64, fft, g711, g722, ooura, portaudio, sigslot, spl_sqrt_floor",
             "MIT AND Public-Domain", "base64", "fft", "g711", "g722", "ooura", "portaudio", "sigslot",
             "spl_sqrt_floor"),
    ],
    "gradle:reading": [
        part("Tesseract 5.5.4", "Apache-2.0", url="https://github.com/tesseract-ocr/tesseract", note="Unchanged."),
        part("What Tesseract knows about Vietnamese letters, by Google and the Tesseract project", "Apache-2.0",
             url="https://github.com/tesseract-ocr/tessdata_best"),
        part("Leptonica 1.87.0", "BSD-2-Clause", "@ClipCascade_Mobile/src/android/reading/licences/leptonica.txt",
             url="https://github.com/DanBloomberg/leptonica", note="Unchanged."),
        part("libc++ (Android NDK)", "Apache-2.0 WITH LLVM-exception", "libcxx", url="https://libcxx.llvm.org"),
    ],
    "maven:net.java.dev.jna:jna": [part("libffi", "MIT", "libffi", url="https://github.com/libffi/libffi")],
}

# Libraries for Java that bring compiled code (.so, .dll) along, where somebody has looked at what was compiled in.
NATIVE = (
    "maven:com.facebook.react:*", "maven:com.facebook.fbjni:fbjni", "maven:com.facebook.fresco:*",
    "maven:org.jitsi:webrtc", "maven:net.java.dev.jna:jna", "maven:io.netty:*",
)
