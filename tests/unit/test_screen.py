from __future__ import annotations

import struct
import zlib

import pytest

from maintenance_tool.core import screen
from maintenance_tool.core.settings import AppSettings


def _decode_png(data: bytes) -> tuple[int, int, bytes]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width, height = 8, b"", 0, 0
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        assert crc == zlib.crc32(kind + body) & 0xFFFFFFFF
        if kind == b"IHDR":
            width, height = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    rows = [raw[y * (width * 3 + 1) + 1:(y + 1) * (width * 3 + 1)] for y in range(height)]
    return width, height, b"".join(rows)


def test_bgra_to_rgb_and_png_roundtrip(tmp_path):
    # 2x2 image: red, green / blue, white  (stored as BGRA like GDI returns it)
    bgra = bytes([0, 0, 255, 255, 0, 255, 0, 255, 255, 0, 0, 255, 255, 255, 255, 255])
    rgb = screen.bgra_to_rgb(bgra)
    assert rgb == bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255])
    path = tmp_path / "x.png"
    screen.write_png(path, 2, 2, rgb)
    assert _decode_png(path.read_bytes()) == (2, 2, rgb)


def test_screenshot_mode_setting_is_validated():
    assert AppSettings().screenshot_mode == "screen"
    assert AppSettings.from_dict({"screenshot_mode": "page"}).screenshot_mode == "page"
    assert AppSettings.from_dict({"screenshot_mode": "bogus"}).screenshot_mode == "screen"


@pytest.mark.skipif(not screen.available(), reason="Windows only")
def test_window_enumeration_does_not_crash():
    assert isinstance(screen.browser_windows(), list)
