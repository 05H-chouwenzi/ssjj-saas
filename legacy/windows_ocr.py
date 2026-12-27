"""Local Windows OCR for explicitly selected image regions.

Coordinates are Pillow-style (left, top, right, bottom), with exclusive right
and bottom edges. Windows.Media.Ocr does not provide confidence scores.
"""
import base64
import io
import json
import os
from pathlib import Path
import subprocess

from PIL import Image


class WindowsOCRError(RuntimeError):
    """OCR is unavailable or failed; no image or OCR text is included."""


def recognize(image, box, language="zh-Hans-CN", timeout=30):
    """Recognize only *box* of a Pillow image, returning text and confidence.

    No files are created. The child process receives only the cropped image.
    Confidence is always None because Windows.Media.Ocr does not expose it.
    """
    if not isinstance(image, Image.Image):
        raise TypeError("image must be a Pillow image")
    if (not isinstance(box, (tuple, list)) or len(box) != 4
            or any(type(value) is not int for value in box)):
        raise ValueError("box must contain four integer coordinates")
    left, top, right, bottom = box
    if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError("box must be nonempty and within the image")
    if language not in ("zh-Hans-CN", "en-US"):
        raise ValueError("unsupported OCR language")
    if os.name != "nt":
        raise WindowsOCRError("Windows OCR requires Windows")
    buffer = io.BytesIO()
    image.crop(box).convert("RGB").save(buffer, format="PNG")
    request = json.dumps({"image": base64.b64encode(buffer.getvalue()).decode("ascii"),
                          "language": language})
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    script = Path(__file__).resolve().with_name("windows_ocr.ps1")
    try:
        result = subprocess.run([str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive",
                                 "-File", str(script)], input=request, capture_output=True,
                                text=True, encoding="utf-8", timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
        response = json.loads(result.stdout)
        if not isinstance(response, dict) or not isinstance(response.get("text"), str):
            raise ValueError("invalid response")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise WindowsOCRError("Windows OCR failed or is unavailable") from None
    return {"text": response["text"], "confidence": None}
