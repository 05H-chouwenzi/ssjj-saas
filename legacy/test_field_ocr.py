import unittest
from PIL import Image
from field_ocr import FieldOCR


class FakeOCR:
    def __init__(self, *responses):
        self.responses = iter(responses)

    def __call__(self, image, **kwargs):
        return next(self.responses), None


class FieldOcrTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new('RGB', (40, 18), 'white')

    def test_best_parsing_variant_wins(self):
        ocr = FieldOCR(FakeOCR([['专家7', .97]], [['专家7', .96]]))
        self.assertEqual(ocr.expert(self.image), 7)
        # A disagreement is settled by the more confident variant; the parser
        # still decides what is a valid value at all.
        ocr = FieldOCR(FakeOCR([['专家7', .97]], [['专家5', .96]]))
        self.assertEqual(ocr.expert(self.image), 7)
        # A value below the gate stays unknown even when the other one is good.
        ocr = FieldOCR(FakeOCR([['专家7', .40]], [['专家7', .99]]))
        self.assertEqual(ocr.expert(self.image), 7)
        ocr = FieldOCR(FakeOCR([['专家7', .40]], [['专家7', .45]]))
        self.assertIsNone(ocr.expert(self.image))

    def test_rejects_capacity_not_equal_to_six(self):
        ocr = FieldOCR(FakeOCR([['5/12', .99]], [['5/12', .99]]))
        self.assertIsNone(ocr.players(self.image))

    def test_attempts_require_independent_state_evidence(self):
        ocr = FieldOCR(FakeOCR([['0', .99]], [['0', .99]]))
        self.assertIsNone(ocr.attempts(self.image, label_verified=True,
                                       level_selected=True, expert_selected=False))
        self.assertEqual(ocr.attempts(self.image, label_verified=True,
                                      level_selected=True, expert_selected=True), 0)

    def test_errors_and_bad_geometry_are_unknown(self):
        ocr = FieldOCR(FakeOCR(None))
        self.assertIsNone(ocr.expert(self.image))
        self.assertIsNone(ocr.expert(Image.new('RGB', (3, 3))))
        with self.assertRaises(ValueError):
            FieldOCR(FakeOCR(), min_score=.2)


if __name__ == '__main__':
    unittest.main()
