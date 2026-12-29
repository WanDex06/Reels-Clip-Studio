"""Dibuja icono.ico: un clip vertical con el boton de reproducir."""
import sys
from PIL import Image, ImageDraw

S = 1024
grad = Image.new("RGB", (1, S))
for y in range(S):
    t = y / S
    grad.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip((43, 134, 255), (9, 78, 190))))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle((32, 32, S - 32, S - 32), 230, fill=255)
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
img.paste(grad.resize((S, S)), (0, 0), mask)
d = ImageDraw.Draw(img)
d.rounded_rectangle((312, 172, 712, 852), 96, fill="white")
d.polygon([(436, 392), (436, 632), (632, 512)], fill=(11, 95, 214))
d.line([(436, 392), (436, 632), (632, 512), (436, 392)], fill=(11, 95, 214), width=36, joint="curve")
img.save(sys.argv[1], sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
