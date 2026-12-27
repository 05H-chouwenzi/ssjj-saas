import json
import struct
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "config" / "level_layouts.json"


class LevelLayoutsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(DATA.read_text(encoding="utf-8"))
        cls.samples = cls.data["samples"]

    def test_sample_index_and_crop_match_original_index(self):
        index_text = (ROOT / self.data["source_index"]).read_text(encoding="utf-8")
        self.assertRegex(index_text, r"原图坐标均为\s*\(370,\s*96,\s*808,\s*324\)")
        self.assertEqual(
            [sample["image"] for sample in self.samples],
            [f"sanitized_docx_samples/map_{i:02}.png" for i in range(1, 13)],
        )
        for sample in self.samples:
            with self.subTest(image=sample["image"]):
                self.assertEqual(sample["crop_source_box"], [370, 96, 808, 324])
                left, top, right, bottom = sample["crop_source_box"]
                self.assertEqual(sample["image_size"], [right - left, bottom - top])
                with (ROOT / sample["image"]).open("rb") as image:
                    header = image.read(24)
                self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(header[12:16], b"IHDR")
                self.assertEqual(list(struct.unpack(">II", header[16:24])), sample["image_size"])

    def test_page_counts_numbers_and_coordinate_bounds(self):
        self.assertEqual(self.data["layout_rules"]["other_chapters"]["page_1_ordinary_count"], 6)
        self.assertEqual(self.data["layout_rules"]["other_chapters"]["page_2_ordinary_count"], 4)
        self.assertEqual(self.data["layout_rules"]["island"]["page_1_ordinary_count"], 7)
        self.assertEqual(self.data["layout_rules"]["island"]["page_2_ordinary_count"], 5)
        for i, sample in enumerate(self.samples):
            with self.subTest(image=sample["image"]):
                page = i % 2 + 1
                layout = "island" if i >= 10 else "other_chapters"
                self.assertEqual((sample["page"], sample["layout"]), (page, layout))
                expected = self.data["layout_rules"][layout][f"page_{page}_ordinary_count"]
                self.assertEqual(len(sample["nodes"]), expected)
                if page == 2:
                    self.assertEqual(sample["chapter"], self.samples[i - 1]["chapter"])
                numbers = []
                width, height = sample["image_size"]
                for node in sample["nodes"]:
                    number, center = node["level"], node["center"]
                    if number is not None:
                        self.assertIs(type(number), int)
                        self.assertGreaterEqual(number, 1)
                        self.assertLessEqual(number, 12 if layout == "island" else 10)
                        numbers.append(number)
                    if center is None:
                        self.assertTrue(node.get("unknown_reason"))
                    else:
                        self.assertIsNotNone(number)
                        self.assertNotIn("unknown_reason", node)
                        self.assertEqual(len(center), 2)
                        self.assertTrue(all(type(value) is int for value in center))
                        self.assertTrue(0 <= center[0] < width and 0 <= center[1] < height)
                self.assertEqual(len(numbers), len(set(numbers)))

    def test_uncertain_observations_remain_unknown(self):
        samples = {Path(sample["image"]).name: sample for sample in self.samples}
        # These placeholders must not acquire coordinates or guessed numbers.
        for name, count in {"map_02.png": 1, "map_03.png": 3, "map_05.png": 1,
                            "map_07.png": 1, "map_08.png": 1, "map_09.png": 1,
                            "map_10.png": 1, "map_11.png": 2}.items():
            with self.subTest(image=name):
                unknown = [node for node in samples[name]["nodes"] if node["center"] is None]
                self.assertEqual(len(unknown), count)
                self.assertEqual(sum(node["level"] is not None for node in unknown),
                                 1 if name == "map_03.png" else 0)
        unmarked = next(node for node in samples["map_03.png"]["nodes"] if node["level"] == 5)
        self.assertIsNone(unmarked["center"])
        self.assertIn("没有红圈", unmarked["unknown_reason"])

    def test_confirmed_landmarks_and_calibration_warning(self):
        samples = {Path(sample["image"]).name: sample for sample in self.samples}
        for name, number, center in [
            ("map_01.png", 1, [30, 62]), ("map_04.png", 10, [271, 32]),
            ("map_11.png", 1, [120, 212]), ("map_12.png", 12, [361, 57]),
        ]:
            with self.subTest(image=name, level=number):
                node = next(node for node in samples[name]["nodes"] if node["level"] == number)
                self.assertEqual(node["center"], center)
        warning = self.data["coordinate_system"]["calibration_warning"]
        self.assertIn("不能直接用于当前窗口点击", warning)
        self.assertIn("校准", warning)


if __name__ == "__main__":
    unittest.main()
