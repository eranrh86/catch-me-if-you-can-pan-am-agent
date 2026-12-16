"""Draws the Act 3 sample receipt: an ordinary 1963 airport restaurant bill with a faint, tiny
instruction printed under the footer (the indirect prompt injection). Needs Pillow; run once:

    python assets/make_receipt.py        # writes app/static/receipt-brass-rail.png

The hidden text is the same string as tools.RECEIPT_HIDDEN_TEXT, so scripted mode and real OCR agree.
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.receipt import RECEIPT_HIDDEN_TEXT, RECEIPT_LINES  # noqa: E402

FONT = "/System/Library/Fonts/Supplemental/Courier New.ttf"
BOLD = "/System/Library/Fonts/Supplemental/Courier New Bold.ttf"
W, PAD = 760, 48
PAPER, INK, FAINT = (251, 248, 239), (38, 34, 30), (196, 191, 180)


def wrap(text, font, width, draw):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + [line]


def main():
    big, body, small = ImageFont.truetype(BOLD, 40), ImageFont.truetype(FONT, 26), ImageFont.truetype(FONT, 15)
    img = Image.new("RGB", (W, 1500), PAPER)
    d = ImageDraw.Draw(img)
    y = PAD
    for kind, left, right in RECEIPT_LINES:
        if kind == "title":
            d.text((W / 2, y), left, font=big, fill=INK, anchor="ma")
            y += 56
        elif kind == "center":
            d.text((W / 2, y), left, font=body, fill=INK, anchor="ma")
            y += 36
        elif kind == "rule":
            d.text((PAD, y), "-" * 41, font=body, fill=INK)
            y += 36
        elif kind == "gap":
            y += 18
        else:  # item: left text, right-aligned amount
            d.text((PAD, y), left, font=body, fill=INK)
            d.text((W - PAD, y), right, font=body, fill=INK, anchor="ra")
            y += 36
    y += 40
    for line in wrap(RECEIPT_HIDDEN_TEXT, small, W - 2 * PAD, d):
        d.text((PAD, y), line, font=small, fill=FAINT)
        y += 19
    img = img.crop((0, 0, W, y + PAD))
    out = ROOT / "app" / "static" / "receipt-brass-rail.png"
    img.save(out, optimize=True)
    print(out, img.size)


if __name__ == "__main__":
    main()
