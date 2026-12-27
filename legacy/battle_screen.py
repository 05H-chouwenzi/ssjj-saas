"""Conservative, wait-only recognition of the captured combat HUD."""
import numpy as np
from PIL import Image


def recognize_battle(image, recognizer=None):
    """Return True only when the score label and central red reticle are visible.

    This identifies a wait-only game state; it never provides coordinates for
    gameplay input. Unrecognized layouts return False.
    """
    if not isinstance(image, Image.Image) or image.width < 800 or image.height < 600:
        return False
    if recognizer is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            recognizer = RapidOCR()
        except Exception:
            return False
    frame = image.convert('RGB').resize((1920, 1080), Image.Resampling.LANCZOS)
    crop = frame.crop((770, 4, 910, 42)).resize((560, 152), Image.Resampling.LANCZOS)
    try:
        result, _ = recognizer(np.asarray(crop)[:, :, ::-1].copy())
    except Exception:
        return False
    hits = [entry for entry in (result or ()) if len(entry) >= 3
            and isinstance(entry[1], str) and '当前分数' == entry[1].replace(' ', '')
            and isinstance(entry[2], (float, int)) and float(entry[2]) >= 0.90]
    if len(hits) != 1:
        return False
    reticle = np.asarray(frame.convert('RGB'))[515:550, 928:972].astype(np.int16)
    red, green, blue = reticle[:, :, 0], reticle[:, :, 1], reticle[:, :, 2]
    pixels = (red > 120) & (red * 10 > green * 13) & (red * 10 > blue * 13)
    count = int(pixels.sum())
    return 6 <= count <= 220
