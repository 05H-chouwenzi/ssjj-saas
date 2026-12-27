import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageDraw

from engine.controller import AdventureController
from core.model import Action, Screen
from vision.settlement import VisualAdapter, WindowCapture


SAMPLES = Path(__file__).resolve().parent.parent / "samples"
RECT = (100, -40, 1920, 1080)


def sample(name):
    with Image.open(SAMPLES / name) as image:
        return image.convert("RGB")


class VisualAdapterTests(unittest.TestCase):
    def test_default_and_denied_capture_are_unknown(self):
        self.assertEqual(VisualAdapter().observe().screen, Screen.UNKNOWN)
        gate_calls = []
        source = WindowCapture("game", lambda: gate_calls.append(1) or False)
        self.assertEqual(VisualAdapter(source).observe().screen, Screen.UNKNOWN)
        self.assertEqual(gate_calls, [])
        source.set_capture_authorized(True)
        self.assertEqual(VisualAdapter(source).observe().screen, Screen.UNKNOWN)
        self.assertEqual(gate_calls, [1])
        source.set_capture_authorized(False)
        self.assertEqual(VisualAdapter(source).observe().screen, Screen.UNKNOWN)
        self.assertEqual(gate_calls, [1])
        with self.assertRaises(TypeError):
            source.set_capture_authorized(1)

    def test_settlement_confirmation_and_exit(self):
        adapter = VisualAdapter()
        for name, screen in (("quit_btn.jpg", Screen.CONFIRM), ("loading.jpg", Screen.EXIT)):
            with self.subTest(name=name):
                result = adapter.analyze(sample(name), RECT)
                self.assertEqual(result.screen, screen)
                self.assertTrue(result.action_available)
                self.assertIsNone(result.selected_level)
                self.assertIsNone(result.attempts)
                x, y = adapter.last_action_position
                self.assertTrue(RECT[0] + 880 <= x <= RECT[0] + 1060)
                self.assertTrue(RECT[1] + 420 <= y <= RECT[1] + 690)
        # The file named "loading" is actually a settlement screen, not loading.
        self.assertNotEqual(result.screen, Screen.LOADING)

    def test_no_action_without_exact_screen_geometry(self):
        adapter = VisualAdapter()
        image = sample("quit_btn.jpg")
        for rect in (None, (0, 0, 1920, 1079), (0., 0, 1920, 1080)):
            with self.subTest(rect=rect):
                result = adapter.analyze(image, rect)
                self.assertEqual(result.screen, Screen.CONFIRM)
                self.assertFalse(result.action_available)
                self.assertIsNone(adapter.last_action_position)
        controller = AdventureController()
        controller.resume()
        self.assertEqual(controller.observe(result, 0).action, Action.WAIT)

    def test_other_samples_and_changed_geometry_never_guess_battle(self):
        adapter = VisualAdapter()
        names = ("c2.jpg", "c3.jpg", "chat_closed.jpg", "chat_open.jpg",
                 "finish_ok.jpg", "inroom.jpg", "lobby.jpg", "lobby_back.jpg",
                 "lobby_flow.jpg", "roomfull.jpg", "after_ok.jpg")
        for name in names:
            with self.subTest(name=name):
                result = adapter.analyze(sample(name), RECT)
                self.assertEqual(result.screen, Screen.UNKNOWN)
                self.assertFalse(result.action_available)
                self.assertIsNone(adapter.last_action_position)

    def test_settlement_is_read_at_another_size(self):
        # The regions are scaled to the frame, so a client of another size is
        # read as well instead of being rejected outright.
        adapter = VisualAdapter()
        image = sample("confirm.jpg")
        result = adapter.analyze(image, (0, 0, image.width, image.height))
        self.assertEqual(result.screen, Screen.CONFIRM)
        self.assertTrue(result.action_available)

    def test_button_or_anchor_occluded_is_unknown(self):
        adapter = VisualAdapter()
        for name, box in (("quit_btn.jpg", (890, 415, 1070, 485)),
                          ("loading.jpg", (870, 625, 1020, 700)),
                          ("loading.jpg", (820, 43, 1100, 99))):
            with self.subTest(name=name, box=box):
                image = sample(name)
                ImageDraw.Draw(image).rectangle(box, fill="black")
                result = adapter.analyze(image, RECT)
                self.assertEqual(result.screen, Screen.UNKNOWN)
                self.assertIsNone(adapter.last_action_position)

    def test_failed_next_capture_clears_coordinates(self):
        frames = iter([(sample("quit_btn.jpg"), RECT), None])
        adapter = VisualAdapter(lambda: next(frames))
        self.assertTrue(adapter.observe().action_available)
        self.assertIsNotNone(adapter.last_action_position)
        self.assertEqual(adapter.observe().screen, Screen.UNKNOWN)
        self.assertIsNone(adapter.last_action_position)
        self.assertEqual(adapter.observe().screen, Screen.UNKNOWN)  # source raises
        self.assertIsNone(adapter.last_action_position)

    def test_missing_reference_is_unknown(self):
        adapter = VisualAdapter()
        with patch("vision.settlement._ROOT", Path("does-not-exist")):
            result = adapter.analyze(sample("quit_btn.jpg"), RECT)
        self.assertEqual(result.screen, Screen.UNKNOWN)
        self.assertIsNone(adapter.last_action_position)

    def test_window_capture_reads_only_bounded_region_and_requires_focus(self):
        grabbed = []
        unstable = [False]
        frame = sample("quit_btn.jpg")
        window = SimpleNamespace(title="game", _hWnd=123, left=100, top=200,
                                 width=1920, height=1080)
        user32 = SimpleNamespace(GetForegroundWindow=lambda: 123, IsIconic=lambda hwnd: False)

        class FakeMss:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def grab(self, area):
                grabbed.append(area)
                w, h = area["width"], area["height"]
                x, y = area["left"] - window.left, area["top"] - window.top
                pixels = frame.crop((x, y, x + w, y + h)).tobytes()
                if unstable[0] and len(grabbed) % 6 == 4:
                    pixels = bytes([pixels[0] ^ 1]) + pixels[1:]
                return SimpleNamespace(width=w, height=h, rgb=pixels)

        modules = {"ctypes": SimpleNamespace(windll=SimpleNamespace(user32=user32)),
                   "mss": SimpleNamespace(mss=FakeMss),
                   "pygetwindow": SimpleNamespace(getWindowsWithTitle=lambda title: [window])}
        with patch.dict(sys.modules, modules):
            source = WindowCapture("game", lambda: True)
            self.assertIsNone(source())
            self.assertEqual(grabbed, [])
            source.set_capture_authorized(True)
            image, rect = source()
            self.assertEqual(rect, (100, 200, 1920, 1080))
            self.assertEqual(image.size, (1920, 1080))
            areas = [{"left": 920, "top": 243, "width": 280, "height": 56},
                     {"left": 998, "top": 621, "width": 165, "height": 61},
                     {"left": 978, "top": 830, "width": 140, "height": 64}]
            self.assertEqual(grabbed, areas * 2)
            result = VisualAdapter().analyze(image, rect)
            self.assertEqual(result.screen, Screen.CONFIRM)
            self.assertTrue(result.action_available)
            unstable[0] = True
            adapter = VisualAdapter(source)
            self.assertEqual(adapter.observe().screen, Screen.UNKNOWN)
            self.assertIsNone(adapter.last_action_position)
            self.assertEqual(grabbed, areas * 4)
            user32.GetForegroundWindow = lambda: 999
            self.assertIsNone(source())
            self.assertEqual(len(grabbed), 12)
            user32.GetForegroundWindow = lambda: 123
            window.width = 1231
            window.height = 745
            self.assertIsNone(source())
            self.assertEqual(len(grabbed), 12)
            window.width, window.height = 1920, 1080
            unstable[0] = False
            frame = sample("loading.jpg")
            exit_result = adapter.observe()
            self.assertEqual(exit_result.screen, Screen.EXIT)
            self.assertTrue(exit_result.action_available)
            self.assertEqual(grabbed, areas * 6)
            permits = iter([True, True, False])
            source.allow_capture = lambda: next(permits, False)
            self.assertEqual(adapter.observe().screen, Screen.UNKNOWN)
            self.assertEqual(len(grabbed), 19)
            self.assertIsNone(adapter.last_action_position)


if __name__ == "__main__":
    unittest.main()
