"""Helpers for reading IPAs: Info.plist, app icon, and remote IPAs via HTTP range requests."""
import io
import plistlib
import re
import struct
import urllib.request
import zipfile
import zlib

UA = {"User-Agent": "feather-repo-builder/1.0"}


def _main_app_dir(z):
    for n in z.namelist():
        m = re.fullmatch(r"(Payload/[^/]+\.app/)Info\.plist", n)
        if m:
            return m.group(1)
    raise ValueError("no Payload/*.app/Info.plist found - is this a real IPA?")


def read_info(z):
    with z.open(_main_app_dir(z) + "Info.plist") as f:
        return plistlib.load(f)


def extract_icon(z):
    """Return the largest AppIcon PNG in the app root as a normal PNG, or None."""
    app = _main_app_dir(z)
    icons = [i for i in z.infolist()
             if re.fullmatch(re.escape(app) + r"[^/]*Icon[^/]*\.png", i.filename, re.I)]
    if not icons:
        return None
    best = max(icons, key=lambda i: i.file_size)
    return uncrush_png(z.read(best.filename))


def uncrush_png(data):
    """Convert Apple's CgBI 'crushed' PNG into a standard PNG (no-op for normal PNGs)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return data
    chunks, pos = [], 8
    while pos < len(data):
        length, = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        chunks.append((ctype, data[pos + 8:pos + 8 + length]))
        pos += 12 + length
    if not any(c == b"CgBI" for c, _ in chunks):
        return data
    ihdr = next(d for c, d in chunks if c == b"IHDR")
    width, height = struct.unpack(">II", ihdr[:8])
    raw = bytearray(zlib.decompress(b"".join(d for c, d in chunks if c == b"IDAT"), -15))
    stride = width * 4 + 1
    for y in range(height):  # swap BGRA -> RGBA (valid on filtered data: filters are per-channel)
        row = y * stride + 1
        raw[row:row + width * 4:4], raw[row + 2:row + width * 4:4] = \
            raw[row + 2:row + width * 4:4], raw[row:row + width * 4:4]

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    return out + chunk(b"IEND", b"")


class HttpRangeFile(io.RawIOBase):
    """Seekable read-only file over HTTP Range requests, so zipfile can read a remote IPA
    without downloading the whole thing."""

    def __init__(self, url):
        req = urllib.request.Request(url, headers={**UA, "Range": "bytes=0-0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            cr = r.headers.get("Content-Range")
            if r.status != 206 or not cr:
                raise OSError("server does not support range requests")
            self.size = int(cr.split("/")[-1])
            self.url = r.geturl()  # follow the redirect once
        self.pos = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = {0: offset, 1: self.pos + offset, 2: self.size + offset}[whence]
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size or not len(b):
            return 0
        end = min(self.pos + len(b), self.size) - 1
        req = urllib.request.Request(self.url, headers={**UA, "Range": f"bytes={self.pos}-{end}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def open_remote_ipa(url):
    return zipfile.ZipFile(io.BufferedReader(HttpRangeFile(url), buffer_size=1 << 20))
