import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import attempt_ocr


ROOT = Path(__file__).resolve().parent.parent


def calibrated_frame():
    frame = Image.new("RGB", (1075, 698), (0, 0, 0))
    with Image.open(ROOT / "templates" / "attempt_label.png") as label:
        frame.paste(label.convert("RGB"), (819, 662))
    with Image.open(ROOT / "templates" / "attempt_100.png") as number:
        frame.paste(number.convert("RGB"), (899, 662))
    return frame


def zero_frame():
    frame = Image.new("RGB", (1075, 698), (0, 0, 0))
    with Image.open(ROOT / "templates" / "attempt_label_0.png") as label:
        frame.paste(label.convert("RGB"), (828, 662))
    with Image.open(ROOT / "templates" / "attempt_0.png") as number:
        frame.paste(number.convert("RGB"), (907, 662))
    return frame


def read(frame, level=True, expert=True):
    return attempt_ocr.read_attempts(frame, level_selected=level, expert_selected=expert)


class AttemptOcrTests(unittest.TestCase):
    def test_single_calibrated_value(self):
        self.assertEqual(read(calibrated_frame()), 100)
        self.assertEqual(read(zero_frame()), 0)

    def test_independent_label_and_zero_samples_agree(self):
        with Image.open(ROOT / "templates" / "attempt_label.png") as label_100, \
                Image.open(ROOT / "templates" / "attempt_label_0.png") as label_0, \
                Image.open(ROOT / "templates" / "attempt_100.png") as value_100, \
                Image.open(ROOT / "templates" / "attempt_0.png") as value_0:
            for threshold in (160, 200):
                with self.subTest(threshold=threshold):
                    self.assertTrue((attempt_ocr._mask(label_100, threshold) ==
                                     attempt_ocr._mask(label_0, threshold)).all())
                    self.assertTrue((attempt_ocr._mask(value_100.crop((8, 0, 18, 18)), threshold) ==
                                     attempt_ocr._mask(value_0, threshold)).all())

    def test_both_layouts_require_the_label(self):
        for frame, label_box in ((calibrated_frame(), (819, 662, 888, 679)),
                                 (zero_frame(), (828, 662, 897, 679))):
            with self.subTest(label_box=label_box):
                ImageDraw.Draw(frame).rectangle(label_box, fill="black")
                self.assertIsNone(read(frame))

    def test_zero_rejects_extra_digits_red_marks_and_occlusion(self):
        for box, color in (((900, 665, 902, 676), "white"),
                           ((920, 664, 926, 676), "white"),
                           ((990, 664, 994, 676), "white"),
                           ((908, 664, 916, 676), "black"),
                           ((930, 660, 932, 663), (220, 0, 0)),
                           ((930, 665, 932, 673), (255, 255, 0)),
                           ((830, 660, 832, 663), (220, 0, 0))):
            with self.subTest(box=box, color=color):
                image = zero_frame()
                ImageDraw.Draw(image).rectangle(box, fill=color)
                self.assertIsNone(read(image))
        self.assertIsNone(read(zero_frame(), expert=False))
        self.assertIsNone(read(zero_frame().resize((1705, 958))))

    def test_zero_cannot_be_misread_when_one_is_added_or_shifted(self):
        image = zero_frame()
        with Image.open(ROOT / "templates" / "attempt_100.png") as number:
            image.paste(number.crop((0, 0, 7, 18)).convert("RGB"), (898, 662))
        self.assertIsNone(read(image))
        shifted = Image.new("RGB", (1075, 698), (0, 0, 0))
        shifted.paste(zero_frame().crop((828, 659, 998, 683)), (829, 659))
        self.assertIsNone(read(shifted))

    def test_state_must_be_independently_verified_as_literal_true(self):
        image = calibrated_frame()
        for level, expert in ((False, True), (True, False), (None, True),
                              (True, None), (1, True), (True, 1)):
            with self.subTest(level=level, expert=expert):
                self.assertIsNone(read(image, level, expert))

    def test_invalid_input_and_unverified_geometry(self):
        for image in (None, object(), Image.new("RGB", (2560, 1368)),
                      calibrated_frame().resize((1074, 698))):
            with self.subTest(type=type(image), size=getattr(image, "size", None)):
                self.assertIsNone(read(image))

    def test_missing_label_or_occluded_digit_is_unknown(self):
        for box in ((819, 662, 888, 679), (900, 663, 904, 676),
                    (909, 664, 915, 676)):
            with self.subTest(box=box):
                image = calibrated_frame()
                ImageDraw.Draw(image).rectangle(box, fill="black")
                self.assertIsNone(read(image))

    def test_extra_prefix_suffix_and_digit_outside_row_are_rejected(self):
        # A visible extra glyph, sign or digit outside the expected height is
        # evidence that the number may be larger or the field is obstructed.
        for box in ((891, 666, 895, 676), (931, 664, 938, 676),
                    (980, 665, 984, 675), (912, 659, 914, 660)):
            with self.subTest(box=box):
                image = calibrated_frame()
                ImageDraw.Draw(image).rectangle(box, fill="white")
                self.assertIsNone(read(image))

    def test_nearby_digit_variation_is_not_guessed(self):
        image = calibrated_frame()
        # Add a white horizontal segment through the first zero, as an 8 might.
        ImageDraw.Draw(image).line((911, 670, 914, 670), fill="white")
        self.assertIsNone(read(image))

    def test_missing_or_corrupt_reference_fails_closed(self):
        image = calibrated_frame()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "templates").mkdir()
            with patch.object(attempt_ocr, "_ROOT", root):
                self.assertIsNone(read(image))
                Image.new("RGB", (70, 18), "white").save(root / "templates" / "attempt_label.png")
                Image.new("RGB", (28, 18), "white").save(root / "templates" / "attempt_100.png")
                self.assertIsNone(read(image))

    def test_unrelated_pixels_do_not_affect_recognition(self):
        image = calibrated_frame()
        ImageDraw.Draw(image).rectangle((0, 0, 500, 400), fill="white")
        self.assertEqual(read(image), 100)


if __name__ == "__main__":
    unittest.main()
