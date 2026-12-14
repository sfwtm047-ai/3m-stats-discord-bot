# 3M STATS - match-result card renderer (1280x720), real-data version of the approved concept.
from pathlib import Path
from PIL import Image, ImageDraw
import mvp_card as mc

GOLD, GOLD_DIM, RED, RED_DARK = mc.GOLD, mc.GOLD_DIM, mc.RED, mc.RED_DARK
BG, PANEL, WHITE, GREY = mc.BG, mc.PANEL, mc.WHITE, mc.GREY
W, H = 1280, 720


def _center(d, cx, y, text, font, fill):
    tw = d.textlength(text, font=font)
    d.text((cx - tw / 2, y), text, font=font, fill=fill)


def make_match_card(base, out_path, *, our_name='3M E-SPORTS', opp_name, our_stars, opp_stars,
                    our_dest, opp_dest, event_line='', performers=None, opp_logo=None,
                    our_logo=None):
    """performers: list of {tag, name, stars, dest} sorted best-first; first with mvp=True gets the tag."""
    base = Path(base)
    performers = performers or []
    img = mc._themed_backdrop(base, W, H)
    d = ImageDraw.Draw(img, 'RGBA')

    f_head = mc._font(base, 46); f_sub = mc._font(base, 20, bold=False)
    f_score = mc._font(base, 100); f_lbl = mc._font(base, 22)
    f_team = mc._font(base, 28); f_state = mc._font(base, 24)
    f_perf = mc._font(base, 22); f_small = mc._font(base, 18, bold=False)

    mc._chevrons(d, 380, 52, GOLD, n=3)
    d.text((1236, 52), '<<<', font=mc._font(base, 22), fill=GOLD)
    _center(d, W // 2, 42, 'MATCH RESULT', f_head, WHITE)
    if event_line:
        _center(d, W // 2, 100, event_line, f_sub, GREY)
    d.line([(W // 2 - 220, 132), (W // 2 + 220, 132)], fill=GOLD_DIM, width=2)

    our_win = (our_stars, our_dest) > (opp_stars, opp_dest)
    draw = (our_stars == opp_stars and our_dest == opp_dest)

    def team_panel(x, y, w, h, name, won, logo_img):
        if draw:
            state, sc, tint, edge = 'DRAW', GREY, (120, 120, 130, 30), GOLD_DIM
        elif won:
            state, sc, tint, edge = 'VICTORY', GOLD, (212, 160, 23, 26), GOLD
        else:
            state, sc, tint, edge = 'DEFEAT', RED, (192, 57, 43, 18), RED_DARK
        d.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=PANEL + (232,), outline=edge, width=3)
        d.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=tint)
        cx, cy, r = x + w // 2, y + 74, 46
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=BG + (255,), outline=edge, width=3)
        if logo_img is not None:
            lg = logo_img.copy(); lg.thumbnail((r * 2 - 14, r * 2 - 14), Image.LANCZOS)
            img.paste(lg, (cx - lg.width // 2, cy - lg.height // 2), lg)
        else:
            mono = ''.join(w[0] for w in name.split()[:2]).upper()[:3]
            _center(d, cx, cy - 22, mono, mc._font(base, 34), GREY)
        _center(d, cx, y + 130, mc._disp(name).upper()[:22], f_team, WHITE if won else GREY)
        pw = d.textlength(state, font=f_state) + 36
        px, py = cx - pw / 2, y + h - 42
        d.rounded_rectangle([px, py, px + pw, py + 32], radius=16,
                            fill=(sc[0], sc[1], sc[2], 42), outline=sc, width=2)
        _center(d, cx, py + 3, state, f_state, sc)

    PY, PH = 156, 216
    team_panel(64, PY, 320, PH, opp_name, not our_win and not draw, opp_logo)
    team_panel(W - 384, PY, 320, PH, our_name, our_win and not draw, our_logo if our_logo is not None else mc._load_logo(base))

    d.rounded_rectangle([436, 148, 844, 388], radius=16, fill=(13, 10, 9, 150))
    _center(d, W // 2, PY + 0, f'{opp_stars}  -  {our_stars}', f_score, GOLD)
    _center(d, W // 2, PY + 124, 'STARS', f_lbl, GREY)
    _center(d, W // 2, PY + 160, f'{opp_dest:.1f}%  -  {our_dest:.1f}%', mc._font(base, 30), WHITE)
    _center(d, W // 2, PY + 198, 'DESTRUCTION', f_small, GREY)
    for sx in (W // 2 - 190, W // 2 + 166):
        d.polygon([(sx, PY + 60), (sx + 14, PY + 48), (sx + 28, PY + 60), (sx + 14, PY + 72)], fill=GOLD_DIM)

    ty = 424
    if performers:
        _center(d, W // 2, ty - 34, 'TOP PERFORMERS', f_lbl, GOLD)
        d.line([(W // 2 - 160, ty - 8), (W // 2 + 160, ty - 8)], fill=GOLD_DIM, width=2)
        perfs = performers[:3]
        cw, ch, gap = 300, 190, 40
        total = cw * len(perfs) + gap * (len(perfs) - 1)
        x0 = (W - total) // 2
        for i, p in enumerate(perfs):
            x = x0 + i * (cw + gap)
            mvp = i == 0
            edge = GOLD if mvp else GOLD_DIM
            d.rounded_rectangle([x, ty, x + cw, ty + ch], radius=12, fill=PANEL + (235,),
                                outline=edge, width=3 if mvp else 2)
            mc._paste_photo(img, base, p.get('tag', ''), x + 12, ty + 30, 108, ch - 42)
            tx = x + 132
            d.text((tx, ty + 42), mc._disp(p['name'])[:14], font=f_perf, fill=WHITE)
            d.text((tx, ty + 80), f"{p['stars']} STARS", font=mc._font(base, 26), fill=GOLD)
            d.text((tx, ty + 118), f"{p['dest']:.0f}% DEST", font=f_small, fill=GREY)
            if mvp:
                d.rounded_rectangle([x + 12, ty + 8, x + 84, ty + 32], radius=10, fill=GOLD + (255,))
                d.text((x + 26, ty + 9), 'MVP', font=mc._font(base, 18), fill=BG)
    else:
        _center(d, W // 2, ty + 40, 'NO MEMBER ATTACK DATA FOR THIS WAR', f_lbl, GREY)
        _center(d, W // 2, ty + 80, 'FULL CARDS START WITH THE NEXT TRACKED WAR', f_small, GREY)

    d.line([(60, H - 56), (W - 60, H - 56)], fill=GOLD_DIM, width=2)
    _center(d, W // 2, H - 50, '3M E-SPORTS  -  ONE TEAM. ONE VISION.', f_small, GREY)

    img.convert('RGB').save(out_path, format='PNG')
    return out_path


async def fetch_opponent_badge(side):
    """Fetch the official API badge off the event loop; failure keeps the safe fallback."""
    import asyncio
    import io
    import urllib.request
    from urllib.parse import urlparse
    url=(side.get('badgeUrls') or {}).get('medium')
    if not url or urlparse(url).scheme != 'https' or urlparse(url).hostname != 'api-assets.clashofclans.com':
        return None
    def load():
        with urllib.request.urlopen(url,timeout=8) as response:
            payload=response.read(2_000_001)
        if len(payload)>2_000_000:
            return None
        with Image.open(io.BytesIO(payload)) as image:
            return image.convert('RGBA')
    try:
        return await asyncio.to_thread(load)
    except Exception:
        return None
