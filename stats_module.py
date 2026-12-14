"""3M E-SPORTS - Clash of Clans player stats tracker.

Tracks tournament-clan players war over war via the official CoC API:
3-star attacks (مسح), wars played, 3-star rate, avg destruction, avg stars,
defensive record, war MVP announcements, weekly report, lineup helper and
prep-day reminders. Stats persist in playerstats.sqlite3 on the server disk.

Config (in order): env vars, then /setclan & /statschannel commands stored in
the DB. The CoC API key comes from env COC_API_KEY or the .coc-token file.
"""

import asyncio
import json
import logging
import os
import sqlite3
from pathlib import Path
from datetime import datetime, timezone, timedelta

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

log = logging.getLogger('3m.playerstats')

API = 'https://api.clashofclans.com/v1'
GOLD = 0xD4A017
RED = 0xC0392B
FOOTER = '3M E-SPORTS 🐉 • Player Stats • Clash of Clans'


def _parse_coc_time(value):
    # CoC timestamps look like 20261122T183000.000Z
    try:
        return datetime.strptime(value, '%Y%m%dT%H%M%S.000Z').replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _prep_reminder_due(start, now):
    return start is not None and timedelta(0) < start - now <= timedelta(hours=1)


def _norm_tag(tag):
    tag = (tag or '').strip().upper().replace('O', '0')
    if not tag.startswith('#'):
        tag = '#' + tag
    return tag


class StatsStore:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('''CREATE TABLE IF NOT EXISTS players (
            tag TEXT PRIMARY KEY, name TEXT NOT NULL,
            wars INTEGER NOT NULL DEFAULT 0,
            attacks INTEGER NOT NULL DEFAULT 0,
            three_stars INTEGER NOT NULL DEFAULT 0,
            stars INTEGER NOT NULL DEFAULT 0,
            destruction INTEGER NOT NULL DEFAULT 0,
            def_wars INTEGER NOT NULL DEFAULT 0,
            def_attacks INTEGER NOT NULL DEFAULT 0,
            def_threes INTEGER NOT NULL DEFAULT 0,
            last_seen TEXT)''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS wars (
            war_id TEXT PRIMARY KEY, opponent TEXT, end_time TEXT,
            announced INTEGER NOT NULL DEFAULT 0, data TEXT)''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS war_members (
            war_id TEXT NOT NULL, tag TEXT NOT NULL,
            three_stars INTEGER NOT NULL DEFAULT 0,
            stars INTEGER NOT NULL DEFAULT 0,
            destruction INTEGER NOT NULL DEFAULT 0,
            attacks INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (war_id, tag))''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS player_meta (
            tag TEXT PRIMARY KEY, display_name TEXT, card_title TEXT)''')
        try:
            self.db.execute('ALTER TABLE players ADD COLUMN mvps INTEGER NOT NULL DEFAULT 0')
        except sqlite3.OperationalError:
            pass
        self.db.execute('CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT)')
        self.db.commit()

    def config_get(self, key):
        row = self.db.execute('SELECT value FROM config WHERE key=?', (key,)).fetchone()
        return row[0] if row else None

    def config_set(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO config VALUES (?,?)', (key, str(value)))
        self.db.commit()

    def war_known(self, war_id):
        return self.db.execute('SELECT 1 FROM wars WHERE war_id=?', (war_id,)).fetchone() is not None

    def record_war(self, war_id, opponent, end_time):
        self.db.execute('INSERT OR IGNORE INTO wars (war_id, opponent, end_time) VALUES (?,?,?)',
                        (war_id, opponent, end_time))
        self.db.commit()

    def apply_war(self, members, war_id=None, commit=True):
        """members: list of dicts with aggregate deltas for one war."""
        now = datetime.now(timezone.utc).isoformat()
        for m in members:
            if war_id:
                self.db.execute('''INSERT OR IGNORE INTO war_members
                    (war_id, tag, three_stars, stars, destruction, attacks)
                    VALUES (?,?,?,?,?,?)''',
                    (war_id, m['tag'], m['three_stars'], m['stars'], m['destruction'], m['attacks']))
            self.db.execute('''INSERT INTO players
                (tag, name, wars, attacks, three_stars, stars, destruction,
                 def_wars, def_attacks, def_threes, last_seen)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(tag) DO UPDATE SET
                name=excluded.name,
                wars=wars+excluded.wars,
                attacks=attacks+excluded.attacks,
                three_stars=three_stars+excluded.three_stars,
                stars=stars+excluded.stars,
                destruction=destruction+excluded.destruction,
                def_wars=def_wars+excluded.def_wars,
                def_attacks=def_attacks+excluded.def_attacks,
                def_threes=def_threes+excluded.def_threes,
                last_seen=excluded.last_seen''',
                (m['tag'], m['name'], 1, m['attacks'],
                 m['three_stars'], m['stars'], m['destruction'],
                 1, m['def_attacks'], m['def_threes'], now))
        if commit:
            self.db.commit()

    def streak(self, tag):
        """Consecutive most-recent wars (with attack detail) where the player 3-starred."""
        rows = self.db.execute('''SELECT wm.three_stars FROM war_members wm
            JOIN wars w ON w.war_id = wm.war_id
            WHERE wm.tag=? ORDER BY w.end_time DESC''', (tag,)).fetchall()
        n = 0
        for (threes,) in rows:
            if threes > 0:
                n += 1
            else:
                break
        return n

    def set_meta(self, tag, display_name=None, card_title=None):
        self.db.execute('''INSERT INTO player_meta (tag, display_name, card_title) VALUES (?,?,?)
            ON CONFLICT(tag) DO UPDATE SET
            display_name=COALESCE(excluded.display_name, display_name),
            card_title=COALESCE(excluded.card_title, card_title)''',
            (tag, display_name, card_title))
        self.db.commit()

    def get_meta(self, tag):
        row = self.db.execute('SELECT display_name, card_title FROM player_meta WHERE tag=?', (tag,)).fetchone()
        if not row:
            return {}
        return {'display_name': row[0], 'card_title': row[1]}

    def alltime_mvp(self):
        """Highest 3-star rate across tracked wars (min 1 attack)."""
        row = self.db.execute('''SELECT tag, name, three_stars, attacks FROM players
            WHERE attacks > 0
            ORDER BY CAST(three_stars AS REAL) / attacks DESC, three_stars DESC LIMIT 1''').fetchone()
        if not row:
            return None
        tag, name, threes, attacks = row
        return {'tag': tag, 'name': name, 'threes': threes, 'attacks': attacks,
                'rate': threes / attacks * 100}

    def leaderboard(self):
        return self.db.execute('''SELECT tag, name, wars, attacks, three_stars, stars,
            destruction, def_attacks, def_threes FROM players
            ORDER BY three_stars DESC, stars DESC''').fetchall()

    def top_players(self, limit=5):
        cur = self.db.execute('''SELECT tag, name, attacks, three_stars, destruction FROM players
            WHERE attacks > 0
            ORDER BY three_stars DESC, CAST(three_stars AS REAL) / attacks DESC,
                     destruction DESC LIMIT ?''', (limit,))
        return [{'tag': t, 'name': n, 'threes': th,
                 'avg_dest': (d / a if a else 0), 'hit_rate': (th / a * 100 if a else 0)}
                for t, n, a, th, d in cur.fetchall()]

    def find_players(self, query):
        like = f'%{query}%'
        return self.db.execute('''SELECT tag, name FROM players
            WHERE name LIKE ? OR tag LIKE ? ORDER BY three_stars DESC LIMIT 25''',
            (like, like)).fetchall()

    def add_mvp(self, tag):
        self.db.execute('UPDATE players SET mvps=mvps+1 WHERE tag=?', (tag,))
        self.db.commit()

    def get_player(self, tag):
        return self.db.execute('''SELECT tag, name, wars, attacks, three_stars, stars,
            destruction, def_attacks, def_threes, mvps FROM players WHERE tag=?''', (tag,)).fetchone()

    def weekly_rows(self, since_iso):
        cutoff = datetime.fromisoformat(since_iso).strftime('%Y%m%dT%H%M%S')
        return self.db.execute("""SELECT p.tag,p.name,COUNT(*),SUM(wm.attacks),
            SUM(wm.three_stars),SUM(wm.stars),SUM(wm.destruction)
            FROM war_members wm JOIN wars w ON w.war_id=wm.war_id
            JOIN players p ON p.tag=wm.tag WHERE w.end_time >= ?
            GROUP BY p.tag,p.name ORDER BY SUM(wm.three_stars) DESC,SUM(wm.stars) DESC""",
            (cutoff,)).fetchall()


class CocClient:
    def __init__(self, base):
        self.base = base

    def _key(self):
        key = os.environ.get('COC_API_KEY', '').strip()
        if not key:
            try:
                key = (self.base / '.coc-token').read_text().strip()
            except OSError:
                key = ''
        return key

    def configured(self):
        return bool(self._key())

    async def get(self, path):
        key = self._key()
        if not key:
            return None, 'no-key'
        headers = {'Authorization': f'Bearer {key}', 'Accept': 'application/json'}
        try:
            timeout = aiohttp.ClientTimeout(total=20)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.get(API + path, headers=headers) as r:
                    if r.status == 200:
                        return await r.json(), None
                    return None, f'http-{r.status}'
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            log.warning('CoC API error on %s: %s', path, e)
            return None, 'network'


def _fmt_row(i, p, english=False):
    tag, name, wars, attacks, threes, stars, dest, def_atk, def_3 = p
    rate = (threes / attacks * 100) if attacks else 0.0
    avg_stars = (stars / attacks) if attacks else 0.0
    avg_dest = (dest / attacks) if attacks else 0.0
    medal = {1: '🥇', 2: '🥈', 3: '🥉'}.get(i, f'`{i}.`')
    if english:
        attack_word = 'attack' if attacks == 1 else 'attacks'
        war_word = 'war' if wars == 1 else 'wars'
        return (f'{medal} **{name}** `{tag}`\n'
                f'⚔️ {attacks} {attack_word} in {wars} {war_word} • 🔥 3-star hits: **{threes}** ({rate:.0f}%) • '
                f'⭐ Avg. stars: {avg_stars:.2f} • 💥 Avg. destruction: {avg_dest:.1f}% • 🛡️ {def_3}/{def_atk}')
    return (f'{medal} **{name}** `{tag}`\n'
            f'⚔️ {attacks} هجمة في {wars} حرب • 🔥 **{threes}** مسح ({rate:.0f}%) • '
            f'⭐ {avg_stars:.2f} • 💥 {avg_dest:.1f}% • 🛡️ {def_3}/{def_atk}')


def _player_card(p):
    tag, name, wars, attacks, threes, stars, dest, def_atk, def_3 = p[:9]
    rate = (threes / attacks * 100) if attacks else 0.0
    avg_stars = (stars / attacks) if attacks else 0.0
    avg_dest = (dest / attacks) if attacks else 0.0
    return {
        'name': name, 'tag': tag, 'wars': wars, 'attacks': attacks,
        'threes': threes, 'rate': rate, 'avg_stars': avg_stars,
        'avg_dest': avg_dest, 'def_atk': def_atk, 'def_3': def_3,
    }


def install_playerstats(bot: commands.Bot, BASE):
    store = StatsStore(Path(__file__).resolve().parent / 'stats.sqlite3')
    coc = CocClient(Path(__file__).resolve().parent.parent)
    stats_lock = asyncio.Lock()

    def clan_tag():
        return store.config_get('clan_tag') or '#2C2289YRC'

    def announce_channel_id():
        v = store.config_get('announce_channel_id')
        return int(v) if v else 1573713084290302002

    async def send_announce(embed, file=None):
        ch_id = announce_channel_id()
        if not ch_id:
            return
        ch = bot.get_channel(ch_id) or await bot.fetch_channel(ch_id)
        if ch:
            try:
                await ch.send(embed=embed, file=file) if file else await ch.send(embed=embed)
            except discord.HTTPException:
                log.exception('Failed to announce in %s', ch_id)
                raise

    def compute_members(clan_side, enemy_side):
        """Build per-member deltas + defense stats from a war payload."""
        defense = {}  # defender tag -> [attacks, threes]
        for attacker in enemy_side.get('members', []):
            for atk in attacker.get('attacks') or []:
                d = defense.setdefault(atk['defenderTag'], [0, 0])
                d[0] += 1
                if atk.get('stars') == 3:
                    d[1] += 1
        members = []
        for m in clan_side.get('members', []):
            atks = m.get('attacks') or []
            d = defense.get(m['tag'], [0, 0])
            members.append({
                'tag': m['tag'], 'name': m['name'],
                'attacks': len(atks),
                'three_stars': sum(1 for a in atks if a.get('stars') == 3),
                'stars': sum(a.get('stars', 0) for a in atks),
                'destruction': sum(a.get('destructionPercentage', 0) for a in atks),
                'best': max(((a.get('stars', 0), a.get('destructionPercentage', 0)) for a in atks), default=None),
                'def_attacks': d[0], 'def_threes': d[1],
            })
        return members

    async def process_war(war, announce=True):
        clan = war.get('clan', {})
        enemy = war.get('opponent', {})
        end = _parse_coc_time(war.get('endTime'))
        war_id = f"{clan.get('tag')}|{enemy.get('tag')}|{war.get('endTime')}"
        members = compute_members(clan, enemy)
        async with stats_lock:
            existing=store.db.execute('SELECT announced,data FROM wars WHERE war_id=?',(war_id,)).fetchone()
            if existing and (existing[0] or not announce):
                return False
            if not existing:
                try:
                    store.db.execute('BEGIN IMMEDIATE')
                    store.apply_war(members, war_id, commit=False)
                    attackers=[m for m in members if m['attacks']]
                    if attackers:
                        best=max(attackers,key=lambda m:(m['stars'],m['destruction']))
                        store.db.execute('UPDATE players SET mvps=mvps+1 WHERE tag=?',(best['tag'],))
                    store.db.execute('INSERT INTO wars(war_id,opponent,end_time,announced,data) VALUES(?,?,?,?,?)',
                        (war_id,enemy.get('name','?'),war.get('endTime',''),0,json.dumps(war)))
                    store.db.commit()
                except Exception:
                    store.db.rollback()
                    raise
        if not announce:
            return True
        a, b = clan, enemy
        lhs=(a.get('stars',0),a.get('destructionPercentage',0))
        rhs=(b.get('stars',0),b.get('destructionPercentage',0))
        result = 'win' if lhs > rhs else ('lose' if lhs < rhs else 'tie')
        emoji = {'win': '🏆', 'lose': '💔', 'tie': '🤝'}.get(result, '⚔️')
        e = discord.Embed(
            title=f'{emoji} War result vs {enemy.get("name", "?")}',
            color=GOLD if result == 'win' else RED,
            timestamp=end or datetime.now(timezone.utc))
        e.add_field(name='3M', value=f"⭐ {clan.get('stars', 0)} • 💥 {clan.get('destructionPercentage', 0):.1f}%", inline=True)
        e.add_field(name=enemy.get('name', 'Opponent'), value=f"⭐ {enemy.get('stars', 0)} • 💥 {enemy.get('destructionPercentage', 0):.1f}%", inline=True)
        attackers = [m for m in members if m['attacks']]
        if attackers:
            mvp = max(attackers, key=lambda m: (m['stars'], m['destruction']))
            e.add_field(
                name='🌟 War MVP',
                value=(f"**{mvp['name']}** `{mvp['tag']}`\n"
                       f"⭐ {mvp['stars']} stars • 💥 {mvp['destruction'] / mvp['attacks']:.0f}% avg. destruction"
                       + (f" • 🔥 3-star hits: {mvp['three_stars']}" if mvp['three_stars'] else '')),
                inline=False)
            top = sorted(attackers, key=lambda m: (m['stars'], m['destruction']), reverse=True)[1:4]
            if top:
                e.add_field(name='Top performers 👏',
                            value='\n'.join(f"• **{m['name']}** — ⭐{m['stars']} 💥{m['destruction'] / m['attacks']:.0f}%" for m in top),
                            inline=False)
        e.set_footer(text=FOOTER)
        card_file = None
        if attackers:
            try:
                from mvp_card import make_mvp_card
                streak = store.streak(mvp['tag'])
                alltime = store.alltime_mvp()
                meta = store.get_meta(mvp['tag'])
                buf = make_mvp_card(BASE, mvp, enemy.get('name', '?'), result, clan=clan, enemy=enemy,
                                    streak=streak, alltime=alltime, meta=meta)
                if buf:
                    card_file = discord.File(buf, filename='mvp.png')
                    e.set_image(url='attachment://mvp.png')
            except Exception:
                log.exception('MVP card build failed')
        await send_announce(e, file=card_file)
        try:
            from mvp_card import make_war_card

            def _rows(ms):
                rows = []
                for m in sorted(ms, key=lambda x: x.get('mapPosition', 99)):
                    atks = m.get('attacks') or []
                    rows.append({
                        'name': m.get('name', '?'),
                        'stars_per_attack': [a.get('stars', 0) for a in atks],
                        'dest': (sum(a.get('destructionPercentage', 0) for a in atks) / len(atks)) if atks else None,
                    })
                return rows

            def _tot(side):
                all_atk = [a for m in side.get('members', []) for a in (m.get('attacks') or [])]
                t = sum(a.get('duration', 0) for a in all_atk) / len(all_atk) if all_atk else None
                avg_d = (sum(a.get('destructionPercentage', 0) for a in all_atk) / len(all_atk)) if all_atk else side.get('destructionPercentage', 0)
                return {'stars': side.get('stars', 0), 'avg_dest': avg_d,
                        'avg_time': f'{int(t // 60)}:{int(t % 60):02d}' if t is not None else None}

            en_badge = None
            try:
                import urllib.request
                from io import BytesIO as _BIO
                from PIL import Image as _Img
                burl = (enemy.get('badgeUrls') or {}).get('medium')
                if burl:
                    en_badge = _Img.open(_BIO(urllib.request.urlopen(burl, timeout=10).read()))
            except Exception:
                log.exception('Enemy badge fetch failed')
            wbuf = make_war_card(BASE, '3M E-SPORTS', enemy.get('name', '?'), result,
                                 _rows(clan.get('members', [])), _rows(enemy.get('members', [])),
                                 _tot(clan), _tot(enemy), our_badge=None, en_badge=en_badge)
            if wbuf:
                ch_id2 = announce_channel_id()
                ch2 = bot.get_channel(int(ch_id2)) if ch_id2 else None
                if ch2:
                    await ch2.send(file=discord.File(wbuf, filename='war.png'))
        except Exception:
            log.exception('War card build failed')
        # The separate match-result poster uses the same full API payload.
        from matchcard import make_match_card
        import io
        perfs=[dict(tag=m['tag'],name=m['name'],stars=m['stars'],dest=m['destruction']/m['attacks']) for m in members if m['attacks']]
        perfs.sort(key=lambda p:(p['stars'],p['dest']),reverse=True)
        out=io.BytesIO()
        make_match_card(BASE,out,opp_name=enemy.get('name','?'),our_stars=clan.get('stars',0),opp_stars=enemy.get('stars',0),our_dest=clan.get('destructionPercentage',0),opp_dest=enemy.get('destructionPercentage',0),event_line='CLAN WAR',performers=perfs,opp_logo=await __import__('matchcard').fetch_opponent_badge(enemy))
        out.seek(0)
        ch=bot.get_channel(announce_channel_id()) or await bot.fetch_channel(announce_channel_id())
        await ch.send(file=discord.File(out,filename='match-result.png'))
        store.db.execute('UPDATE wars SET announced=1 WHERE war_id=?',(war_id,))
        store.db.commit()
        return True

    async def backfill_warlog():
        return  # Summary-only old wars must never block currentwar detail ingestion.

    war_state = {'phase': None, 'prep_reminded': False}

    @tasks.loop(minutes=5)
    async def war_monitor():
        tag = clan_tag()
        if not tag or not coc.configured():
            return
        data, err = await coc.get(f'/clans/{tag.replace("#", "%23")}/currentwar')
        if err or not data:
            return
        state = data.get('state')
        if state == 'preparation':
            start = _parse_coc_time(data.get('startTime'))
            if start is not None and start <= datetime.now(timezone.utc):
                return  # Ignore stale preparation data after the start.
            if store.config_get('prep_war') != data.get('startTime'):
                war_state['phase'] = 'preparation'
                war_state['prep_reminded'] = False
                enemy = data.get('opponent', {})
                start = _parse_coc_time(data.get('startTime'))
                e = discord.Embed(
                    title='⚔️ War found!',
                    description=(f"Opponent: **{enemy.get('name', '?')}**\n"
                                 'Preparation has started. Check your armies and bases. 🛡️'),
                    color=GOLD, timestamp=datetime.now(timezone.utc))
                if start:
                    e.add_field(name='War starts', value=f'<t:{int(start.timestamp())}:R>', inline=False)
                e.set_footer(text=FOOTER)
                await send_announce(e)
                store.config_set('prep_war', data.get('startTime', ''))
            if not war_state['prep_reminded']:
                start = _parse_coc_time(data.get('startTime'))
                if _prep_reminder_due(start, datetime.now(timezone.utc)):
                    war_state['prep_reminded'] = True
                    e = discord.Embed(
                        title='⏰ Preparation ends soon',
                        description=f"War starts <t:{int(start.timestamp())}:R>. Review the lineup and get your attacks ready. 🔥",
                        color=RED, timestamp=datetime.now(timezone.utc))
                    e.set_footer(text=FOOTER)
                    await send_announce(e)
        elif state == 'inWar':
            war_state['phase'] = 'inWar'
            war_state['prep_reminded'] = False
        elif state == 'warEnded':
            war_state['phase'] = 'warEnded'
            war_state['prep_reminded'] = False
            try:
                await process_war(data, announce=True)
            except Exception:
                log.exception('Failed to process ended war')

    @war_monitor.before_loop
    async def before_monitor():
        await bot.wait_until_ready()
        await backfill_warlog()

    @tasks.loop(hours=1)
    async def weekly_report():
        ch_id = announce_channel_id()
        if not ch_id:
            return
        last = store.config_get('last_weekly_report')
        now = datetime.now(timezone.utc)
        if last:
            try:
                if now - datetime.fromisoformat(last) < timedelta(days=7):
                    return
            except ValueError:
                pass
        since = (now - timedelta(days=7)).isoformat()
        rows = store.weekly_rows(since)
        if not rows:
            store.config_set('last_weekly_report', now.isoformat())
            return
        total_wars = store.db.execute(
            "SELECT COUNT(*) FROM wars WHERE end_time >= ?",
            ((now - timedelta(days=7)).strftime('%Y%m%dT%H%M%S'),)).fetchone()[0]
        e = discord.Embed(
            title='📊 Weekly report - 3M E-SPORTS',
            description=f'Team performance over the last 7 days • {total_wars} tracked wars',
            color=GOLD, timestamp=now)
        lines = []
        for i, row in enumerate(rows[:5], 1):
            tag, name, wars, attacks, threes, stars, dest = row
            rate = (threes / attacks * 100) if attacks else 0
            medal = {1: '🥇', 2: '🥈', 3: '🥉'}.get(i, f'`{i}.`')
            lines.append(f'{medal} **{name}** — 🔥 3-star hits: {threes} ({rate:.0f}%) • ⭐ {stars / attacks:.2f}' if attacks else f'{medal} **{name}**')
        e.add_field(name='Top players', value='\n'.join(lines) or 'No data', inline=False)
        e.set_footer(text=FOOTER)
        await send_announce(e)
        store.config_set('last_weekly_report', now.isoformat())

    @weekly_report.before_loop
    async def before_weekly():
        await bot.wait_until_ready()

    # ---------- slash commands ----------

    async def player_autocomplete(interaction, current):
        return [app_commands.Choice(name=f'{name} ({tag})', value=tag)
                for tag, name in store.find_players(current)]

    def stats_embed(rows, title, english=False):
        e = discord.Embed(title=title, color=GOLD, timestamp=datetime.now(timezone.utc))
        if not rows:
            e.description = ('No war stats recorded yet. Stats are added after each war. ⚔️' if english else
                             'لسه مفيش إحصائيات متسجلة — البوت بيسجل أول ما أول حرب تخلص ⚔️')
        else:
            e.description = '\n\n'.join(_fmt_row(i, p, english=english) for i, p in enumerate(rows[:15], 1))
        legend = (' • 🛡️ = times tripled / defenses faced' if english else ' • 🛡️ = مرات المسح ضد بيسه') if rows else ''
        e.set_footer(text=FOOTER + legend)
        return e

    @bot.tree.command(name='playerstats', description='ترتيب اللاعبين: الحروب والمسحات والمعدلات.')
    async def playerstats_command(interaction: discord.Interaction):
        await interaction.response.defer()
        rows = store.leaderboard()
        e = stats_embed(rows, '🏆 3M player rankings', english=True)
        await interaction.followup.send(embed=e)

    @bot.tree.command(name='topplayers', description='كرت أفضل لاعبي 3M.')
    async def topplayers_command(interaction: discord.Interaction):
        await interaction.response.defer()
        rows = store.top_players(5)
        if not rows:
            await interaction.followup.send('لسه مفيش إحصائيات حروب كفاية.', ephemeral=True)
            return
        try:
            from mvp_card import make_top_card
            buf = make_top_card(BASE, rows)
        except Exception:
            log.exception('top card build failed')
            buf = None
        if buf:
            await interaction.followup.send(file=discord.File(buf, filename='top.png'))
        else:
            e = stats_embed(store.leaderboard(), '🏆 ترتيب لاعبين 3M — إحصائيات الحروب')
            await interaction.followup.send(embed=e)

    @bot.tree.command(name='compare', description='مقارنة لاعبين وجه لوجه.')
    @app_commands.describe(player1='اللاعب الأول', player2='اللاعب التاني')
    @app_commands.autocomplete(player1=player_autocomplete, player2=player_autocomplete)
    async def compare_command(interaction: discord.Interaction, player1: str, player2: str):
        p1, p2 = store.get_player(_norm_tag(player1)), store.get_player(_norm_tag(player2))
        if not p1 or not p2:
            await interaction.response.send_message('❌ لاعب منهم مش متسجل عندي لسه.', ephemeral=True)
            return
        c1, c2 = _player_card(p1), _player_card(p2)

        def line(label, v1, v2, fmt='{}'):
            mark = '🟰'
            try:
                if v1 > v2:
                    mark = '⬅️'
                elif v2 > v1:
                    mark = '➡️'
            except TypeError:
                pass
            return f'{label}: `{fmt.format(v1)}` {mark} `{fmt.format(v2)}`'

        e = discord.Embed(title=f'⚔️ {c1["name"]} 🆚 {c2["name"]}', color=GOLD,
                          timestamp=datetime.now(timezone.utc))
        e.description = '\n'.join([
            line('🔥 مسح', c1['threes'], c2['threes']),
            line('📈 معدل المسح', c1['rate'], c2['rate'], '{:.0f}%'),
            line('⚔️ هجمات', c1['attacks'], c2['attacks']),
            line('🛡️ حروب', c1['wars'], c2['wars']),
            line('⭐ متوسط النجوم', c1['avg_stars'], c2['avg_stars'], '{:.2f}'),
            line('💥 متوسط النسبة', c1['avg_dest'], c2['avg_dest'], '{:.1f}%'),
            line('🏰 مرات انمسح بيسه', c1['def_3'], c2['def_3']),
        ])
        e.set_footer(text=FOOTER)
        await interaction.response.send_message(embed=e)

    @bot.tree.command(name='playercard', description='كرت اللاعب: إحصائياته وألقاب MVP.')
    @app_commands.describe(player_tag='اللاعب')
    @app_commands.autocomplete(player_tag=player_autocomplete)
    async def playercard_command(interaction: discord.Interaction, player_tag: str):
        await interaction.response.defer()
        tag = _norm_tag(player_tag)
        row = store.get_player(tag)
        if not row:
            await interaction.followup.send('❌ اللاعب ده مش متسجل عندي لسه.', ephemeral=True)
            return
        (tag, name, wars, attacks, threes, stars, dest, def_atk, def_3, mvps) = row
        p = {'tag': tag, 'name': name, 'wars': wars, 'attacks': attacks,
             'three_stars': threes, 'stars': stars, 'destruction': dest, 'mvps': mvps}
        try:
            from mvp_card import make_profile_card
            buf = make_profile_card(BASE, p, streak=store.streak(tag), meta=store.get_meta(tag))
        except Exception:
            log.exception('profile card failed')
            buf = None
        if buf:
            await interaction.followup.send(file=discord.File(buf, filename='player.png'))
        else:
            await interaction.followup.send('❌ معرفتش أعمل الكرت دلوقتي.')

    @bot.tree.command(name='lineup', description='اقتراح تشكيلة من إحصائيات الحروب.')
    @app_commands.describe(size='عدد اللاعبين في التشكيلة (افتراضي 15)')
    async def lineup_command(interaction: discord.Interaction, size: int = 15):
        rows = [r for r in store.leaderboard() if r[3] >= 2]  # need >= 2 attacks
        if not rows:
            await interaction.response.send_message('لسه مفيش بيانات كفاية لاقتراح تشكيلة ⚔️', ephemeral=True)
            return
        size = max(5, min(size, 30))

        def score(p):
            tag, name, wars, attacks, threes, stars, dest, def_atk, def_3 = p
            rate = threes / attacks
            return rate * 100 + (stars / attacks) * 10 + (dest / attacks) / 10

        picked = sorted(rows, key=score, reverse=True)[:size]
        e = discord.Embed(title=f'🛡️ تشكيلة الحرب المقترحة ({len(picked)} لاعب)', color=GOLD,
                          timestamp=datetime.now(timezone.utc))
        e.description = '\n'.join(
            f'`{i}.` **{p[1]}** — 🔥 {p[4]} مسح • ⭐ {p[5] / p[3]:.2f} • 💥 {p[6] / p[3]:.0f}%'
            for i, p in enumerate(picked, 1))
        e.set_footer(text=FOOTER + ' • الترتيب حسب معدل المسح و النجوم')
        await interaction.response.send_message(embed=e)

    @bot.tree.command(name='setclan', description='تحديد الكلان اللي البوت يتابعه. للأدمن بس.')
    @app_commands.describe(tag='تاج الكلان زي #ABC123')
    @app_commands.checks.has_permissions(administrator=True)
    async def setclan_command(interaction: discord.Interaction, tag: str):
        await interaction.response.defer(ephemeral=True)
        tag = _norm_tag(tag)
        if coc.configured():
            data, err = await coc.get(f'/clans/{tag.replace("#", "%23")}')
            if err or not data:
                await interaction.followup.send(f'❌ مش قادر أوصل للكلان — اتأكد من التاج و من مفتاح الـ API.', ephemeral=True)
                return
            store.config_set('clan_tag', tag)
            bot.dispatch('stats_clan_changed')
            await interaction.followup.send(f'✅ تمام! البوت دلوقتي بيتابع كلان **{data.get("name")}**', ephemeral=True)
        else:
            store.config_set('clan_tag', tag)
            bot.dispatch('stats_clan_changed')
            await interaction.followup.send(f'✅ اتسجل التاج — هيشتغل أول ما مفتاح الـ API يتضاف.', ephemeral=True)

    @bot.tree.command(name='statschannel', description='تحديد روم الإعلانات. للأدمن بس.')
    @app_commands.checks.has_permissions(administrator=True)
    async def statschannel_command(interaction: discord.Interaction, channel: discord.TextChannel):
        store.config_set('announce_channel_id', channel.id)
        await interaction.response.send_message(f'✅ إعلانات الحروب و التقرير الأسبوعي هتنزل في {channel.mention}', ephemeral=True)

    @bot.tree.command(name='warstatus', description='حالة الحرب الحالية للكلان.')
    async def warstatus_command(interaction: discord.Interaction):
        await interaction.response.defer()
        tag = clan_tag()
        if not tag:
            await interaction.followup.send('⚠️ الأدمن لسه محددش كلان البطولات — استخدم `/setclan`')
            return
        if not coc.configured():
            await interaction.followup.send('⚠️ مفتاح الـ CoC API لسه مش متضاف للبوت.')
            return
        data, err = await coc.get(f'/clans/{tag.replace("#", "%23")}/currentwar')
        if err or not data:
            await interaction.followup.send(f'⚠️ مش قادر أجيب بيانات الحرب دلوقتي ({err}).')
            return
        state = data.get('state')
        if state == 'notInWar':
            await interaction.followup.send('😴 الكلان مش في حرب دلوقتي.')
            return
        clan, enemy = data.get('clan', {}), data.get('opponent', {})
        label = {'preparation': '🛡️ يوم التجهيز', 'inWar': '⚔️ يوم الحرب', 'warEnded': '🏁 الحرب خلصت'}.get(state, state)
        e = discord.Embed(title=f'{label} — ضد {enemy.get("name", "?")}', color=GOLD,
                          timestamp=datetime.now(timezone.utc))
        e.add_field(name='3M E-SPORTS', value=f"⭐ {clan.get('stars', 0)} • 💥 {clan.get('destructionPercentage', 0):.1f}% • ⚔️ {clan.get('attacks', 0)}", inline=True)
        e.add_field(name=enemy.get('name', '?'), value=f"⭐ {enemy.get('stars', 0)} • 💥 {enemy.get('destructionPercentage', 0):.1f}%", inline=True)
        end = _parse_coc_time(data.get('endTime'))
        if end and state == 'inWar':
            e.add_field(name='الحرب تخلص', value=f'<t:{int(end.timestamp())}:R>', inline=False)
        e.set_footer(text=FOOTER)
        await interaction.followup.send(embed=e)

    async def _save_mvp_image(interaction: discord.Interaction, player_tag: str, image: discord.Attachment):
        if not (image.content_type or '').startswith('image/'):
            await interaction.response.send_message('❌ الملف لازم يكون صورة.', ephemeral=True)
            return
        safe = _norm_tag(player_tag).lstrip('#')
        img_dir = BASE / 'mvp_images'
        img_dir.mkdir(exist_ok=True)
        ext = (image.filename or 'img.png').rsplit('.', 1)[-1].lower()[:4] or 'png'
        try:
            for old_img in img_dir.glob(safe + '.*'):
                old_img.unlink()
            await image.save(img_dir / f'{safe}.{ext}')
        except Exception:
            await interaction.response.send_message('❌ حصل خطأ في حفظ الصورة.', ephemeral=True)
            return
        await interaction.response.send_message(f'✅ صورة `{_norm_tag(player_tag)}` اتسجلت — هتظهر في كرت الـ MVP الجاي.', ephemeral=True)

    @bot.tree.command(name='setmvpimage', description='تحديد صورة اللاعب لكرت MVP. للأدمن بس.')
    @app_commands.describe(player_tag='تاج اللاعب زي #ABC123', image='صورة الشخصية')
    @app_commands.checks.has_permissions(administrator=True)
    async def setmvpimage_command(interaction: discord.Interaction, player_tag: str, image: discord.Attachment):
        await _save_mvp_image(interaction, player_tag, image)

    @bot.tree.command(name='editplayer', description='تعديل صورة أو اسم أو لقب اللاعب. للأدمن بس.')
    @app_commands.describe(player_tag='تاج اللاعب زي #ABC123', image='صورة الكرت (اختياري)',
                           name='اسم اللاعب على الكرت (اختياري)', title='لقب اللاعب بالإنجليزي زي CAPTAIN (اختياري)')
    @app_commands.checks.has_permissions(administrator=True)
    async def editplayer_command(interaction: discord.Interaction, player_tag: str,
                                 image: discord.Attachment = None, name: str = None, title: str = None):
        if image is None and not name and not title:
            await interaction.response.send_message('❌ حدد حاجة واحدة على الأقل: صورة أو اسم أو لقب.', ephemeral=True)
            return
        tag = _norm_tag(player_tag)
        changed = []
        if name or title:
            store.set_meta(tag, display_name=name or None, card_title=(title or None))
            if name:
                changed.append(f'الاسم: **{name}**')
            if title:
                changed.append(f'اللقب: **{title}**')
        if image is not None:
            if not (image.content_type or '').startswith('image/'):
                await interaction.response.send_message('❌ الملف لازم يكون صورة.', ephemeral=True)
                return
            safe = tag.lstrip('#')
            img_dir = BASE / 'mvp_images'
            img_dir.mkdir(exist_ok=True)
            ext = (image.filename or 'img.png').rsplit('.', 1)[-1].lower()[:4] or 'png'
            try:
                for old_img in img_dir.glob(safe + '.*'):
                    old_img.unlink()
                await image.save(img_dir / f'{safe}.{ext}')
                changed.append('الصورة ✅')
            except Exception:
                await interaction.response.send_message('❌ حصل خطأ في حفظ الصورة.', ephemeral=True)
                return
        await interaction.response.send_message(
            f'✅ بيانات `{tag}` اتحدثت: ' + ' • '.join(changed) + ' — هتظهر في كرت الـ MVP الجاي.',
            ephemeral=True)

    @setclan_command.error
    @statschannel_command.error
    @setmvpimage_command.error
    @editplayer_command.error
    async def stats_perm_error(interaction, error):
        if isinstance(error, app_commands.errors.MissingPermissions):
            await interaction.response.send_message('❌ الأمر ده للأدمن فقط!', ephemeral=True)
        else:
            log.error('Stats command failed', exc_info=(type(error), error, error.__traceback__))

    @bot.listen('on_ready')
    async def _stats_loops_start():
        if not war_monitor.is_running():
            war_monitor.start()
        if not weekly_report.is_running():
            weekly_report.start()

    print('STATS module loaded.', flush=True)
    return store, coc, process_war
