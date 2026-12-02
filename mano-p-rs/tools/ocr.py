#!/usr/bin/env python3
"""OCR a screenshot with tesseract, including dark-mode (light-on-dark) text.

Dark UIs (Notes, WeChat, terminal themes) render light text on a dark
background, which tesseract reads poorly. We OCR the original image and an
inverted copy, then merge both results.

Usage: ocr.py <image> [lang]
Prints the merged OCR text on stdout.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESSDATA_DIR = os.path.join(PROJECT, "tessdata")
PSM_MODES = ("6", "11")


def _tesseract(image: str, lang: str, modes=PSM_MODES) -> str:
    base = ["tesseract", image, "stdout", "-l", lang]
    if os.path.isdir(TESSDATA_DIR):
        base += ["--tessdata-dir", TESSDATA_DIR]
    chunks = []
    for psm in modes:
        try:
            proc = subprocess.run([*base, "--psm", psm], capture_output=True,
                                  text=True, timeout=90)
        except Exception:
            continue
        if proc.returncode == 0 and proc.stdout.strip():
            chunks.append(proc.stdout)
    return "\n".join(chunks)


def _scaled_copy(image: str, scale: int, invert: bool = False) -> "str | None":
    """Write an upscaled (optionally inverted) PNG to a temp file."""
    try:
        from PIL import Image, ImageOps
    except Exception:
        return None
    try:
        with Image.open(image) as img:
            rgb = img.convert("RGB")
            if scale and scale != 1:
                rgb = rgb.resize((rgb.width * scale, rgb.height * scale), Image.LANCZOS)
            if invert:
                rgb = ImageOps.invert(rgb)
            handle = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            handle.close()
            rgb.save(handle.name)
            return handle.name
    except Exception:
        return None


def main(argv: list) -> int:
    if len(argv) < 2:
        print("usage: ocr.py <image> [lang]", file=sys.stderr)
        return 2
    image = argv[1]
    lang = argv[2] if len(argv) > 2 else "chi_sim+eng"
    if not os.path.isfile(image):
        print("", end="")
        return 1

    texts = []
    # 2x upscale: small UI text (note titles, table cells) is simply skipped by
    # tesseract at 1x, and 3x is worse than 2x.
    scaled = _scaled_copy(image, 2)
    if scaled:
        try:
            texts.append(_tesseract(scaled, lang, ("6", "11")))
            inverted = _scaled_copy(image, 2, invert=True)
            if inverted:
                try:
                    texts.append(_tesseract(inverted, lang, ("11",)))
                finally:
                    try:
                        os.unlink(inverted)
                    except OSError:
                        pass
        finally:
            try:
                os.unlink(scaled)
            except OSError:
                pass
    else:
        texts.append(_tesseract(image, lang))

    merged = "\n".join(text for text in texts if text)
    print(merged)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
