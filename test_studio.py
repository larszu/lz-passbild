import unittest
from unittest.mock import patch
import numpy as np
from cryptography.exceptions import InvalidTag
from studio import decode, issue, qr_image, retrieve


class StudioTest(unittest.TestCase):
    def test_roundtrip(self):
        for _ in range(32):
            code, packet = issue(b"portrait", 1)
            scanned = decode(np.asarray(qr_image(code)))
            self.assertEqual(scanned, code)
            self.assertEqual(retrieve(scanned, packet), b"portrait")

    def test_wrong_code_and_modification(self):
        code, packet = issue(b"portrait", 1)
        other, _ = issue(b"portrait", 1)
        with self.assertRaises(InvalidTag):
            retrieve(other, packet)
        with self.assertRaises(InvalidTag):
            retrieve(code, packet[:-1] + bytes([packet[-1] ^ 1]))

    def test_expiry(self):
        with patch("studio.time.time", return_value=100):
            code, packet = issue(b"portrait", 1)
        with patch("studio.time.time", return_value=86500):
            with self.assertRaises(ValueError):
                retrieve(code, packet)
