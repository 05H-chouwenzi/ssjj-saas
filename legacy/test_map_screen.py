import os
from pathlib import Path
import unittest

from PIL import Image

from map_screen import MapScreenState, read_map_screen


_SAMPLE = Path(os.path.expanduser("~")) / ".zcode" / "cli" / "image-cache" / (
    "sess_a7bc7cbc-3364-452c-b875-5eee680d4c5d"
) / "image-5670b20c8858142ec6249441b0bd8238.png"


class MapScreenTests(unittest.TestCase):
    def test_invalid_inputs_are_unknown(self):
        for image in (None, "image.png", Image.new("RGB", (1704, 958)),
                      Image.new("RGB", (1705, 958))):
            with self.subTest(image=type(image)):
                self.assertEqual(read_map_screen(image), MapScreenState())

    @unittest.skipUnless(_SAMPLE.is_file(), "user screenshot is not available")
    def test_confirmed_sample_and_field_boundaries(self):
        with Image.open(_SAMPLE) as source:
            image = source.convert("RGB")
        self.assertEqual(read_map_screen(image),
                         MapScreenState("工业区", 3, 1, "专家", 0))

        # Changes outside the allowed fields must have no effect.
        other = image.copy()
        other.paste((0, 0, 0), (0, 0, 500, 958))
        other.paste((0, 0, 0), (1080, 0, 1705, 958))
        self.assertEqual(read_map_screen(other), read_map_screen(image))

        for name, pixel, expected in (
            ("map", (710, 170), MapScreenState(difficulty="专家")),
            ("difficulty", (942, 470), MapScreenState("工业区", 3, 1)),
            ("attempts", (980, 515), MapScreenState("工业区", 3, 1, "专家")),
        ):
            with self.subTest(field=name):
                changed = image.copy()
                original = changed.getpixel(pixel)
                changed.putpixel(pixel, tuple(255 - c for c in original))
                self.assertEqual(read_map_screen(changed), expected)


if __name__ == "__main__":
    unittest.main()
