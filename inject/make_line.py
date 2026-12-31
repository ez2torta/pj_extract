#!/usr/bin/env python3
"""Draw a one-line caption for the Japanese opening text (texture a9ea33f8).

The game shows the three 256x64 rows of that texture side by side, so it is
really a single 768x64 strip.
"""
import argparse
import os

from PIL import Image, ImageDraw, ImageFont

FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts', 'DejaVuSerif-Bold.ttf')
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


# Screen width in pixels of the five lines of the story text
STORY_WIDTHS = [120, 552, 456, 432, 552]


def render_story(lines, font_path=FONT):
    """Texture at ODEMO#1 +0x20000: nine 240x24 pieces that form five lines."""
    font = ImageFont.truetype(font_path, 19 * SCALE)
    stroke = 2 * SCALE
    strip = Image.new('RGBA', (240 * 9, 24))
    start = 0
    for text, width in zip(lines, STORY_WIDTHS):
        left, _, right, _ = font.getbbox(text, stroke_width=stroke)
        ascent, descent = font.getmetrics()
        ink = Image.new('RGBA', (right - left, ascent + descent + 2 * stroke))
        ImageDraw.Draw(ink).text((-left, stroke), text, font=font, fill='white',
                                 stroke_width=stroke, stroke_fill=(40, 30, 30, 255))
        ink = ink.resize((min(width, ink.width // SCALE), 24), Image.LANCZOS)
        strip.paste(ink, (start + (width - ink.width) // 2, 0))
        start += width
    out = Image.new('RGBA', (256, 256))
    for k in range(9):
        out.paste(strip.crop((k * 240, 0, k * 240 + 240, 24)), (0, k * 24))
    return out.point([round(v / 85) * 85 for v in range(256)] * 4)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('text', nargs='+', help='one phrase, or five lines with --story')
    ap.add_argument('--story', action='store_true', help='the five-line text before the caption')
    ap.add_argument('-o', '--output', required=True)
    args = ap.parse_args()
    if len(args.text) != (5 if args.story else 1):
        ap.error('give one phrase, or exactly five lines with --story')
    (render_story(args.text) if args.story else render(args.text[0])).save(args.output)
