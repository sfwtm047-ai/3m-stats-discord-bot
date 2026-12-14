# 3M STATS - team standings card (approved sample style, real data)
from pathlib import Path
from PIL import Image, ImageDraw
import os
import mvp_card as mc

GOLD, GOLD_DIM = mc.GOLD, mc.GOLD_DIM
RED = mc.RED
WHITE, GREY = mc.WHITE, mc.GREY
DARK = (12, 12, 16)


def make_teamstats_card(base, out_path, rows, label='CUMULATIVE WAR STATS'):
    """rows: [{name, wars, attacks, stars, threes, destruction}] best-first."""
    base = Path(base)
    W = 1280
    H = 300 + 68 * max(len(rows), 1) + 40
    img = Image.new('RGB', (W, H), DARK)
    d = ImageDraw.Draw(img)
    try:
        bg = Image.open(base / 'art' / 'dragon.png').convert('RGBA').resize((760, 958))
        a = bg.getchannel('A').point(lambda v: int(v * 0.14))
        bg.putalpha(a)
        img.paste(bg, (700, 10), bg)
    except Exception:
        pass
    d = ImageDraw.Draw(img)
    F = lambda sz, b=True: mc._font(base, sz, bold=b)

    def center(x, text, font, fill, y):
        d.text((x - d.textlength(text, font=font) / 2, y), text, font=font, fill=fill)

    d.rectangle([0, 0, W, 6], fill=GOLD)
    d.rectangle([0, H - 6, W, H], fill=GOLD)
    try:
        logo = mc._load_logo(base)
        logo = logo.convert('RGB').resize((84, 100))
        img.paste(logo, (40, 28))
    except Exception:
        pass
    center(W // 2 + 30, '3M E-SPORTS', F(56), GOLD, 30)
    center(W // 2 + 30, 'TEAM STANDINGS', F(34), WHITE, 100)
    center(W // 2 + 30, label, F(20, False), GREY, 146)
    d.line([40, 190, W - 40, 190], fill=GOLD_DIM, width=2)

    hy = 206
    for name, x0, x1 in [('RANK', 60, 110), ('PLAYER', 150, 430), ('WARS', 470, 560), ('3*', 590, 680),
                         ('AVG *', 710, 800), ('HIT %', 830, 990), ('DEST %', 1030, 1160)]:
        center((x0 + x1) // 2, name.replace('*', '★'), F(22), GOLD, hy)
    d.line([40, hy + 34, W - 40, hy + 34], fill=(60, 60, 70), width=1)

    medals = [(255, 215, 80), (200, 205, 215), (205, 127, 60)]
    ry = 252
    rh = 68
    for i, p in enumerate(rows):
        if i % 2 == 0:
            d.rectangle([40, ry - 10, W - 40, ry + rh - 16], fill=(20, 20, 26))
        rc = medals[i] if i < 3 else GREY
        if i < 3:
            d.ellipse([64, ry + 2, 104, ry + 42], outline=rc, width=3)
        center(84, str(i + 1), F(26), rc, ry + 8)
        d.text((150, ry + 6), mc._disp(p['name'])[:20], font=F(26), fill=WHITE if i < 3 else (210, 210, 215))
        atts = max(p['attacks'], 1)
        hit = p['threes'] / atts * 100
        avg = p['stars'] / atts
        dest = p['destruction'] / atts
        center(515, str(p['wars']), F(24), WHITE, ry + 8)
        center(635, str(p['threes']), F(24), GOLD if i < 3 else WHITE, ry + 8)
        center(755, f'{avg:.2f}', F(24), WHITE, ry + 8)
        bw = 95
        d.rounded_rectangle([838, ry + 12, 838 + bw, ry + 32], radius=8, fill=(52, 52, 62))
        d.rounded_rectangle([838, ry + 12, 838 + int(bw * min(hit, 100) / 100), ry + 32], radius=8,
                            fill=GOLD if i < 3 else RED)
        d.text((942, ry + 8), f'{hit:.0f}%', font=F(22), fill=WHITE)
        center(1095, f'{dest:.1f}', F(24), WHITE, ry + 8)
        ry += rh

    d.line([40, H - 56, W - 40, H - 56], fill=GOLD_DIM, width=2)
    center(W // 2, '3M STATS BOT  -  AUTO-UPDATED AFTER EVERY WAR', F(20, False), GREY, H - 46)
    img.save(out_path, format='PNG')
    return out_path
