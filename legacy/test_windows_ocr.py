import base64
import io
import json
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
import windows_ocr


class WindowsOCRTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new('RGB', (8, 6), 'red')
        self.image.paste('blue', (2, 1, 5, 4))
        self.os_patch = patch.object(windows_ocr, 'os', SimpleNamespace(name='nt', environ={}))
        self.os_patch.start()
        self.addCleanup(self.os_patch.stop)

    def test_only_cropped_pixels_passed_via_stdin(self):
        def run(args, **kwargs):
            self.assertNotIn('blue', str(args))
            self.assertEqual(args[-2], '-File')
            payload = json.loads(kwargs['input'])
            self.assertEqual(payload['language'], 'en-US')
            with Image.open(io.BytesIO(base64.b64decode(payload['image']))) as cropped:
                self.assertEqual(cropped.size, (3, 3))
                self.assertTrue(all(cropped.getpixel((x, y)) == (0, 0, 255)
                                    for x in range(3) for y in range(3)))
            self.assertTrue(kwargs['capture_output'])
            return SimpleNamespace(stdout='{"text":"100"}')
        with patch.object(windows_ocr.subprocess, 'run', side_effect=run):
            self.assertEqual(windows_ocr.recognize(self.image, (2, 1, 5, 4), 'en-US'),
                             {'text': '100', 'confidence': None})

    def test_invalid_regions_and_language_do_not_invoke_child(self):
        with patch.object(windows_ocr.subprocess, 'run') as run:
            for box in (None, (0, 0, 9, 6), (-1, 0, 2, 2), (0, 0, 0, 1),
                        (0, 0, True, 1), (0., 0, 1, 1)):
                with self.subTest(box=box), self.assertRaises(ValueError):
                    windows_ocr.recognize(self.image, box)
            with self.assertRaises(ValueError):
                windows_ocr.recognize(self.image, (0, 0, 1, 1), 'en-US; malicious')
            run.assert_not_called()

    def test_child_failure_does_not_expose_output(self):
        error = subprocess.CalledProcessError(1, ['private'], output='secret', stderr='secret')
        with patch.object(windows_ocr.subprocess, 'run', side_effect=error):
            with self.assertRaises(windows_ocr.WindowsOCRError) as caught:
                windows_ocr.recognize(self.image, (0, 0, 1, 1))
        self.assertNotIn('secret', str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_bad_response_and_timeout_fail_closed(self):
        for value in (SimpleNamespace(stdout='{}'), subprocess.TimeoutExpired('private', 1)):
            with self.subTest(value=type(value)), patch.object(
                    windows_ocr.subprocess, 'run', side_effect=value if isinstance(value, Exception) else None,
                    return_value=value):
                with self.assertRaises(windows_ocr.WindowsOCRError):
                    windows_ocr.recognize(self.image, (0, 0, 1, 1))


if __name__ == '__main__':
    unittest.main()
