"""Crude day->night grade so PAN2 starts from a dark frame.

Usage: python nightgrade.py in.jpg out.png [darkness 0-1]
"""
import sys
from PIL import Image, ImageEnhance

src, dst = sys.argv[1], sys.argv[2]
dark = float(sys.argv[3]) if len(sys.argv) > 3 else 0.75

im = Image.open(src).convert("RGB")
im = ImageEnhance.Brightness(im).enhance(1 - dark)    # lower exposure
im = ImageEnhance.Color(im).enhance(0.6)              # desaturate
r, g, b = im.split()                                  # cool blue night cast
r = r.point(lambda v: int(v * 0.75))
g = g.point(lambda v: int(v * 0.85))
b = b.point(lambda v: min(255, int(v * 1.15 + 8)))
Image.merge("RGB", (r, g, b)).save(dst)
print("saved", dst)
