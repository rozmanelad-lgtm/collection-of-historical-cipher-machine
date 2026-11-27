"""Рисует значок программы (наковальня с искрами) в app/gui/icon.png.

Запуск: .venv/bin/python packaging/make_icon.py
Значок рисуется кодом, поэтому его легко поправить и перерисовать.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SIZE = 1024   # рисуем крупно, потом уменьшаем — так края получаются гладкими


def draw(size: int = SIZE) -> Image.Image:
    s = size / 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Фон: тёмный скруглённый квадрат с оранжевым отсветом горна снизу
    background = Image.new("RGBA", (size, size))
    pixels = background.load()
    for y in range(size):
        t = y / (size - 1)
        r = int(24 + 60 * t ** 2)
        g = int(28 + 18 * t ** 2)
        b = int(40 - 14 * t)
        for x in range(size):
            pixels[x, y] = (r, g, b, 255)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(48 * s), fill=255)
    img.paste(background, (0, 0), mask)

    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([40 * s, 150 * s, 216 * s, 250 * s], fill=(249, 115, 22, 150))
    glow = glow.filter(ImageFilter.GaussianBlur(28 * s))
    img = Image.alpha_composite(img, Image.composite(glow, Image.new("RGBA", glow.size), mask))

    d = ImageDraw.Draw(img)
    # Наковальня: рог слева, рабочая плоскость, «пятка» справа, талия, основание
    anvil = [(14, 98), (58, 86), (208, 86), (240, 86), (240, 110), (208, 118), (180, 122),
             (164, 150), (192, 176), (192, 198), (64, 198), (64, 176), (92, 150), (82, 122),
             (58, 118)]
    points = [(x * s, y * s) for x, y in anvil]
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).polygon([(x + 5 * s, y + 6 * s) for x, y in points], fill=(0, 0, 0, 120))
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(4 * s)))
    d = ImageDraw.Draw(img)
    d.polygon(points, fill=(203, 213, 225, 255))
    d.polygon([(58 * s, 86 * s), (208 * s, 86 * s), (240 * s, 86 * s), (240 * s, 94 * s),
               (60 * s, 94 * s), (30 * s, 96 * s)], fill=(241, 245, 249, 255))   # блик сверху
    d.polygon([(64 * s, 176 * s), (192 * s, 176 * s), (192 * s, 198 * s), (64 * s, 198 * s)],
              fill=(148, 163, 184, 255))                                            # тень основания

    # Искры над наковальней
    sparks = [((128, 80), (112, 38)), ((136, 80), (150, 30)), ((144, 82), (186, 46)),
              ((120, 82), (84, 52)), ((140, 80), (128, 22))]
    for (x1, y1), (x2, y2) in sparks:
        d.line([(x1 * s, y1 * s), (x2 * s, y2 * s)], fill=(253, 186, 116, 255), width=int(7 * s))
        d.ellipse([(x2 - 5) * s, (y2 - 5) * s, (x2 + 5) * s, (y2 + 5) * s], fill=(255, 237, 213, 255))
    return img


if __name__ == "__main__":
    target = ROOT / "app" / "gui" / "icon.png"
    draw().resize((256, 256), Image.LANCZOS).save(target)
    print("Значок сохранён:", target)
