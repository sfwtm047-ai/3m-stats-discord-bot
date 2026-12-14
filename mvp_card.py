# MVP war card generator - fixed 3M template (black/red/gold, dragon branding)
# with a per-player photo slot. Layout follows the user's reference card:
# centered framed portrait, war result panel left, performance panel right.
# English text only on the image (no Arabic shaping libs on the host).

import logging
from io import BytesIO

log = logging.getLogger('3m.playerstats.card')

GOLD = (212, 160, 23)
GOLD_DIM = (140, 105, 25)
RED = (192, 57, 43)
RED_DARK = (110, 25, 20)
BG = (13, 10, 9)
PANEL = (26, 20, 17)
WHITE = (245, 242, 238)
GREY = (175, 165, 158)

FONT_BOLD = 'DejaVuSans-Bold.ttf'
FONT_REG = 'DejaVuSans.ttf'


def _disp(name):
    """Full player name made renderable: NFKC folds fullwidth/compatibility chars
    (e.g. fullwidth letters -> ASCII) that the card fonts cannot draw.
    Trademark sign is protected so names like EG.GHOST(TM) keep the symbol."""
    import unicodedata
    s = str(name).replace('\u2122', '\x00').replace('\u329a', '\x01')
    s = unicodedata.normalize('NFKC', s)
    return s.replace('\x00', '\u2122').replace('\x01', '\u329a').strip()

def _font(base, size, bold=True):
    from PIL import ImageFont
    name = FONT_BOLD if bold else FONT_REG
    display = '3MDisplay-Bold.ttf' if bold else '3MDisplay-Regular.ttf'
    for cand in (base / display, base / name, base / 'LiberationSans-Bold.ttf' if bold else base / 'LiberationSans-Regular.ttf'):
        try:
            return ImageFont.truetype(str(cand), size)
        except (OSError, ValueError):
            continue
    return ImageFont.load_default()


def _load_logo(base):
    from PIL import Image
    for name in ('logo.png', 'logo.jpg', '6-image-3dceb62b.jpg'):
        p = base / name
        if p.exists():
            try:
                return Image.open(p).convert('RGBA')
            except Exception:
                continue
    return None


def _load_photo(base, tag):
    from PIL import Image
    safe = tag.lstrip('#').upper()
    img_dir = base / 'mvp_images'
    if img_dir.is_dir():
        # Prefer transparent-PNG cutouts; fall back to existing .jpg photos.
        def _rank(p):
            ext = p.suffix.lower()
            return (0 if ext == '.png' else 1 if ext in ('.jpg', '.jpeg') else 2, p.name)
        for cand in sorted(img_dir.glob(safe + '.*'), key=_rank):
            try:
                return Image.open(cand).convert('RGBA')
            except Exception:
                continue
    return None


def _paste_photo(img, base, tag, px, py, pw, ph):
    """Paste a player photo into the (pw, ph) slot at (px, py).
    Transparent cutouts (alpha present) are trimmed, fit inside the slot and
    bottom-aligned so the card backdrop shows through cleanly; opaque photos
    keep the classic center-crop fill. Returns True when a photo was pasted."""
    from PIL import Image
    photo = _load_photo(base, tag)
    if photo is None:
        return False
    if photo.getchannel('A').getextrema()[0] < 250:
        bbox = photo.getbbox()
        if bbox:
            photo = photo.crop(bbox)
        photo.thumbnail((pw, ph), Image.LANCZOS)
        ox = px + (pw - photo.width) // 2
        oy = py + (ph - photo.height)
        img.paste(photo, (ox, oy), photo)
    else:
        tr = pw / ph
        w0, h0 = photo.size
        r0 = w0 / h0
        if r0 > tr:
            nw = int(h0 * tr); photo = photo.crop(((w0 - nw) // 2, 0, (w0 + nw) // 2, h0))
        else:
            nh = int(w0 / tr); photo = photo.crop((0, 0, w0, nh))
        photo = photo.resize((pw, ph))
        img.paste(photo, (px, py))
    return True


def _edge_fade(im, fade=26):
    """Add an alpha channel that fades to transparent at the edges."""
    from PIL import Image
    im = im.convert('RGBA')
    w, h = im.size
    mask = Image.new('L', (w, h), 0)
    from PIL import ImageDraw as ID
    md = ID.Draw(mask)
    md.rectangle([fade, fade, w - fade, h - fade], fill=255)
    mask = mask.filter(__import__('PIL.ImageFilter', fromlist=['GaussianBlur']).GaussianBlur(fade / 2))
    im.putalpha(mask)
    return im


def _chevrons(d, x, y, color, n=3, s=14, gap=12):
    for i in range(n):
        x0 = x + i * (s + gap)
        d.polygon([(x0, y), (x0 + s, y), (x0 + s + 10, y + 10), (x0 + s, y + 20), (x0, y + 20), (x0 + 10, y + 10)], fill=color)


def _themed_backdrop(base, W, H):
    """Shared 3M backdrop: official banner dragon art, glows, embers, big emblem, gold frame. Returns RGB image."""
    from PIL import Image, ImageDraw, ImageEnhance
    import random
    img = Image.new('RGBA', (W, H), BG + (255,))
    art = _load_art(base)
    if 'banner' in art:
        bgim = art['banner']
        scale = max(W / bgim.width, H / bgim.height)
        bgim = bgim.resize((int(bgim.width * scale) + 1, int(bgim.height * scale) + 1), Image.LANCZOS)
        dragon_cx = int(bgim.width * 0.38)
        x0 = max(0, min(bgim.width - W, dragon_cx - W // 2))
        y0 = (bgim.height - H) // 2
        bgim = bgim.crop((x0, y0, x0 + W, y0 + H)).convert('RGB')
        bgim = ImageEnhance.Brightness(bgim).enhance(1.1)
        bgim = ImageEnhance.Contrast(bgim).enhance(1.2)
        img.alpha_composite(bgim.convert('RGBA'))
    d = ImageDraw.Draw(img, 'RGBA')
    for x in range(-200, W + 400, 240):
        d.polygon([(x, H), (x + 130, 0), (x + 152, 0), (x + 22, H)], fill=(60, 15, 12, 60))
    _radial_glow(img, W // 2, 40, 520, (150, 35, 20), 110)
    _radial_glow(img, 60, H + 60, 420, (170, 60, 15), 90)
    _radial_glow(img, W - 60, H + 60, 420, (170, 60, 15), 90)
    wm_src = art.get('emblem') or _load_logo(base)
    if wm_src is not None:
        wm = wm_src.copy()
        target = 860
        wm = wm.resize((target, int(target * wm.height / wm.width)), Image.LANCZOS)
        wm = _edge_fade(wm, min(150, wm.width // 4, wm.height // 4))
        alpha = wm.split()[3].point(lambda a: int(a * 0.30))
        wm.putalpha(alpha)
        img.alpha_composite(wm, ((W - wm.width) // 2, (H - wm.height) // 2 + 40))
    d = ImageDraw.Draw(img, 'RGBA')
    rnd = random.Random(42)
    for _ in range(70):
        ex = rnd.randint(10, W - 10)
        ey = rnd.randint(80, H - 10)
        r = rnd.choice((1, 1, 2, 2, 3))
        col = rnd.choice([(255, 190, 70), (255, 130, 35), (255, 225, 140)])
        d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=col + (rnd.randint(60, 170),))
    d.rectangle([6, 6, W - 7, H - 7], outline=GOLD, width=3)
    d.rectangle([14, 14, W - 15, H - 15], outline=GOLD_DIM, width=1)
    return img.convert('RGB')


def make_mvp_card(base, mvp, enemy_name, result, clan=None, enemy=None, streak=0, alltime=None, meta=None):
    """Fixed 3M MVP card. Returns PNG BytesIO or None on failure."""
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        log.warning('Pillow not installed; MVP card skipped')
        return None
    try:
        W, H = 1280, 720
        img = _themed_backdrop(base, W, H)
        d = ImageDraw.Draw(img, 'RGBA')
        logo = _load_logo(base)

        f_title = _font(base, 88)
        f_head = _font(base, 34)
        f_big = _font(base, 58)
        f_mid = _font(base, 32, bold=False)
        f_small = _font(base, 24, bold=False)
        f_name = _font(base, 44)

        # header: crest left, title center, chevrons
        if logo:
            lg = logo.copy()
            lg.thumbnail((130, 110))
            lg = _edge_fade(lg, 30)
            img.paste(lg, (30, 10), lg)
            d = ImageDraw.Draw(img, 'RGBA')
        title = 'WAR MVP'
        tw = d.textlength(title, font=f_title)
        d.text(((W - tw) / 2 + 4, 26 + 4), title, font=f_title, fill=RED_DARK)
        d.text(((W - tw) / 2, 26), title, font=f_title, fill=GOLD)
        _chevrons(d, int((W - tw) / 2 - 150), 60, GOLD)
        _chevrons(d, int((W + tw) / 2 + 70), 60, GOLD)
        d.text((W - 250, 24), '3M E-SPORTS', font=_font(base, 28), fill=GOLD)
        d.text((W - 250, 58), 'CLASH OF CLANS', font=_font(base, 18, bold=False), fill=GREY)

        # center portrait
        pw, ph = 330, 400
        px, py = (W - pw) // 2, 140
        d.rounded_rectangle([px - 16, py - 16, px + pw + 16, py + ph + 16], radius=6,
                            fill=(80, 18, 14, 160))
        if _paste_photo(img, base, mvp['tag'], px, py, pw, ph):
            d = ImageDraw.Draw(img, 'RGBA')
        else:
            f3m = _font(base, 150)
            tw3 = d.textlength('3M', font=f3m)
            d.text((px + (pw - tw3) / 2, py + ph / 2 - 90), '3M', font=f3m, fill=GOLD_DIM)
        d.rectangle([px - 2, py - 2, px + pw + 1, py + ph + 1], outline=GOLD, width=4)

        # name ribbon
        meta = meta or {}
        name = _disp(meta.get('display_name') or mvp['name'])
        nw = d.textlength(name, font=f_name)
        rb_w = max(int(nw) + 60, pw + 30)
        rb_x = (W - rb_w) // 2
        rb_y = py + ph + 12
        d.rectangle([rb_x, rb_y, rb_x + rb_w, rb_y + 64], fill=RED_DARK)
        d.rectangle([rb_x, rb_y, rb_x + rb_w, rb_y + 64], outline=GOLD, width=2)
        d.polygon([(rb_x - 26, rb_y + 32), (rb_x, rb_y), (rb_x, rb_y + 64)], fill=RED_DARK)
        d.polygon([(rb_x + rb_w + 26, rb_y + 32), (rb_x + rb_w, rb_y), (rb_x + rb_w, rb_y + 64)], fill=RED_DARK)
        d.text(((W - nw) / 2, rb_y + 8), name, font=f_name, fill=WHITE)
        tag_w = d.textlength(mvp['tag'], font=f_small)
        d.text(((W - tag_w) / 2, rb_y + 70), mvp['tag'], font=f_small, fill=GOLD)
        title_txt = (meta.get('card_title') or '').strip()[:24]
        if title_txt:
            f_title2 = _font(base, 22)
            ttw = d.textlength(title_txt, font=f_title2)
            d.text(((W - ttw) / 2, rb_y + 98), title_txt, font=f_title2, fill=WHITE)

        # 3-star streak badge, right of the ribbon
        if streak >= 2:
            bx = rb_x + rb_w + 40
            by = rb_y - 4
            bw, bh = 132, 72
            d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=10, fill=RED_DARK, outline=GOLD, width=3)
            f_streak = _font(base, 36)
            st = f'x{streak}'
            sw = d.textlength(st, font=f_streak)
            d.text((bx + (bw - sw) / 2, by + 4), st, font=f_streak, fill=GOLD)
            lbl = 'STREAK'
            lw3 = d.textlength(lbl, font=_font(base, 16, bold=False))
            d.text((bx + (bw - lw3) / 2, by + 46), lbl, font=_font(base, 16, bold=False), fill=GREY)

        # left panel: war result
        lx, ly, lw2, lh2 = 40, 170, 330, 380
        d.rounded_rectangle([lx, ly, lx + lw2, ly + lh2], radius=10, fill=(26, 20, 17, 220), outline=GOLD, width=3)
        hw = d.textlength('WAR RESULT', font=f_head)
        d.text((lx + (lw2 - hw) / 2, ly + 16), 'WAR RESULT', font=f_head, fill=GOLD)
        d.line([lx + 20, ly + 62, lx + lw2 - 20, ly + 62], fill=GOLD_DIM, width=2)
        outcome = {'win': 'VICTORY', 'lose': 'DEFEAT', 'tie': 'DRAW'}.get(result, 'WAR')
        ow = d.textlength(outcome, font=f_big)
        d.text((lx + (lw2 - ow) / 2, ly + 84), outcome, font=f_big,
               fill=GOLD if result == 'win' else (RED if result == 'lose' else GREY))
        vs = f'vs {enemy_name[:16]}'
        vw = d.textlength(vs, font=f_mid)
        d.text((lx + (lw2 - vw) / 2, ly + 160), vs, font=f_mid, fill=WHITE)
        if clan and enemy:
            rows = [
                (clan.get('name', '3M')[:14], f"{clan.get('stars', 0)} stars  {clan.get('destructionPercentage', 0):.1f}%"),
                (enemy.get('name', '?')[:14], f"{enemy.get('stars', 0)} stars  {enemy.get('destructionPercentage', 0):.1f}%"),
            ]
            yy = ly + 220
            for nm, val in rows:
                d.text((lx + 24, yy), nm, font=f_small, fill=GREY)
                d.text((lx + 24, yy + 32), val, font=_font(base, 30), fill=WHITE)
                yy += 82

        # right panel: performance
        rx, ry, rw2, rh2 = W - 370, 170, 330, 380
        d.rounded_rectangle([rx, ry, rx + rw2, ry + rh2], radius=10, fill=(26, 20, 17, 220), outline=GOLD, width=3)
        hw = d.textlength('PERFORMANCE', font=f_head)
        d.text((rx + (rw2 - hw) / 2, ry + 16), 'PERFORMANCE', font=f_head, fill=GOLD)
        d.line([rx + 20, ry + 62, rx + rw2 - 20, ry + 62], fill=GOLD_DIM, width=2)
        attacks = max(mvp['attacks'], 1)
        stats = [
            ('STARS', str(mvp['stars'])),
            ('3-STAR HITS', str(mvp['three_stars'])),
            ('AVG DESTRUCTION', f"{mvp['destruction'] / attacks:.0f}%"),
            ('HIT RATE', f"{mvp['three_stars'] / attacks * 100:.0f}%"),
        ]
        yy = ry + 76
        for label, value in stats:
            label_font = _font(base, 28, bold=False)
            value_font = _font(base, 44)
            vw = d.textlength(value, font=value_font)
            lw_ = d.textlength(label, font=label_font)
            d.text((rx + (rw2 - lw_) / 2, yy), label, font=label_font, fill=WHITE)
            d.text((rx + (rw2 - vw) / 2, yy + 27), value, font=value_font, fill=GOLD)
            yy += 73

        # all-time MVP box (bottom-left)
        if alltime:
            ax, ay, aw, ah = 40, 572, 330, 100
            d.rounded_rectangle([ax, ay, ax + aw, ay + ah], radius=10, fill=(26, 20, 17, 220), outline=GOLD, width=3)
            hdr = 'ALL-TIME MVP'
            hw2 = d.textlength(hdr, font=_font(base, 24))
            d.text((ax + (aw - hw2) / 2, ay + 8), hdr, font=_font(base, 24), fill=GOLD)
            an = _disp(alltime['name'])[:22]
            anw = d.textlength(an, font=_font(base, 28))
            d.text((ax + (aw - anw) / 2, ay + 38), an, font=_font(base, 28), fill=WHITE)
            det = f"{alltime['rate']:.0f}% 3-star rate  ({alltime['threes']}/{alltime['attacks']})"
            dw = d.textlength(det, font=_font(base, 18, bold=False))
            d.text((ax + (aw - dw) / 2, ay + 72), det, font=_font(base, 18, bold=False), fill=GOLD)

        # footer
        d.line([40, H - 56, W - 40, H - 56], fill=GOLD_DIM, width=1)
        foot = '3M E-SPORTS  •  WAR MVP'
        fw = d.textlength(foot, font=f_small)
        d.text(((W - fw) / 2, H - 50), foot, font=f_small, fill=GOLD)

        buf = BytesIO()
        img.save(buf, 'PNG')
        buf.seek(0)
        return buf
    except Exception:
        log.exception('MVP card render failed')
        return None


def make_profile_card(base, p, streak=0, meta=None):
    """Full player profile card (career totals across tracked wars). PNG BytesIO or None."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        log.warning('Pillow not installed; profile card skipped')
        return None
    try:
        meta = meta or {}
        W, H = 1280, 720
        img = _themed_backdrop(base, W, H)
        d = ImageDraw.Draw(img, 'RGBA')
        logo = _load_logo(base)

        f_title = _font(base, 60)
        f_head = _font(base, 34)
        f_small = _font(base, 24, bold=False)
        f_name = _font(base, 44)

        if logo:
            lg = logo.copy()
            lg.thumbnail((130, 110))
            lg = _edge_fade(lg, 30)
            img.paste(lg, (30, 10), lg)
            d = ImageDraw.Draw(img, 'RGBA')
        title = 'PLAYER CARD'
        tw = d.textlength(title, font=f_title)
        d.text(((W - tw) / 2 + 4, 38), title, font=f_title, fill=RED_DARK)
        d.text(((W - tw) / 2, 34), title, font=f_title, fill=GOLD)
        _chevrons(d, int((W - tw) / 2 - 150), 60, GOLD)
        _chevrons(d, int((W + tw) / 2 + 70), 60, GOLD)
        d.text((W - 250, 24), '3M E-SPORTS', font=_font(base, 28), fill=GOLD)
        d.text((W - 250, 58), 'CLASH OF CLANS', font=_font(base, 18, bold=False), fill=GREY)

        # center portrait
        pw, ph = 330, 400
        px, py = (W - pw) // 2, 140
        d.rounded_rectangle([px - 16, py - 16, px + pw + 16, py + ph + 16], radius=6,
                            fill=(80, 18, 14, 160))
        if _paste_photo(img, base, p['tag'], px, py, pw, ph):
            d = ImageDraw.Draw(img, 'RGBA')
        else:
            f3m = _font(base, 150)
            tw3 = d.textlength('3M', font=f3m)
            d.text((px + (pw - tw3) / 2, py + ph / 2 - 90), '3M', font=f3m, fill=GOLD_DIM)
        d.rectangle([px - 2, py - 2, px + pw + 1, py + ph + 1], outline=GOLD, width=4)

        # name ribbon
        name = _disp(meta.get('display_name') or p['name'])
        nw = d.textlength(name, font=f_name)
        rb_w = max(int(nw) + 60, pw + 30)
        rb_x = (W - rb_w) // 2
        rb_y = py + ph + 12
        d.rectangle([rb_x, rb_y, rb_x + rb_w, rb_y + 64], fill=RED_DARK)
        d.rectangle([rb_x, rb_y, rb_x + rb_w, rb_y + 64], outline=GOLD, width=2)
        d.polygon([(rb_x - 26, rb_y + 32), (rb_x, rb_y), (rb_x, rb_y + 64)], fill=RED_DARK)
        d.polygon([(rb_x + rb_w + 26, rb_y + 32), (rb_x + rb_w, rb_y), (rb_x + rb_w, rb_y + 64)], fill=RED_DARK)
        d.text(((W - nw) / 2, rb_y + 8), name, font=f_name, fill=WHITE)
        tag_w = d.textlength(p['tag'], font=f_small)
        d.text(((W - tag_w) / 2, rb_y + 70), p['tag'], font=f_small, fill=GOLD)
        title_txt = (meta.get('card_title') or '').strip()[:24]
        if title_txt:
            f_title2 = _font(base, 22)
            ttw = d.textlength(title_txt, font=f_title2)
            d.text(((W - ttw) / 2, rb_y + 98), title_txt, font=f_title2, fill=WHITE)

        attacks = max(p['attacks'], 1)
        career = [
            ('TOTAL STARS', str(p['stars'])),
            ('3-STAR HITS', str(p['three_stars'])),
            ('AVG DESTRUCTION', f"{p['destruction'] / attacks:.0f}%"),
            ('HIT RATE', f"{p['three_stars'] / attacks * 100:.0f}%"),
        ]
        record = [
            ('WARS PLAYED', str(p['wars'])),
            ('MVP AWARDS', str(p.get('mvps', 0))),
            ('3-STAR STREAK', f"x{streak}" if streak else 'x0'),
        ]

        def stat_panel(x, y, w2, h2, head, rows):
            d.rounded_rectangle([x, y, x + w2, y + h2], radius=10, fill=(26, 20, 17, 220), outline=GOLD, width=3)
            hw = d.textlength(head, font=f_head)
            d.text((x + (w2 - hw) / 2, y + 16), head, font=f_head, fill=GOLD)
            d.line([x + 20, y + 62, x + w2 - 20, y + 62], fill=GOLD_DIM, width=2)
            yy = y + 78
            step = (h2 - 88) // len(rows)
            for label, value in rows:
                lw_ = d.textlength(label, font=_font(base, 20, bold=False))
                vw = d.textlength(value, font=_font(base, 42))
                d.text((x + (w2 - lw_) / 2, yy), label, font=_font(base, 20, bold=False), fill=GREY)
                d.text((x + (w2 - vw) / 2, yy + 26), value, font=_font(base, 42), fill=GOLD)
                yy += step

        stat_panel(40, 170, 330, 380, 'CAREER', career)
        stat_panel(W - 370, 170, 330, 380, 'RECORD', record)

        d.line([40, H - 56, W - 40, H - 56], fill=GOLD_DIM, width=1)
        foot = '3M E-SPORTS  \u2022  PLAYER CARD'
        fw = d.textlength(foot, font=f_small)
        d.text(((W - fw) / 2, H - 50), foot, font=f_small, fill=GOLD)

        buf = BytesIO()
        img.save(buf, 'PNG')
        buf.seek(0)
        return buf
    except Exception:
        log.exception('profile card render failed')
        return None


def _load_art(base):
    """Load optional character art from <base>/art/. Returns dict name->PIL image or {}."""
    art = {}
    try:
        from PIL import Image
        import pathlib
        adir = pathlib.Path(base) / 'art'
        for name in ('bk', 'rc', 'dragon', 'pekka', 'emblem', 'banner'):
            for ext in ('png', 'jpg'):
                p = adir / f'{name}.{ext}'
                if p.exists():
                    art[name] = Image.open(p).convert('RGBA')
                    break
    except Exception:
        pass
    return art


def _bottom_fade(img_rgba, fade_h):
    """Fade the bottom fade_h pixels of an RGBA image to transparent."""
    from PIL import Image
    w, h = img_rgba.size
    grad = Image.new('L', (1, h), 0)
    for y in range(h):
        if y < h - fade_h:
            grad.putpixel((0, y), 255)
        else:
            grad.putpixel((0, y), int(255 * (h - y) / fade_h))
    alpha = img_rgba.split()[3]
    from PIL import ImageChops
    img_rgba.putalpha(ImageChops.multiply(alpha, grad.resize((w, h))))
    return img_rgba


def _radial_glow(img, cx, cy, radius, color, max_alpha):
    """Soft radial glow composited onto img."""
    from PIL import Image, ImageDraw
    glow = Image.new('RGBA', img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    steps = 40
    for i in range(steps, 0, -1):
        r = radius * i / steps
        a = int(max_alpha * (1 - i / steps) ** 1.6)
        gd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color + (a,))
    img.alpha_composite(glow)


def _degrass(img_rgba):
    """Remove bright green grass pixels in the bottom 45% of a character render."""
    w, h = img_rgba.size
    px = img_rgba.load()
    y_start = int(h * 0.50)
    for y in range(y_start, h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a and g > r + 10 and g > b + 10 and g > 45:
                px[x, y] = (r, g, b, 0)
    return img_rgba


def make_top_card(base, rows):
    """TOP PLAYERS leaderboard card (3M identity). rows: [{'tag','name','threes','avg_dest','hit_rate'}] ranked. PNG BytesIO or None."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        log.warning('Pillow not installed; top card skipped')
        return None
    try:
        W, H = 1280, 720
        img = _themed_backdrop(base, W, H)
        d = ImageDraw.Draw(img, 'RGBA')
        art = _load_art(base)
        rows = (rows or [])[:5]
        if not rows:
            return None

        # title
        f_title = _font(base, 64)
        title = 'TOP PLAYERS'
        tw = d.textlength(title, font=f_title)
        d.text(((W - tw) / 2 + 4, 26), title, font=f_title, fill=RED_DARK)
        d.text(((W - tw) / 2, 22), title, font=f_title, fill=GOLD)
        f_sub = _font(base, 24)
        sub = '3M E-SPORTS  •  OFFENSE'
        sw = d.textlength(sub, font=f_sub)
        d.text(((W - sw) / 2, 96), sub, font=f_sub, fill=GOLD_DIM)

        # left panel: rank-1 photo
        lx, ly, lw, lh = 40, 140, 360, 470
        d.rounded_rectangle([lx, ly, lx + lw, ly + lh], radius=10, fill=(20, 14, 12, 220), outline=GOLD, width=3)
        top = rows[0]
        pw, ph = 300, 360
        px, py = lx + (lw - pw) // 2, ly + 20
        if _paste_photo(img, base, top['tag'], px, py, pw, ph):
            d.rectangle([px - 8, py - 8, px + pw + 8, py + ph + 8], outline=GOLD, width=3)
            d = ImageDraw.Draw(img, 'RGBA')
        else:
            d.rectangle([px - 8, py - 8, px + pw + 8, py + ph + 8], fill=(30, 22, 18, 255), outline=GOLD, width=3)
            em = art.get('emblem') or _load_logo(base)
            if em is not None:
                e2 = em.copy()
                e2.thumbnail((220, 220))
                img.paste(e2, (px + (pw - e2.width) // 2, py + (ph - e2.height) // 2), e2)
                d = ImageDraw.Draw(img, 'RGBA')
        # name plate
        npy = py + ph + 24
        d.rectangle([px - 8, npy, px + pw + 8, npy + 52], fill=RED_DARK, outline=GOLD, width=2)
        nm = _disp(top['name'])
        sz = 26
        f_np = _font(base, sz)
        nw = d.textlength(nm, font=f_np)
        while nw > pw - 20 and sz > 14:
            sz -= 2
            f_np = _font(base, sz)
            nw = d.textlength(nm, font=f_np)
        d.text((px + (pw - nw) / 2, npy + 12), nm, font=f_np, fill=WHITE)

        # rank rows
        rx, rw = 440, 800
        y = 140
        rh, gap = 92, 12
        f_name = _font(base, 30)
        f_rank = _font(base, 18, bold=False)
        f_val = _font(base, 34)
        f_lab = _font(base, 15, bold=False)
        for i, r in enumerate(rows):
            first = (i == 0)
            fill = (90, 20, 16, 235) if first else (20, 14, 12, 228)
            # name bar
            nb_w = 400
            d.rounded_rectangle([rx, y, rx + nb_w, y + rh], radius=8, fill=fill, outline=GOLD, width=3 if first else 2)
            em = art.get('emblem') or _load_logo(base)
            if em is not None:
                e2 = em.copy()
                e2.thumbnail((rh - 22, rh - 22))
                img.paste(e2, (rx + 12, y + 11), e2)
                d = ImageDraw.Draw(img, 'RGBA')
            nm = _disp(r['name'])
            f_name2 = f_name
            while d.textlength(nm, font=f_name2) > nb_w - rh - 24 and f_name2.size > 16:
                f_name2 = _font(base, f_name2.size - 2)
            d.text((rx + 12 + rh, y + 14), nm, font=f_name2, fill=WHITE)
            rk = f'>>>  RANK {i + 1}'
            d.text((rx + 12 + rh, y + 54), rk, font=f_rank, fill=GOLD)
            # stat boxes
            boxes = [('\u2605', str(r['threes'])), ('DEST', f"{r['avg_dest']:.0f}%"), ('HIT-RATE', f"{r['hit_rate']:.0f}%")]
            bx = rx + nb_w + 12
            bws = [110, 130, 146]
            for (lab, val), bw in zip(boxes, bws):
                d.rounded_rectangle([bx, y, bx + bw, y + rh], radius=8, fill=(20, 14, 12, 235), outline=GOLD, width=2)
                vw = d.textlength(val, font=f_val)
                lw2 = d.textlength(lab, font=f_lab)
                d.text((bx + (bw - vw) / 2, y + 10), val, font=f_val, fill=GOLD)
                d.text((bx + (bw - lw2) / 2, y + 62), lab, font=f_lab, fill=GREY)
                bx += bw + 12
            y += rh + gap

        # footer
        d.line([40, H - 56, W - 40, H - 56], fill=GOLD_DIM, width=1)
        foot = '3M E-SPORTS  \u2022  TOP PLAYERS'
        f_foot = _font(base, 24, bold=False)
        fw = d.textlength(foot, font=f_foot)
        d.text(((W - fw) / 2, H - 50), foot, font=f_foot, fill=GOLD)

        buf = BytesIO()
        img.convert('RGB').save(buf, 'PNG')
        buf.seek(0)
        return buf
    except Exception:
        log.exception('top card render failed')
        return None


def make_war_card(base, our_name, enemy_name, result, our_rows, enemy_rows, our_tot, en_tot,
                  our_badge=None, en_badge=None):
    """Flashy championship-style war results card.
    rows: {'name','stars_per_attack':[int],'dest':avg%}; tot: {'stars','avg_dest','avg_time' (str or None)}.
    badges: PIL images or None. PNG BytesIO or None."""
    try:
        from PIL import Image, ImageDraw
        import random
    except ImportError:
        log.warning('Pillow not installed; war card skipped')
        return None
    try:
        W, H = 1280, 720
        art = _load_art(base)
        img = Image.new('RGBA', (W, H), BG + (255,))
        if 'banner' in art:
            from PIL import ImageEnhance
            bgim = art['banner']
            scale = max(W / bgim.width, H / bgim.height)
            bgim = bgim.resize((int(bgim.width * scale) + 1, int(bgim.height * scale) + 1), Image.LANCZOS)
            # focus the crop on the banner's dragon artwork (left-center of the source art)
            dragon_cx = int(bgim.width * 0.38)
            x0 = max(0, min(bgim.width - W, dragon_cx - W // 2))
            y0 = (bgim.height - H) // 2
            bgim = bgim.crop((x0, y0, x0 + W, y0 + H))
            bgim = bgim.convert('RGB')
            bgim = ImageEnhance.Brightness(bgim).enhance(1.1)
            bgim = ImageEnhance.Contrast(bgim).enhance(1.2)
            bgim = bgim.convert('RGBA')
            img.alpha_composite(bgim)
        d = ImageDraw.Draw(img, 'RGBA')

        # diagonal dark red streaks
        for x in range(-200, W + 400, 240):
            d.polygon([(x, H), (x + 130, 0), (x + 152, 0), (x + 22, H)], fill=(60, 15, 12, 60))

        # red glow behind title
        _radial_glow(img, W // 2, 40, 520, (150, 35, 20), 110)
        # warm glow bottom corners
        _radial_glow(img, 60, H + 60, 420, (170, 60, 15), 90)
        _radial_glow(img, W - 60, H + 60, 420, (170, 60, 15), 90)

        # big 3M emblem watermark center (official art, fallback jersey crest)
        logo = _load_logo(base)
        wm_src = art.get('emblem') or logo
        if wm_src is not None:
            wm = wm_src.copy()
            target = 860
            wm = wm.resize((target, int(target * wm.height / wm.width)), Image.LANCZOS)
            wm = _edge_fade(wm, min(150, wm.width // 4, wm.height // 4))
            alpha = wm.split()[3].point(lambda a: int(a * 0.30))
            wm.putalpha(alpha)
            img.alpha_composite(wm, ((W - wm.width) // 2, (H - wm.height) // 2 + 40))

        # flame band at bottom
        flame = Image.new('RGBA', (W, 110), (0, 0, 0, 0))
        fd = ImageDraw.Draw(flame)
        rnd = random.Random(7)
        for x in range(0, W, 6):
            hgt = 26 + rnd.randint(0, 60)
            fd.polygon([(x, 110), (x + 7, 110), (x + 3, 110 - hgt)], fill=(190, 60, 12, 42))
        grad = Image.new('L', (1, 110), 0)
        for y in range(110):
            grad.putpixel((0, y), int(150 * (y / 110) ** 2))
        from PIL import ImageChops
        flame.putalpha(ImageChops.multiply(flame.split()[3], grad.resize((W, 110))))
        img.alpha_composite(flame, (0, H - 110))

        # embers
        ed = ImageDraw.Draw(img, 'RGBA')
        rnd2 = random.Random(42)
        for _ in range(70):
            ex = rnd2.randint(10, W - 10)
            ey = rnd2.randint(80, H - 10)
            r = rnd2.choice((1, 1, 2, 2, 3))
            col = rnd2.choice([(255, 190, 70), (255, 130, 35), (255, 225, 140)])
            ed.ellipse([ex - r, ey - r, ex + r, ey + r], fill=col + (rnd2.randint(60, 170),))

        d = ImageDraw.Draw(img, 'RGBA')
        d.rectangle([6, 6, W - 7, H - 7], outline=GOLD, width=3)
        d.rectangle([14, 14, W - 15, H - 15], outline=GOLD_DIM, width=1)

        # title
        f_title = _font(base, 62)
        title = 'WAR RESULTS'
        tw = d.textlength(title, font=f_title)
        d.text(((W - tw) / 2 + 4, 26), title, font=f_title, fill=RED_DARK)
        d.text(((W - tw) / 2, 22), title, font=f_title, fill=GOLD)

        # team badge circles top corners
        def badge_circle(badge, cx, cy, r, letter):
            dd = ImageDraw.Draw(img, 'RGBA')
            dd.ellipse([cx - r - 7, cy - r - 7, cx + r + 7, cy + r + 7], fill=(20, 14, 12, 255), outline=GOLD, width=6)
            if badge is not None:
                b = badge.convert('RGBA').resize((r * 2, r * 2))
                mask = Image.new('L', (r * 2, r * 2), 0)
                ImageDraw.Draw(mask).ellipse([0, 0, r * 2, r * 2], fill=255)
                img.paste(b, (cx - r, cy - r), mask)
            else:
                f_l = _font(base, 52)
                lw = dd.textlength(letter, font=f_l)
                dd.text((cx - lw / 2, cy - 34), letter, font=f_l, fill=GOLD_DIM)

        badge_circle(en_badge, 130, 76, 52, (enemy_name[:1] or '?').upper())
        badge_circle(our_badge or art.get('emblem') or logo, W - 130, 76, 52, '3')

        # VS medallion
        f_vs = _font(base, 46)
        vw = d.textlength('VS', font=f_vs)
        d.ellipse([W / 2 - vw / 2 - 22, 150 - 8, W / 2 + vw / 2 + 22, 150 + 62], fill=RED_DARK, outline=GOLD, width=4)
        d.text(((W - vw) / 2, 152), 'VS', font=f_vs, fill=GOLD)

        # clan panels
        def clan_panel(x, w2, clan_name, rows, tot, mirror):
            y = 216
            rows = rows[:14]
            n = max(len(rows), 1)
            rh = 32 if n <= 7 else min(28, (360 - 66) // n)
            h2 = 58 + n * rh + 10
            clan_panel.height = h2
            d2 = ImageDraw.Draw(img, 'RGBA')
            d2.rounded_rectangle([x, y, x + w2, y + h2], radius=10, fill=(20, 14, 12, 208), outline=GOLD, width=3)
            f_clan = _font(base, 28)
            cn = clan_name[:20]
            cw = d2.textlength(cn, font=f_clan)
            d2.text((x + (w2 - cw) / 2, y + 10), cn, font=f_clan, fill=GOLD)
            d2.line([x + 16, y + 50, x + w2 - 16, y + 50], fill=GOLD_DIM, width=2)
            f_row = _font(base, 20)
            yy = y + 58
            for r in rows:
                stars_str = ' '.join('\u2605' * s + '\u2606' * (3 - s) for s in r['stars_per_attack']) or '\u2014'
                nm = _disp(r['name'])[:20]
                pct = f"{r['dest']:.0f}%" if r.get('dest') is not None else '\u2014'
                pw_ = d2.textlength(pct, font=f_row)
                sw = d2.textlength(stars_str, font=f_row)
                nw_ = d2.textlength(nm, font=f_row)
                if mirror:
                    d2.text((x + w2 - 16 - nw_, yy + 2), nm, font=f_row, fill=WHITE)
                    d2.text((x + w2 - 24 - nw_ - sw, yy + 2), stars_str, font=f_row, fill=GOLD)
                    d2.text((x + 16, yy + 2), pct, font=f_row, fill=GOLD)
                else:
                    d2.text((x + 16, yy + 2), nm, font=f_row, fill=WHITE)
                    d2.text((x + 24 + nw_, yy + 2), stars_str, font=f_row, fill=GOLD)
                    d2.text((x + w2 - 16 - pw_, yy + 2), pct, font=f_row, fill=GOLD)
                yy += rh
            return d2

        clan_panel(40, 560, enemy_name, enemy_rows, en_tot, mirror=False)
        clan_panel(W - 600, 560, our_name, our_rows, our_tot, mirror=True)

        ph = getattr(clan_panel, 'height', 360)
        sy = 216 + ph + 14

        def stat_boxes(x, w2, tot):
            y = sy
            boxes = [('\u2605', str(tot['stars'])), ('AVG %', f"{tot['avg_dest']:.1f}")]
            if tot.get('avg_time'):
                boxes.append(('TIME', str(tot['avg_time'])))
            n = len(boxes)
            gap = 12
            bw = (w2 - gap * (n - 1)) // n
            d2 = ImageDraw.Draw(img, 'RGBA')
            for i, (lab, val) in enumerate(boxes):
                bx = x + i * (bw + gap)
                d2.rounded_rectangle([bx, y, bx + bw, y + 76], radius=8, fill=(20, 14, 12, 232), outline=GOLD, width=3)
                f_v = _font(base, 34)
                f_l2 = _font(base, 17, bold=False)
                vw2 = d2.textlength(val, font=f_v)
                lw2 = d2.textlength(lab, font=f_l2)
                d2.text((bx + (bw - vw2) / 2, y + 6), val, font=f_v, fill=GOLD)
                d2.text((bx + (bw - lw2) / 2, y + 48), lab, font=f_l2, fill=GREY)

        stat_boxes(40, 560, en_tot)
        stat_boxes(W - 600, 560, our_tot)

        buf = BytesIO()
        img.convert('RGB').save(buf, 'PNG')
        buf.seek(0)
        return buf
    except Exception:
        log.exception('war card render failed')
        return None
