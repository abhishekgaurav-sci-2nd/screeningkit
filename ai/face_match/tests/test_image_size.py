"""A small file must not be allowed to decode into a huge picture: the size is read from the header and checked first."""
import struct
import unittest

from ai.face_match import MAX_IMAGE_SIDE, decode_image, image_size


def png_header(w, h):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00" + b"\x00" * 16


def jpeg_header(w, h):
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, h, w, 3) + b"\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


class ImageSizeTests(unittest.TestCase):
    def test_sizes_are_read_from_png_and_jpeg_headers(self):
        self.assertEqual(image_size(png_header(640, 480)), (640, 480))
        self.assertEqual(image_size(jpeg_header(1920, 1080)), (1920, 1080))
        self.assertIsNone(image_size(b"GIF89a..."))
        self.assertIsNone(image_size(b""))
        self.assertIsNone(image_size(b"\xff\xd8\xff"))  # a truncated JPEG

    def test_a_picture_too_large_in_pixels_is_refused_before_decoding(self):
        for data in (png_header(16000, 16000), png_header(MAX_IMAGE_SIDE + 1, 10), jpeg_header(20000, 20000), png_header(0, 5)):
            self.assertIsNone(decode_image(data))  # never reaches the decoder (which is not even needed to refuse it)

    def test_unknown_formats_are_refused(self):
        self.assertIsNone(decode_image(b"GIF89a" + b"\x00" * 100))


if __name__ == "__main__":
    unittest.main()
