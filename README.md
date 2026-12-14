# 3M STATS

A Discord bot for a Clash of Clans clan. It follows the clan's wars through the Clash of Clans API and turns the results into rendered image cards: the MVP of the war, the war results, the match result and the cumulative team standings.

Built for the 3M E-SPORTS clan and running in production since November 2026.

## What it does

- Checks the current war every 5 minutes and records each finished war once, so a war is never counted twice.
- Posts an MVP card, a WAR RESULTS card and a MATCH RESULT card to the announcement channel you choose.
- Keeps a per-player record (wars, attacks, stars, three star attacks, destruction percentage) in SQLite and renders it as cards.
- Sends a weekly report and a short preparation reminder inside the last hour before a war starts.
- 13 slash commands, with autocomplete for player tags and for the last 10 wars.

## Commands

| Command | What it does |
| --- | --- |
| `/playerstats` | Leaderboard of the tracked clan |
| `/topplayers` | Top players card |
| `/compare` | Head to head between two players |
| `/playercard` | Profile card for one player |
| `/lineup` | Suggested war lineup from the recorded stats |
| `/warstatus` | State of the current war |
| `/matchresult` | Match result card picked from the war log |
| `/teamstats` | Cumulative standings card |
| `/setclan` | Set the clan the bot tracks (admin) |
| `/statschannel` | Set the announcement channel (admin) |
| `/setmvpimage` | Set a player photo for the MVP card (admin) |
| `/editplayer` | Edit a player's card name or title (admin) |
| `/about` | Short embed about the team (admin) |

## Tech

- Python 3.10+
- `discord.py` 2.x (slash commands, `app_commands`)
- `aiohttp` for the Clash of Clans API
- `Pillow` for the card rendering
- SQLite for the war and player database

## Project layout

```
bot.py            entry point, war log cache, /matchresult, /teamstats, /about
stats_module.py   database, Clash API client, polling loop, the other 10 commands
matchcard.py      match result card
teamstats_card.py cumulative standings card
mvp_card.py       MVP, player and top players cards
requirements.txt  dependencies
```

## Setup

1. Install the dependencies:

   ```sh
   pip install -r requirements.txt
   ```

2. Create a Discord application, add a bot to it, and invite the bot to your server with the `bot` and `applications.commands` scopes.

3. Give the bot its credentials. The Discord token comes from the `DISCORD_TOKEN` environment variable, or from a `.tracker-token` file next to `bot.py`. The Clash of Clans API key comes from the `COC_API_KEY` environment variable, or from a `.coc-token` file in the same place. Both files are gitignored.

   ```sh
   export DISCORD_TOKEN='...'
   export COC_API_KEY='...'
   ```

   The Clash API key must be created on the Supercell developer site with the IP of the machine that runs the bot on its allow list.

4. Point the bot at your server and clan. `GUILD` in `bot.py` is the server id used for command sync, and the clan tag falls back to the constant in `stats_module.py` until you run `/setclan`. Add your own roster to `ROSTER` in `bot.py` if you want player cards before the first war is recorded.

5. Run it:

   ```sh
   python bot.py
   ```

6. In Discord, run `/setclan` with your clan tag and `/statschannel` with the channel that should receive the war posts.

## Assets

The card renderers read images and fonts from an `assets/` folder next to the code, which is not in this repository because it holds player photos and licensed display fonts. The cards fall back to system fonts when the display fonts are missing. The folder holds:

- `art/dragon.png` for the standings card background
- `logo.png` for the war cards
- `mvp_images/` for the player photos set with `/setmvpimage`
- optionally `3MDisplay-Bold.ttf` and `3MDisplay-Regular.ttf` for the display font

## Notes

- No tokens, keys or databases are in this repository. The bot reads them from the environment or from local files that `.gitignore` keeps out of git.
- Player tags and names are not seeded in the code. They come from the wars the bot records, so a fresh install starts empty.
- Automatic public messages are in English. Command descriptions and admin replies are in Arabic, which is how the bot is used by its community.
