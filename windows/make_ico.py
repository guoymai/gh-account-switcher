# -*- coding: utf-8 -*-
"""生成打包用的 app.ico（与托盘图标一致）。"""
from PIL import Image, ImageDraw

BLUE = (10, 132, 255, 255)


def make():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.line((10, 24, 50, 24), fill=BLUE, width=6)
    d.polygon([(51, 24), (38, 15), (38, 33)], fill=BLUE)
    d.line((54, 42, 14, 42), fill=BLUE, width=6)
    d.polygon([(13, 42), (26, 33), (26, 51)], fill=BLUE)
    img.save("app.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    print("app.ico generated")


if __name__ == "__main__":
    make()
