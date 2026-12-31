#!/usr/bin/env python3
"""Draw a one-line caption for the Japanese opening text (texture a9ea33f8).

The game shows the three 256x64 rows of that texture side by side, so it is
really a single 768x64 strip.
"""
import argparse

from PIL import Image, ImageDraw, ImageFont

FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'
SCALE = 4                                   # supersampling


def render(text, font_path=FONT):
    font = ImageFont.truetype(font_path, 56 * SCALE)
    stroke = 3 * SCALE
    left, top, right, bottom = font.getbbox(text, stroke_width=stroke)
    ink = Image.new('RGBA', (right - left, bottom - top))
    ImageDraw.Draw(ink).text((-left, -top), text, font=font, fill='white',
                             stroke_width=stroke, stroke_fill=(40, 30, 30, 255))
    width = min(760, ink.width // SCALE)    # squeeze long phrases to fit
    height = min(60, ink.height // SCALE)
    strip = Image.new('RGBA', (768, 64))
    strip.paste(ink.resize((width, height), Image.LANCZOS), ((768 - width) // 2, (64 - height) // 2))
    out = Image.new('RGBA', (256, 256))
    for row in range(3):
        out.paste(strip.crop((row * 256, 0, row * 256 + 256, 64)), (0, row * 64))
    # Four levels per channel: smooth edges do not compress enough to fit the slot
    return out.point([round(v / 85) * 85 for v in range(256)] * 4)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('text')
    ap.add_argument('-o', '--output', default='a9ea33f8.png')
    args = ap.parse_args()
    render(args.text).save(args.output)
