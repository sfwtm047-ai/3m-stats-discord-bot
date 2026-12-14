import asyncio, io, json, os, sys
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands, tasks
ROOT=Path(__file__).resolve().parent.parent
BASE=Path(__file__).resolve().parent / "assets"
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
sys.path.append(str(BASE))
import matchcard, teamstats_card
from stats_module import install_playerstats
GUILD=discord.Object(id=1340328774721601639)
class StatsBot(commands.Bot):
    async def setup_hook(self):
        self.tree.copy_global_to(guild=GUILD)
        cmds=await self.tree.sync(guild=GUILD)
        print(f'[3M-STATS] synced {len(cmds)} command(s)',flush=True)
bot=StatsBot(command_prefix='!',intents=discord.Intents.default())
store,coc,process_war=install_playerstats(bot,BASE)
# Seed your own roster here, or leave it empty and let wars populate the database.
# ROSTER = [('#PLAYERTAG', 'NAME'), ...]
ROSTER = []

for tag,name in ROSTER:
    store.db.execute('INSERT OR IGNORE INTO players(tag,name) VALUES(?,?)',(tag,name))
store.db.commit()
warlog_cache={'tag':None,'items':[]}
warlog_lock=asyncio.Lock()
async def warlog():
    async with warlog_lock:
        tag=store.config_get('clan_tag') or '#2C2289YRC'
        data,err=await coc.get('/clans/'+tag.replace('#','%23')+'/warlog?limit=10')
        if err: raise RuntimeError(err)
        items=data.get('items',[])
        warlog_cache.update(tag=tag,items=items)
        return items

@tasks.loop(minutes=5)
async def refresh_warlog_cache():
    try:
        await warlog()
    except Exception as exc:
        print(f'[3M-STATS] war-log cache refresh failed: {type(exc).__name__}',flush=True)

@refresh_warlog_cache.before_loop
async def before_warlog_cache():
    await bot.wait_until_ready()
@bot.listen('on_stats_clan_changed')
async def refresh_after_clan_change():
    await refresh_warlog_cache()

@bot.tree.command(name='matchresult',description='كرت نتيجة حرب من سجل الحروب.')
@app_commands.describe(war='اختار الحرب من سجل آخر ١٠ حروب')
async def matchresult(it:discord.Interaction,war:str):
    await it.response.defer(thinking=True)
    try: items=await warlog()
    except Exception:
        await it.followup.send('مش قادر أجيب سجل الحروب دلوقتي. جرب تاني.');return
    entry=next((w for w in items if w.get('endTime')==war),None)
    if not entry:
        await it.followup.send('مش لاقي الحرب دي في السجل.');return
    clan,enemy=entry.get('clan',{}),entry.get('opponent',{})
    end=entry.get('endTime','')
    row=store.db.execute('SELECT data FROM wars WHERE end_time=? AND opponent=?',(end,enemy.get('name','?'))).fetchone()
    full=json.loads(row[0]) if row and row[0] else entry
    clan,enemy=full.get('clan',{}),full.get('opponent',{})
    perfs=[]
    for m in clan.get('members',[]):
        atks=m.get('attacks') or []
        if atks: perfs.append(dict(tag=m['tag'],name=m['name'],stars=sum(a.get('stars',0) for a in atks),dest=sum(a.get('destructionPercentage',0) for a in atks)/len(atks)))
    perfs.sort(key=lambda p:(p['stars'],p['dest']),reverse=True)
    out=io.BytesIO()
    matchcard.make_match_card(BASE,out,opp_name=enemy.get('name','?'),our_stars=clan.get('stars',0),opp_stars=enemy.get('stars',0),our_dest=clan.get('destructionPercentage',0),opp_dest=enemy.get('destructionPercentage',0),event_line=f'CLAN WAR  -  {end[6:8]}/{end[4:6]}/{end[:4]}',performers=perfs,opp_logo=await matchcard.fetch_opponent_badge(enemy))
    out.seek(0);await it.followup.send(file=discord.File(out,filename='match-result.png'))
@matchresult.autocomplete('war')
async def match_ac(it:discord.Interaction,current:str):
    tag=store.config_get('clan_tag') or '#2C2289YRC'
    items=warlog_cache['items'] if warlog_cache['tag']==tag else []
    choices=[]
    for w in items:
        e=w.get('endTime','');label=f"vs {w.get('opponent',{}).get('name','?')} - {e[6:8]}/{e[4:6]}"
        if current.lower() in label.lower():choices.append(app_commands.Choice(name=label[:100],value=e))
    return choices[:25]
@bot.tree.command(name='teamstats',description='ترتيب الفريق التراكمي في الحروب.')
async def teamstats(it:discord.Interaction):
    await it.response.defer(thinking=True)
    rows=[dict(zip(['tag','name','wars','attacks','threes','stars','destruction'],r[:7])) for r in store.leaderboard()]
    rows.sort(key=lambda p:(p['stars']/max(p['attacks'],1),p['threes']),reverse=True)
    n=store.db.execute('SELECT COUNT(*) FROM wars WHERE data IS NOT NULL').fetchone()[0]
    out=io.BytesIO();teamstats_card.make_teamstats_card(BASE,out,rows,label=f'CUMULATIVE WAR STATS  -  {n} TRACKED WARS')
    out.seek(0);await it.followup.send(file=discord.File(out,filename='team-standings.png'))
@bot.event
async def on_ready():
    print(f'[3M-STATS] ready as {bot.user}',flush=True)
    if not refresh_warlog_cache.is_running():
        refresh_warlog_cache.start()

@bot.tree.command(name='about', description='تعريف بفريق 3M E-SPORTS. للأدمن بس.')
@app_commands.checks.has_permissions(administrator=True)
@app_commands.guild_only()
async def about_command(interaction: discord.Interaction):
    embed = discord.Embed(
        title='🐉 عن فريق 3M E-SPORTS',
        description=(
            '**3M E-SPORTS** فريق مصري للرياضات الإلكترونية في كلاش أوف كلانس، '
            'اتأسس سنة 2022. بنلعب بطولات وبنبني اسمنا بروح الفريق والطموح. 🇪🇬'
        ),
        color=discord.Color(0xD4A017),
    )
    if interaction.guild.icon:
        embed.set_thumbnail(url=interaction.guild.icon.url)
    embed.add_field(
        name='🎯 هدفنا',
        value='• المنافسة في البطولات على أعلى مستوى\n'
              '• تقوية روح الفريق وتطوير اللاعبين الموهوبين\n'
              '• بناء مجتمع يليق باسم 3M',
        inline=False,
    )
    embed.add_field(
        name='🏆 إنجازاتنا',
        value='🥇 **أبطال JXJ 3v3**\n🥉 **كأس DSM AbuY3qub**',
        inline=False,
    )
    embed.add_field(
        name='💎 قيمنا',
        value='`الانضباط` `روح الفريق` `التفاني` `المنافسة` `الاحترام`',
        inline=False,
    )
    embed.add_field(
        name='⚔️ فلسفتنا',
        value='*"مش بنتكلم. بننجز."*',
        inline=False,
    )
    embed.add_field(
        name='🔗 تابع الفريق',
        value='• X (Twitter): [@3M_EG_1](https://x.com/3M_EG_1)\n'
              '• Discord: https://discord.gg/MVKJT8UqJe',
        inline=False,
    )
    embed.set_footer(text='3M E-SPORTS 🐉 مصر 🇪🇬 • تأسس سنة 2022 • رياضات كلاش أوف كلانس الإلكترونية')
    await interaction.response.send_message(embed=embed)


def read_token():
    token = os.environ.get('DISCORD_TOKEN', '').strip()
    if token:
        return token
    for path in (HERE / '.tracker-token', ROOT / '.tracker-token'):
        if path.is_file():
            return path.read_text().strip()
    raise SystemExit('No Discord token: set DISCORD_TOKEN or create .tracker-token')


bot.run(read_token())
