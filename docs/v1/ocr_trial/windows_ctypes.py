"""Trial, not part of the app: call Windows.Media.Ocr with ctypes only, no extra library.

    python windows_ctypes.py FOLDER     (FOLDER as windows_facts.ps1 leaves it)
"""
import ctypes
import sys
import time
import uuid
from ctypes import POINTER, byref, c_int32, c_ubyte, c_uint32, c_void_p, c_wchar_p

WIDTH, HEIGHT, BGRA8 = 1100, 320, 87
IID = {
    "IOcrEngineStatics": "5BFFA85A-3384-3540-9940-699120D428A8",
    "ILanguageFactory": "9B0252AC-0C27-44F8-B792-9793FB66C63E",
    "ICryptographicBufferStatics": "320B7E22-3CB0-4CDF-8663-1D28910065EB",
    "ISoftwareBitmapStatics": "DF0385DB-672F-4A9D-806E-C2442F343E86",
    "IAsyncInfo": "00000036-0000-0000-C000-000000000046",
}
combase = ctypes.WinDLL("combase")


def check(code, what):
    if code < 0:
        raise OSError(f"{what}: 0x{code & 0xFFFFFFFF:08X}")


def guid(name):
    return (c_ubyte * 16).from_buffer_copy(uuid.UUID(IID[name]).bytes_le)


def call(thing, slot, *values, types=()):
    """Method number `slot` of a COM object. 0 to 5 belong to IInspectable."""
    table = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents
    method = ctypes.WINFUNCTYPE(c_int32, c_void_p, *types)(table[slot])
    check(method(thing, *values), f"method {slot}")


def string(text):
    handle = c_void_p()
    size = len(text.encode("utf-16-le")) // 2
    check(combase.WindowsCreateString(c_wchar_p(text), c_uint32(size), byref(handle)), "string")
    return handle


def factory(name, interface):
    result, handle = c_void_p(), string(name)
    check(combase.RoGetActivationFactory(handle, guid(interface), byref(result)), name)
    combase.WindowsDeleteString(handle)
    return result


def main(folder):
    started = time.perf_counter()
    check(combase.RoInitialize(1), "RoInitialize")
    pointer = POINTER(c_void_p)
    pixels = open(f"{folder}/text.bgra", "rb").read()

    language, engine, buffer, bitmap = c_void_p(), c_void_p(), c_void_p(), c_void_p()
    call(factory("Windows.Globalization.Language", "ILanguageFactory"), 6, string("en-US"), byref(language),
         types=(c_void_p, pointer))
    call(factory("Windows.Media.Ocr.OcrEngine", "IOcrEngineStatics"), 9, language, byref(engine),
         types=(c_void_p, pointer))
    if not engine:
        sys.exit("No English recogniser here")
    call(factory("Windows.Security.Cryptography.CryptographicBuffer", "ICryptographicBufferStatics"), 9,
         len(pixels), pixels, byref(buffer), types=(c_uint32, ctypes.c_char_p, pointer))
    call(factory("Windows.Graphics.Imaging.SoftwareBitmap", "ISoftwareBitmapStatics"), 9,
         buffer, BGRA8, WIDTH, HEIGHT, byref(bitmap), types=(c_void_p, c_int32, c_int32, c_int32, pointer))

    operation, info, status = c_void_p(), c_void_p(), c_int32()
    call(engine, 6, bitmap, byref(operation), types=(c_void_p, pointer))
    call(operation, 0, guid("IAsyncInfo"), byref(info), types=(c_void_p, pointer))
    deadline = time.monotonic() + 30
    while status.value == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
        call(info, 7, byref(status), types=(POINTER(c_int32),))
    if status.value != 1:
        sys.exit(f"Not finished, status {status.value}")

    result, text, size = c_void_p(), c_void_p(), c_uint32()
    call(operation, 8, byref(result), types=(pointer,))
    call(result, 8, byref(text), types=(pointer,))
    combase.WindowsGetStringRawBuffer.restype = c_void_p
    raw = combase.WindowsGetStringRawBuffer(text, byref(size))
    print(f"Read by ctypes, English recogniser, {1000 * (time.perf_counter() - started):.0f} ms:")
    print("  |", ctypes.wstring_at(raw, size.value))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1])
