"""Unit tests for pure-Python CDP browser engine."""
import io
import socket
import struct
import unittest

from browser_cdp import (
    _decode_ws_frame,
    _encode_ws_frame,
    find_chromium_binary,
    format_snapshot,
)


class _FakeSocket:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def recv(self, n: int) -> bytes:
        return self._buf.read(n)


class TestWebSocketFraming(unittest.TestCase):
    def test_roundtrip_short_masked_frame(self):
        payload = b'{"id":1,"method":"Page.enable"}'
        wire = _encode_ws_frame(payload, opcode=0x1, mask_key=b"\x01\x02\x03\x04")
        opcode, fin, out = _decode_ws_frame(_FakeSocket(wire))
        self.assertEqual(opcode, 0x1)
        self.assertTrue(fin)
        self.assertEqual(out, payload)

    def test_roundtrip_medium_16bit_frame(self):
        payload = b"a" * 1024
        wire = _encode_ws_frame(payload, opcode=0x1, mask_key=b"\xAA\xBB\xCC\xDD")
        opcode, fin, out = _decode_ws_frame(_FakeSocket(wire))
        self.assertEqual(opcode, 0x1)
        self.assertTrue(fin)
        self.assertEqual(out, payload)

    def test_decode_unmasked_server_frame(self):
        payload = b"hello world"
        wire = bytes([0x81, len(payload)]) + payload
        opcode, fin, out = _decode_ws_frame(_FakeSocket(wire))
        self.assertEqual(opcode, 0x1)
        self.assertTrue(fin)
        self.assertEqual(out, payload)

    def test_decode_large_64bit_server_frame(self):
        payload = b"x" * 70000
        wire = bytes([0x81, 127]) + struct.pack("!Q", len(payload)) + payload
        opcode, fin, out = _decode_ws_frame(_FakeSocket(wire))
        self.assertEqual(opcode, 0x1)
        self.assertTrue(fin)
        self.assertEqual(len(out), 70000)


class TestBrowserHelpers(unittest.TestCase):
    def test_format_snapshot(self):
        snap = {
            "title": "Test Page",
            "url": "https://example.com",
            "count": 2,
            "elements": [
                {"ref": "b1", "role": "link", "label": "Topics", "href": "/topics", "value": ""},
                {"ref": "b2", "role": "text", "label": "Search", "href": "", "value": "news"},
            ],
        }
        text = format_snapshot(snap)
        self.assertIn("TITLE: Test Page", text)
        self.assertIn('[b1] link "Topics" (/topics)', text)
        self.assertIn("[b2] text \"Search\" val='news'", text)

    def test_find_chromium_binary_returns_str_or_none(self):
        result = find_chromium_binary()
        self.assertTrue(result is None or isinstance(result, str))


if __name__ == "__main__":
    unittest.main()
