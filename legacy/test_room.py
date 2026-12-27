# -*- coding: utf-8 -*-
"""房间筛选及保守识别的独立测试。"""
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import gvision as gv


class EligibilityTests(unittest.TestCase):
    def test_accepted_combinations(self):
        for level in (4, 6, 7):
            for count in (3, 4, 5):
                with self.subTest(level=level, count=count):
                    self.assertTrue(gv._eligible_room("expert", level, count, False, True))

    def test_unknown_and_disallowed_fields_fail_closed(self):
        cases = [
            ("unknown", 4, 3, False, True),
            ("nightmare", 4, 3, False, True),
            ("expert", None, 3, False, True),
            ("expert", 5, 3, False, True),
            ("expert", True, 3, False, True),
            ("expert", 4, None, False, True),
            ("expert", 4, "3", False, True),
            ("expert", 4, 2, False, True),
            ("expert", 4, 6, False, True),
            ("expert", 4, 3, None, True),
            ("expert", 4, 3, True, True),
            ("expert", 4, 3, False, None),
            ("expert", 4, 3, False, False),
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assertFalse(gv._eligible_room(*case))


class RecognitionTests(unittest.TestCase):
    def test_missing_count_categories_are_unknown_even_if_four_matches(self):
        with patch.object(gv, "_template_exists", side_effect=lambda n: n not in ("n_3", "n_5")), \
             patch.object(gv, "match_score") as match:
            self.assertEqual(gv._classify_templates(None, gv.CNT_TPLS, 0, 0), (None, {}))
            match.assert_not_called()

    def test_full_count_classifier_and_ambiguous_scores(self):
        with patch.object(gv, "_template_exists", return_value=True):
            for n in range(1, 7):
                with self.subTest(n=n), patch.object(gv, "match_score", side_effect=lambda _, name, *a, **k: 0.9 if name == f"n_{n}" else 0.3):
                    self.assertEqual(gv._classify_templates(None, gv.CNT_TPLS, 0, 0)[0], f"n_{n}")
            with patch.object(gv, "match_score", return_value=0.8):
                self.assertIsNone(gv._classify_templates(None, gv.CNT_TPLS, 0, 0)[0])
            with patch.object(gv, "match_score", return_value=0.1):
                self.assertIsNone(gv._classify_templates(None, gv.CNT_TPLS, 0, 0)[0])
            with patch.object(gv, "match_score", return_value=float("nan")):
                self.assertIsNone(gv._classify_templates(None, gv.CNT_TPLS, 0, 0)[0])
            with patch.object(gv, "match_score", side_effect=OSError("bad template")):
                self.assertEqual(gv._classify_templates(None, gv.CNT_TPLS, 0, 0), (None, {}))

    def test_lock_nonmatch_is_unknown_not_unlocked(self):
        with patch.object(gv, "_template_exists", return_value=True):
            with patch.object(gv, "_max_of", return_value=0.3):
                self.assertEqual(gv._recognize_lock(None, 0, 0), (None, 0.3))
            with patch.object(gv, "_max_of", return_value=0.8):
                self.assertEqual(gv._recognize_lock(None, 0, 0), (True, 0.8))
            with patch.object(gv, "_max_of", side_effect=OSError):
                self.assertEqual(gv._recognize_lock(None, 0, 0), (None, None))

    def test_count_stays_unknown_even_with_complete_templates_and_other_fields_valid(self):
        with patch.object(gv, "_template_exists", return_value=True), \
             patch.object(gv, "_classify_templates", return_value=("d_expert", {})) as classify, \
             patch.object(gv, "_recognize_expert_level", return_value=4), \
             patch.object(gv, "_recognize_lock", return_value=(False, 0.1)), \
             patch.object(gv, "_recognize_starting", return_value=(True, 0.9)):
            room = gv.judge_row(None, None, 1, count_x=1290)
        self.assertIsNone(room["count"])
        self.assertFalse(room["ok"])
        classify.assert_called_once()  # 难度可以分类，但人数必须先验证分母。

    def test_judge_row_requires_location_and_all_fields(self):
        with patch.object(gv, "_classify_templates", return_value=("d_expert", {"d_expert": 0.9})), \
             patch.object(gv, "_recognize_count", return_value=("n_5", {"n_5": 0.9})), \
             patch.object(gv, "_recognize_expert_level", return_value=7), \
             patch.object(gv, "_recognize_lock", return_value=(False, 0.1)), \
             patch.object(gv, "_recognize_starting", return_value=(True, 0.9)):
            self.assertTrue(gv.judge_row(None, None, 1, count_x=1290)["ok"])
            self.assertFalse(gv.judge_row(None, None, 1, count_x=None)["ok"])

    def test_actual_templates_and_sample_fail_closed(self):
        with Image.open(gv.os.path.join(gv.HERE, "samples", "lobby.jpg")) as image:
            image = gv.to_ref(image.convert("RGB"))
        rgb = np.asarray(image, dtype=np.float32)
        prepped = gv.prep_full(gv.gray_of(image))
        rows = gv.scan_rooms(rgb, prepped, rows=3, count_x=1111)
        self.assertTrue(all(r["expert_level"] is None for r in rows))
        self.assertTrue(all(r["count"] is None for r in rows))
        self.assertTrue(all(r["has_lock"] is not False for r in rows))
        self.assertTrue(all(not r["ok"] for r in rows))
        self.assertIsNone(gv.pick_room(rgb, prepped, rows=3, count_x=1111))


class SelectionTests(unittest.TestCase):
    def test_visible_rows_sorted_by_count_stably_for_existing_caller(self):
        data = [
            {"row": 1, "count": 3, "ok": True},
            {"row": 2, "count": 5, "ok": True},
            {"row": 3, "count": None, "ok": False},
            {"row": 4, "count": 5, "ok": True},
            {"row": 5, "count": 4, "ok": True},
            {"row": 6, "count": 5, "ok": True},
        ]
        with patch.object(gv, "judge_row", side_effect=lambda _rgb, _prep, row, *args: data[row - 1]):
            rooms = gv.scan_rooms(None, None, rows=5, count_x=100)
            self.assertEqual([r["row"] for r in rooms], [2, 4, 5, 1, 3])
            self.assertEqual(gv.pick_room(None, None, rows=5, count_x=100)["row"], 2)
            self.assertEqual(gv.scan_rooms(None, None, rows=0), [])
            self.assertIsNone(gv.pick_room(None, None, rows=0))

    def test_scan_to_pick_with_recognized_and_unknown_fields(self):
        counts = [("n_3", {}), ("n_5", {}), ("n_5", {}), ("n_4", {})]
        with patch.object(gv, "_classify_templates", return_value=("d_expert", {})), \
             patch.object(gv, "_recognize_count", side_effect=counts), \
             patch.object(gv, "_recognize_expert_level", side_effect=[4, 6, None, 7]), \
             patch.object(gv, "_recognize_lock", side_effect=[(False, 0.1)] * 4), \
             patch.object(gv, "_recognize_starting", side_effect=[(True, 0.9)] * 4):
            rooms = gv.scan_rooms(None, None, rows=4, count_x=1290)
        self.assertEqual([r["row"] for r in rooms], [2, 4, 1, 3])
        self.assertEqual([r["ok"] for r in rooms], [True, True, True, False])

    def test_scan_never_exceeds_visible_row_limit(self):
        with patch.object(gv, "judge_row", return_value={"row": 1, "count": None, "ok": False}) as judge:
            self.assertEqual(len(gv.scan_rooms(None, None, rows=100)), gv.MAX_ROWS)
            self.assertEqual(judge.call_count, gv.MAX_ROWS)

    def test_no_match_returns_none(self):
        with patch.object(gv, "judge_row", return_value={"row": 1, "count": None, "ok": False}):
            self.assertIsNone(gv.pick_room(None, None, rows=1))


if __name__ == "__main__":
    unittest.main()
