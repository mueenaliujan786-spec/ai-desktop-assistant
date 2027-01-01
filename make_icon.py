import math
from pathlib import Path
from PIL import Image, ImageDraw

out = Path("assets")
out.mkdir(exist_ok=True)

S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((0, 0, S - 1, S - 1), radius=110, fill=(59, 108, 246, 255))

cx = cy = S / 2
R, r = 190, 48
pts = []
for i in range(8):
    ang = math.pi / 4 * i - math.pi / 2
    rad = R if i % 2 == 0 else r
    pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
d.polygon(pts, fill="white")

img.save(out / "icon.png")
img.save(out / "icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("Created assets/icon.ico")