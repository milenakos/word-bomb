import asyncio
import contextlib
import datetime
import hashlib
import hmac
import json
import os
import random
import time
import traceback

import aiohttp
import discord
from aiohttp import web
from discord.ext import commands

from database import Channel, Profile, User

PROMPTS = [
    "ING",
    "ATI",
    "ION",
    "ESS",
    "NES",
    "ERS",
    "IES",
    "TER",
    "TIO",
    "SES",
    "ATE",
    "ENT",
    "IST",
    "ONS",
    "TIN",
    "INE",
    "EST",
    "ALI",
    "SSE",
    "TIC",
    "ISE",
    "LIN",
    "ERI",
    "PER",
    "RES",
    "ICA",
    "VER",
    "ALL",
    "OUS",
    "ANT",
    "ITI",
    "BLE",
    "LES",
    "TED",
    "CAL",
    "CON",
    "RIN",
    "TRA",
    "NGS",
    "TES",
    "MEN",
    "LIS",
    "ENE",
    "RAT",
    "TOR",
    "TRI",
    "IZE",
    "STI",
    "LIT",
    "ABL",
    "NTE",
    "DIS",
    "STE",
    "DER",
    "ISM",
    "LAT",
    "NTI",
    "ONI",
    "ARI",
    "GRA",
    "PRE",
    "IVE",
    "ILI",
    "OVE",
    "ERE",
    "STR",
    "OLO",
    "LOG",
    "PRO",
    "THE",
    "HER",
    "INT",
    "MIN",
    "IER",
    "TIE",
    "RIS",
    "NIS",
    "RAN",
    "ERA",
    "CHE",
    "RED",
    "AST",
    "NDE",
    "SIN",
    "MAT",
    "RIE",
    "NCE",
    "ECT",
    "MIS",
    "AND",
    "STA",
    "ILL",
    "ATO",
    "ELL",
    "ITE",
    "TRO",
    "LLY",
    "ORI",
    "CAT",
    "MAN",
    "INS",
    "COM",
    "IDE",
    "SHI",
    "FOR",
    "ANG",
    "CRO",
    "HAN",
    "BER",
    "SAT",
    "INC",
    "WOR",
    "CRA",
    "ATT",
    "PAT",
    "INO",
    "SCA",
]

DEFAULT_LIVES = 3
DEFAULT_SECONDS = 8
GAME_COOLDOWN = 3600
GAME_TIMEOUT = 2400  # 40 minutes, in seconds
POINT_ROUNDS = 10
VOTE_DURATION = 12 * 3600
VOTE_MULTIPLIER = 1.2
VOTE_AD = f"[Vote for the bot](<https://top.gg/bot/963107289055780934/vote>) to get x{VOTE_MULTIPLIER} inklets for the next 12 hours!"

MODES = {
    "bomb": "Bomb Party",
    "longest": "Longest Word",
    "most": "Most Words",
    "fastest": "Fastest Word",
}

MODE_RULES = {
    "bomb": "Take turns typing a word with the prompt. Fail = lose a life. Last one standing wins!",
    "longest": "Type a word with the prompt. Longest word gets 3 pts, 2nd longest 2 pts, rest 1 pt. No reusing words in a round. Most points after 10 rounds wins!",
    "most": "Type many words with the prompt before time up. Most words gets 3 pts, 2nd most 2 pts, rest 1 pt. No reusing words in a round. Most points after 10 rounds wins!",
    "fastest": "Type a word with the prompt fast. Fastest gets 3 pts, 2nd fastest 2 pts, rest 1 pt. No reusing words in a round. Most points after 10 rounds wins!",
}

ACHIEVEMENT_REWARD = 100

ACHIEVEMENTS = {
    "hitless": ("🏆", "Hitless", "Win a game of Bomb Party with all 3 lives remaining"),
    "pro": ("🧠", "Pro", "Win a non-Bomb Party game with 25 or more points"),
    "noob": ("🐣", "Noob", "Answer every round of a non-Bomb Party game but finish with 10 or less points"),
    "longfellow": ("📏", "Longfellow", "Send a 15+ letter word in Longest Word"),
    "spammer": ("📢", "Spammer", "Send 10+ words in one round of Most Words"),
    "backseater": ("🪑", "Backseater", "Say a word faster than the intended person when it's not your turn in Bomb Party"),
    "short": ("🤏", "Short", "Successfully answer with a 3 letter word"),
    "phew": ("😅", "Phew", "Answer in Bomb Party with less than 0.5 seconds left on the clock"),
    "clutch": ("🫀", "Clutch", "Answer in Bomb Party during sudden death (under 3 second rounds)"),
    "speedy": ("⚡", "Speedy", "Answer in under 2 seconds"),
    "veteran": ("🎖️", "Veteran", "Play 25 games"),
    "champion": ("👑", "Champion", "Win 10 games"),
}

with open("wordlist.txt", "r") as file:
    WORDS = {line.strip().lower() for line in file}

intents = discord.Intents.default()
intents.message_content = True
bot = commands.AutoShardedBot(intents=intents, command_prefix="None")

_ready_debounce = False
_presence_updated = 0.0
_scheduler_task: asyncio.Task[None] | None = None
_scheduler_lock = asyncio.Lock()
_next_due: dict[int, int] = {}  # channel_id -> epoch ts of its next scheduled boundary
vote_server = None


def new_game(channel: discord.abc.Messageable, lives: int, seconds: float, lock: bool = False, msg: str = "", mode: str = "bomb") -> dict:
    """State for a single bomb party game in one channel."""
    return {
        "channel": channel,
        "lives": lives,
        "seconds": seconds,
        "lock": lock,
        "msg": msg,
        "mode": mode,
        "players": {},
        "banned": set(),
        "current_player": 0,
        "prompt": "",
        "correct": False,
        "singleplayer": False,
        "rounds": 0,
        "winner_found": False,
        "collecting": True,
        "answers": {},
        "inklets": {},
        "elimination": [],
        "signed_up": [],
        "points": {},
        "round_answers": {},
        "used_prompts": set(),
        "achievements": set(),
        "answered_rounds": {},
        "turn_start": 0.0,
        "round_start": 0.0,
    }


def pick_prompt(game: dict) -> str:
    """Pick a prompt that hasn't been used yet this game."""
    available = [p for p in PROMPTS if p not in game["used_prompts"]]
    if not available:
        game["used_prompts"].clear()
        available = PROMPTS
    prompt = random.choice(available)
    game["used_prompts"].add(prompt)
    return prompt


def handle_word(game: dict, message: discord.Message, text: str) -> str | None:
    """Process a valid word message. Returns the reaction to add, if any."""
    if not game["prompt"] or game["prompt"].lower() not in text:
        return None
    if game["mode"] != "bomb":
        if message.author.id not in game["players"]:
            return None
        if text in game["banned"]:
            return "🟡"
        game["banned"].add(text)
        game["round_answers"].setdefault(message.author.id, []).append((text, time.time()))
        inklets = round(DEFAULT_SECONDS * 10 / game["seconds"])
        game["inklets"][message.author.id] = game["inklets"].get(message.author.id, 0) + inklets
        game["answers"][message.author.id] = game["answers"].get(message.author.id, 0) + 1
        return "✅"
    if message.author.id == game["current_player"] and text not in game["banned"] and not game["correct"]:
        game["correct"] = True
        game["banned"].add(text)
        inklets = round(DEFAULT_SECONDS * 10 / game["seconds"]) * 2
        game["inklets"][message.author.id] = game["inklets"].get(message.author.id, 0) + inklets
        game["answers"][message.author.id] = game["answers"].get(message.author.id, 0) + 1
        return "✅"
    if text in game["banned"]:
        return "🟡"
    return "☑️"


async def run_game(game: dict) -> None:
    ok = False
    try:
        await asyncio.wait_for(_run_game(game), timeout=GAME_TIMEOUT)
        ok = True
    except TimeoutError:
        try:
            await game["channel"].send("Game expired after 40 minutes. Ending it here!")
        except discord.HTTPException:
            pass
    finally:
        if not ok:
            await game["channel"].send("Bot restart, game ended. Sorry!")
        await set_channel_lock(game, True)


async def _run_game(game: dict) -> None:
    await collect_players(game)
    await play_game(game)


async def collect_players(game: dict) -> None:
    async def collect(interaction: discord.Interaction):
        if not game["collecting"]:
            await interaction.response.send_message("Game is already in progress!", ephemeral=True)
            return
        if interaction.user.id not in game["players"]:
            game["players"][interaction.user.id] = game["lives"]
            await interaction.response.send_message("You joined the game!", ephemeral=True)
        else:
            del game["players"][interaction.user.id]
            await interaction.response.send_message("You left the game!", ephemeral=True)

    view = discord.ui.View(timeout=GAME_COOLDOWN)
    button = discord.ui.Button(label="Join", style=discord.ButtonStyle.blurple)
    button.callback = collect
    view.add_item(button)
    wait_time = 60
    ping = ""
    if game["signed_up"]:
        ping = " ".join(f"<@{i}>" for i in game["signed_up"]) + "\n"
    mode = game["mode"]
    if mode == "bomb":
        settings = f"Settings: {game['lives']} lives, {game['seconds']} seconds"
        legend = "✅ Correct\n☑️ Correct, not your turn\n🟡 Already used"
    else:
        settings = f"Settings: {POINT_ROUNDS} rounds, {game['seconds']} seconds per round"
        legend = "✅ Correct\n🟡 Already used this round"
    await game["channel"].send(
        f"{ping}{game['msg']}\n**Mode: {MODES[mode]}**\n{MODE_RULES[mode]}\n\n"
        f"Click the button to join! The game will start in {wait_time} seconds.\n"
        f"{settings}\n{VOTE_AD}\n\n{legend}",
        view=view,
    )
    await asyncio.sleep(wait_time)
    game["collecting"] = False

    await game["channel"].send(f"Game starting! {len(game['players'])} players joined...")
    await set_channel_lock(game, False)
    await asyncio.sleep(3)

    if len(game["players"]) == 1:
        await game["channel"].send("Only one player reacted. Starting a singleplayer game...")
        await asyncio.sleep(3)
        game["singleplayer"] = True


async def play_game(game: dict) -> None:
    if not game["players"]:
        ch = await Channel.get_or_none(channel_id=game["channel"].id)
        if ch:
            await game["channel"].send("Not enough players to play.", view=make_signup_view(ch))
        else:
            await game["channel"].send("Not enough players to play.")
        return

    if game["mode"] != "bomb":
        for _ in range(POINT_ROUNDS):
            game["rounds"] += 1
            await play_point_round(game)
            if game["rounds"] < POINT_ROUNDS:
                await post_point_round(game)
        game["winner_found"] = True
        await send_end_leaderboard(game)
        return

    while not game["winner_found"]:
        game["rounds"] += 1
        await play_round(game)
        if not game["winner_found"]:
            await post_round(game)

    await send_end_leaderboard(game)


async def play_point_round(game: dict) -> None:
    game["banned"] = set()
    game["round_answers"] = {}
    game["prompt"] = pick_prompt(game)
    game["round_start"] = time.time()
    await game["channel"].send(f"**Round {game['rounds']}/{POINT_ROUNDS}**\nType a word containing: **{game['prompt'].upper()}**")
    await asyncio.sleep(game["seconds"])
    game["prompt"] = ""

    mode = game["mode"]

    def score(item: tuple[int, list]) -> tuple:
        words = item[1]
        if mode == "longest":
            return (max(len(w) for w, _ in words),)
        if mode == "most":
            return (len(words),)
        return (-min(t for _, t in words),)  # fastest: earliest answer

    ranked = sorted(game["round_answers"].items(), key=score, reverse=True)
    results = []
    prev_key = None
    prev_points = 0
    for rank, (uid, words) in enumerate(ranked):
        key = score((uid, words))
        if key == prev_key:
            points = prev_points
        else:
            points = 3 if rank == 0 else 2 if rank == 1 else 1
        prev_key = key
        prev_points = points
        game["points"][uid] = game["points"].get(uid, 0) + points
        if mode == "longest":
            detail = f"longest: {max(words, key=lambda x: len(x[0]))[0]} ({key[0]} letters)"
        elif mode == "most":
            detail = f"{key[0]} words"
        else:
            detail = "answered"
        results.append(f"+{points} pts - <@{uid}> ({detail})")

    if results:
        await game["channel"].send("**Round results**\n" + "\n".join(results))
    else:
        await game["channel"].send("Nobody answered this round!")
    for uid in game["round_answers"]:
        game["answered_rounds"].setdefault(uid, set()).add(game["rounds"])
    await asyncio.sleep(2)


async def post_point_round(game: dict) -> None:
    sorted_players = sorted(game["points"].items(), key=lambda item: item[1], reverse=True)
    leaderboard = ""
    for player, points in sorted_players:
        user = await bot.fetch_user(player)
        leaderboard += f"{points} - {user.name}\n"
    await game["channel"].send(f"**Round {game['rounds']}**\n```\nCurrent points:\n{leaderboard}```")
    await asyncio.sleep(2)


async def play_round(game: dict) -> None:
    shuffled = list(game["players"].items())
    random.shuffle(shuffled)
    game["players"] = dict(shuffled)

    for user, lives in game["players"].items():
        if lives == 0 or game["winner_found"]:
            continue

        game["current_player"] = user
        game["correct"] = False
        game["prompt"] = pick_prompt(game)
        game["turn_start"] = time.time()
        await game["channel"].send(f"<@{user}>, type a word containing: **{game['prompt'].upper()}**")
        await asyncio.sleep(game["seconds"])
        game["current_player"] = 0

        if not game["correct"]:
            lives -= 1
            game["players"][user] = lives
            await game["channel"].send(f"Time's up! -1 HP ({lives} remaining)")
            if lives == 0:
                await game["channel"].send(f"<@{user}> is eliminated!")
                game["elimination"].append(user)
                if game["singleplayer"] or sum(1 for l in game["players"].values() if l != 0) <= 1:
                    game["winner_found"] = True
                    break

        await asyncio.sleep(2)


async def post_round(game: dict) -> None:
    if not game["singleplayer"]:
        leaderboard = ""
        sorted_players = sorted(game["players"].items(), key=lambda item: item[1], reverse=True)
        for player, lives in sorted_players:
            user = await bot.fetch_user(player)
            leaderboard += f"{lives} - {user.name}\n"
        await game["channel"].send(f"**Round {game['rounds']}**\n```\nCurrent lives remaining:\n{leaderboard}```")
        await asyncio.sleep(2)

    if game["rounds"] >= 10:
        game["seconds"] -= 0.5
        await game["channel"].send(f"**SUDDEN DEATH**\nTime to answer got decreased by 0.5 seconds to **{game['seconds']}**!")
        await asyncio.sleep(3)


def rank_players(game: dict) -> tuple[list[int], int | None, str]:
    """Return (ranked player ids, winner id, header line) for the game's mode."""
    if game["mode"] == "bomb":
        alive = [u for u, l in game["players"].items() if l != 0]
        if alive and alive[-1] not in game["elimination"]:
            game["elimination"].append(alive[-1])
        eliminated = [u for u in game["elimination"] if u in game["players"]]
        ranked = list(reversed(eliminated))
        winner = alive[-1] if alive else None
        header = f"The game lasted {game['rounds']} rounds."
    else:
        ranked = sorted(game["players"], key=lambda u: game["points"].get(u, 0), reverse=True)
        winner = ranked[0] if ranked else None
        header = f"**{MODES[game['mode']]}** finished after {game['rounds']} rounds!"
    return ranked, winner, header


def format_leaderboard(game: dict, ranked: list[int], winner: int | None, doubled: bool, totals: dict[int, int], voted: set[int]) -> str:
    lines = []
    for rank, uid in enumerate(ranked, start=1):
        earned = inklets_earned(game, uid, winner, doubled, uid in voted)
        answers = game["answers"].get(uid, 0)
        total = f" ({totals[uid]:,} total)" if uid in totals else ""
        boost = ""
        if uid in voted:
            boost += " x1.2 vote bonus!"
        if uid == winner and doubled:
            boost += " x2 winner bonus!"
        if game["mode"] == "bomb":
            lines.append(f"{rank}. <@{uid}> - +{earned} inklets!{boost}{total}, {answers} correct")
        else:
            points = game["points"].get(uid, 0)
            lines.append(f"{rank}. <@{uid}> - +{earned} inklets!{boost}{total}, {points} points, {answers} correct")
    return "\n".join(lines)


def inklets_earned(game: dict, uid: int, winner: int | None, doubled: bool, voted: bool) -> int:
    """Final inklets a player takes home from a game, with all bonuses applied."""
    earned = game["inklets"].get(uid, 0)
    if doubled and uid == winner:
        earned *= 2
    if voted:
        earned = round(earned * VOTE_MULTIPLIER)
    return earned


async def get_voted_players(game: dict) -> set[int]:
    """Players who voted within the last 12 hours."""
    cutoff = time.time() - VOTE_DURATION
    voted = set()
    for uid in game["players"]:
        user = await User.get_or_none(user_id=uid)
        if user and user.last_vote_time and user.last_vote_time > cutoff:
            voted.add(uid)
    return voted


async def record_stats(game: dict, guild_id: int, winner: int | None, doubled: bool, voted: set[int]) -> dict[int, int]:
    """Persist per-player stats and earned inklets. Returns each player's total inklets."""
    totals: dict[int, int] = {}
    if not guild_id:
        return totals

    for uid in game["players"]:
        profile = await Profile.get_or_create(user_id=uid, guild_id=guild_id)
        profile["games"] += 1
        if game["answers"].get(uid, 0):
            profile["answers"] += game["answers"].get(uid, 0)
        earned = inklets_earned(game, uid, winner, doubled, uid in voted)
        if earned:
            profile["inklets"] += earned
        if winner is not None and doubled and uid == winner:
            profile["wins"] += 1
        await profile.save()
        totals[uid] = profile["inklets"]
    return totals


async def award(game: dict, uid: int, key: str) -> int | None:
    """Grant an achievement to a player, sending an embed and +100 inklets.
    Returns the player's new inklets total, or None if already earned."""
    if (uid, key) in game["achievements"]:
        return None
    game["achievements"].add((uid, key))
    channel = game["channel"]
    guild_id = channel.guild.id if channel.guild else None
    if not guild_id:
        return None
    profile = await Profile.get_or_create(user_id=uid, guild_id=guild_id)
    earned = json.loads(profile["achievements"])
    if key in earned:
        return None
    profile["achievements"] = json.dumps(earned + [key])
    profile["inklets"] += ACHIEVEMENT_REWARD
    await profile.save()
    emoji, name, desc = ACHIEVEMENTS[key]
    embed = discord.Embed(
        title=f"{emoji} Achievement unlocked: {name}!",
        description=f"{desc}\n\n**+{ACHIEVEMENT_REWARD} inklets** for <@{uid}>",
        color=discord.Color.gold(),
    )
    await channel.send(embed=embed)
    return profile["inklets"]


async def check_word_achievements(game: dict, message: discord.Message, reaction: str, word: str) -> None:
    """Check the achievements that can trigger on a single valid word."""
    uid = message.author.id
    mode = game["mode"]
    if mode == "bomb":
        if reaction == "✅":
            elapsed = time.time() - game.get("turn_start", 0.0)
            if 0 < elapsed <= game["seconds"]:
                if game["seconds"] - elapsed < 0.5:
                    await award(game, uid, "phew")
                if elapsed < 2:
                    await award(game, uid, "speedy")
            if game["seconds"] <= 3:
                await award(game, uid, "clutch")
            if len(word) == 3:
                await award(game, uid, "short")
        elif reaction == "☑️" and not game["correct"] and game["current_player"] and uid != game["current_player"]:
            await award(game, uid, "backseater")
        return

    entries = game["round_answers"].get(uid)
    if not entries:
        return
    elapsed = entries[-1][1] - game.get("round_start", 0.0)
    if 0 < elapsed < 2:
        await award(game, uid, "speedy")
    if len(word) == 3:
        await award(game, uid, "short")
    if mode == "longest" and len(word) >= 15:
        await award(game, uid, "longfellow")
    if mode == "most" and len(entries) >= 10:
        await award(game, uid, "spammer")


async def check_end_achievements(game: dict, guild_id: int, winner: int | None, totals: dict[int, int]) -> None:
    """Check the achievements that can only be decided at the end of a game."""
    candidates: list[tuple[int, str]] = []
    if game["mode"] == "bomb":
        if winner is not None and game["players"].get(winner) == 3:
            candidates.append((winner, "hitless"))
    else:
        if winner is not None and game["points"].get(winner, 0) >= 25:
            candidates.append((winner, "pro"))
        for uid in game["players"]:
            if len(game.get("answered_rounds", {}).get(uid, ())) >= POINT_ROUNDS and game["points"].get(uid, 0) <= 10:
                candidates.append((uid, "noob"))

    profiles: dict[int, Profile] = {}
    for uid in game["players"]:
        profile = await Profile.get_or_create(user_id=uid, guild_id=guild_id)
        profiles[uid] = profile
        if profile["games"] >= 25:
            candidates.append((uid, "veteran"))
        if uid == winner and profile["wins"] >= 10:
            candidates.append((uid, "champion"))

    for uid, key in candidates:
        total = await award(game, uid, key)
        if total is not None:
            totals[uid] = total


def make_signup_view(ch) -> discord.ui.View:
    view = discord.ui.View(timeout=GAME_COOLDOWN)
    button = discord.ui.Button(label="Sign up for next game", style=discord.ButtonStyle.green)

    async def signup(interaction: discord.Interaction) -> None:
        if interaction.user.id in ch.signed_up:
            ch.signed_up = [i for i in ch.signed_up if i != interaction.user.id]
            await ch.save()
            await interaction.response.send_message("You will no longer be pinged for the next game.", ephemeral=True)
        else:
            ch.signed_up = ch.signed_up + [interaction.user.id]
            await ch.save()
            await interaction.response.send_message("You will be pinged when the next game starts!", ephemeral=True)

    button.callback = signup
    view.add_item(button)
    return view


async def send_end_leaderboard(game: dict) -> None:
    channel = game["channel"]
    guild_id = channel.guild.id

    ranked, winner, header = rank_players(game)
    doubled = winner is not None and not game["singleplayer"] and len(game["players"]) >= 3

    voted = await get_voted_players(game)
    totals = await record_stats(game, guild_id, winner, doubled, voted)
    await check_end_achievements(game, guild_id, winner, totals)

    text = f"{header}\n{VOTE_AD}\n\n**Leaderboard**\n" + format_leaderboard(game, ranked, winner, doubled, totals, voted)

    ch = await Channel.get_or_none(channel_id=channel.id)
    if ch:
        await channel.send(text, view=make_signup_view(ch))
    else:
        await channel.send(text)


async def set_channel_lock(game: dict, locked: bool) -> None:
    channel = game["channel"]
    if not game["lock"] or not isinstance(channel, discord.TextChannel):
        return
    overwrite = channel.overwrites_for(channel.guild.default_role)
    overwrite.send_messages = False if locked else None
    await channel.set_permissions(channel.guild.default_role, overwrite=overwrite)


async def start_game(
    channel: discord.TextChannel | discord.Thread,
    lives: int,
    seconds: float,
    lock: bool = False,
    msg: str = "",
    signed_up: list[int] | None = None,
    mode: str | None = None,
) -> bool:
    """Start a game in the channel. Returns False if one is already running."""
    assert isinstance(channel, (discord.TextChannel, discord.Thread))
    if channel.id in bot.games:  # pyright: ignore
        return False
    if mode is None or mode not in MODES:
        mode = random.choice(list(MODES))
    if mode != "bomb":
        seconds *= 2
    game = new_game(channel, lives, seconds, lock, msg, mode)
    game["signed_up"] = signed_up or []
    bot.games[channel.id] = game  # pyright: ignore
    try:
        await run_game(game)
    finally:
        bot.games.pop(channel.id, None)  # pyright: ignore
    return True


@bot.event
async def on_ready():
    global _ready_debounce
    if _ready_debounce:
        return
    _ready_debounce = True
    print(f"Logged in as {bot.user}")


@bot.event
async def on_message(message: discord.Message):
    global _presence_updated
    now = time.time()
    if _presence_updated + 300 < now:
        _presence_updated = now
        await bot.change_presence(activity=discord.CustomActivity(name=f"Playing w/bombs in {len(bot.guilds):,} servers"))
        if os.getenv("TOPGG_TOKEN"):
            async with aiohttp.ClientSession() as session:
                await session.post(
                    "https://top.gg/api/v1/projects/@me/metrics",
                    headers={"Authorization": f"Bearer {os.getenv('TOPGG_TOKEN')}"},
                    json={"server_count": len(bot.guilds)},
                )

    text = message.content
    game = bot.games.get(message.channel.id)  # pyright: ignore
    if game and text.lower() in WORDS:
        reaction = handle_word(game, message, text.lower())
        if reaction:
            await message.add_reaction(reaction)
            await check_word_achievements(game, message, reaction, text.lower())

    if message.author.id != 553093932012011520:
        return
    if text.lower().startswith("wb!sync"):
        await bot.tree.sync()
        await message.reply("Synced!")
    if text.lower().startswith("wb!restart"):
        await message.reply("Restarting...")
        await bot.word_bomb_reload_hook("db" in text)  # pyright: ignore
    if text.lower().startswith("wb!print"):
        # just a simple one-line with no async (e.g. 2+3)
        try:
            await message.reply(eval(text.removeprefix("wb!print ")))
        except Exception:
            try:
                await message.reply(traceback.format_exc())
            except Exception:
                pass
    if text.lower().startswith("wb!eval"):
        # complex eval, multi-line + async support
        silly_billy = text.removeprefix("wb!eval ")

        spaced = ""
        for i in silly_billy.split("\n"):
            spaced += "  " + i + "\n"

        code = f"""async def go(message, bot):
 try:
{spaced}
 except Exception:
  await message.reply(traceback.format_exc())
bot.loop.create_task(go(message, bot))
        """

        exec(code)  # noqa: S102


async def scheduler() -> None:
    """Start due games on 5-minute wall-clock boundaries.

    Each channel's next due boundary is tracked explicitly, so a missed or late
    tick no longer skips a game: it fires on the next tick instead (catch-up),
    and a channel busy with another game is postponed rather than dropped.
    """
    async with _scheduler_lock:
        now_ts = time.time()

        async for channel in Channel.all():
            if not channel.enabled:
                continue
            interval = channel.schedule_interval
            due = _next_due.get(channel.channel_id)
            if due is None:
                # Seed from the Unix epoch so the phase survives restarts: an
                # 1,800-second interval consistently runs at :00 and :30.
                due = (int(now_ts // interval) + 1) * interval
                _next_due[channel.channel_id] = due
                continue
            if now_ts < due:
                continue
            # Advance past every boundary we missed, but only fire once so a
            # long stall can't trigger a burst of back-to-back games.
            while due <= now_ts:
                due += interval
            _next_due[channel.channel_id] = due
            try:
                target = await bot.fetch_channel(channel.channel_id)
                if not isinstance(target, (discord.TextChannel, discord.Thread)):
                    print(f"Removing scheduled channel {channel.channel_id}: it is no longer a text channel")
                    _next_due.pop(channel.channel_id, None)
                    await channel.delete()
                    continue

                if target.id in bot.games:  # pyright: ignore
                    # A game is already running here (manual /play or an
                    # overrunning game). Retry on the next tick and keep the
                    # signups so they aren't lost.
                    print(f"Postponing scheduled game in channel {channel.channel_id}: a game is already running")
                    _next_due[channel.channel_id] = (int(now_ts) // 300 + 1) * 300
                    continue

                signed_up = list(channel.signed_up)
                channel.signed_up = []
                await channel.save()
                task = bot.loop.create_task(
                    start_game(target, DEFAULT_LIVES, channel.seconds, channel.do_lock, channel.msg, signed_up),
                    name=f"scheduled-game-{channel.channel_id}",
                )
                task.add_done_callback(log_scheduled_game_error)
            except discord.NotFound:
                # The Discord channel was deleted, so this schedule can never run.
                print(f"Removing scheduled channel {channel.channel_id}: channel no longer exists")
                _next_due.pop(channel.channel_id, None)
                await channel.delete()
            except Exception:
                # A bad/inaccessible channel must not prevent every other schedule
                # from being considered on this tick. Keep it for a later retry.
                print(f"Failed to schedule game in channel {channel.channel_id}:")
                traceback.print_exc()


def log_scheduled_game_error(task: asyncio.Task) -> None:
    """Log exceptions from fire-and-forget scheduled game tasks."""
    if not task.cancelled() and task.exception():
        print("Scheduled game task failed:")
        traceback.print_exception(task.exception())


async def scheduler_loop() -> None:
    """Run the scheduler immediately, then at every five-minute boundary."""
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            await scheduler()
        except Exception:
            print("Scheduled-game pass failed:")
            traceback.print_exc()

        delay = 300 - (time.time() % 300)
        await asyncio.sleep(delay)


@bot.tree.command(description="Schedule a recurring game of bomb party in this channel! (requires Manage Channels)")
@discord.app_commands.default_permissions(manage_channels=True)
@discord.app_commands.describe(
    seconds="Amount of seconds between each round (default: 8)",
    interval="Amount of seconds between each game (default: 3600)",
    lock="Whether to lock the channel when a game is not happening (default: False)",
    msg="A custom message for the game start. Use for pings etc (default: None)",
)
async def schedule(interaction: discord.Interaction, seconds: int | None, interval: int | None, lock: bool | None, msg: str | None):
    if not interaction.channel or not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message("This command can only be used in a text channel", ephemeral=True)
        return

    ch = await Channel.get_or_create(channel_id=interaction.channel.id)
    if interval is not None:
        if interval % 300 != 0:
            await interaction.response.send_message("Interval must be a multiple of 300 seconds (5 minutes).", ephemeral=True)
            return
        if interval < 600:
            await interaction.response.send_message("Interval must be at least 10 minutes (600 seconds).", ephemeral=True)
            return
        ch.schedule_interval = interval
        # Re-anchor the phase so the new interval takes effect from the next
        # boundary instead of waiting out the old schedule.
        _next_due.pop(ch.channel_id, None)
    if seconds is not None:
        ch.seconds = seconds
    if lock is not None:
        ch.do_lock = lock
    if msg is not None:
        ch.msg = msg
    await ch.save()
    await interaction.response.send_message(f"Channel added! A game with those settings will happen every {interval} seconds.")


@bot.tree.command(description="Remove a scheduled game of bomb party in this channel (requires Manage Channels)")
@discord.app_commands.default_permissions(manage_channels=True)
async def unschedule(interaction: discord.Interaction):
    if not interaction.channel or isinstance(interaction.channel, (discord.ForumChannel, discord.CategoryChannel)):
        await interaction.response.send_message("This command can only be used in a text channel", ephemeral=True)
        return
    channel = await Channel.get_or_none(channel_id=interaction.channel.id)
    if channel:
        _next_due.pop(channel.channel_id, None)
        await channel.delete()
        await interaction.response.send_message("Channel removed!")
    else:
        await interaction.response.send_message("No scheduled game found in this channel.", ephemeral=True)


LEADERBOARD_CATEGORIES = {
    "inklets": "Inklets",
    "games": "Games",
    "wins": "Wins",
    "answers": "Answers",
}


async def build_leaderboard_embed(guild_id: int, category: str) -> discord.Embed:
    rows = await Profile.collect_limit(
        ["user_id", category],
        f'"guild_id" = $1 AND "{category}" > 0 ORDER BY "{category}" DESC LIMIT 15',
        guild_id,
    )
    unit = LEADERBOARD_CATEGORIES[category]
    lines = [f"{idx}. **{row[category]:,}** {unit}: <@{row.user_id}>" for idx, row in enumerate(rows, start=1)]
    embed = discord.Embed(title=f"{unit} Leaderboard", description="\n".join(lines) or "No data yet.", color=discord.Color.blurple())
    return embed


class LeaderboardView(discord.ui.View):
    def __init__(self, guild_id: int, category: str):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.category = category
        for cat, label in LEADERBOARD_CATEGORIES.items():
            button = discord.ui.Button(label=label, style=discord.ButtonStyle.green if cat == category else discord.ButtonStyle.blurple)
            button.callback = self.make_callback(cat)
            self.add_item(button)

    def make_callback(self, category: str):
        async def callback(interaction: discord.Interaction):
            self.category = category
            for item in self.children:
                if isinstance(item, discord.ui.Button):
                    item.style = discord.ButtonStyle.green if item.label == LEADERBOARD_CATEGORIES[category] else discord.ButtonStyle.blurple
            embed = await build_leaderboard_embed(self.guild_id, category)
            await interaction.response.edit_message(embed=embed, view=self)

        return callback


@bot.tree.command(description="View the server leaderboards!")
@discord.app_commands.describe(category="Which leaderboard to view (default: Inklets)")
@discord.app_commands.choices(category=[discord.app_commands.Choice(name=label, value=cat) for cat, label in LEADERBOARD_CATEGORIES.items()])
async def leaderboards(interaction: discord.Interaction, category: str | None):
    if not interaction.guild:
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    cat = category or "inklets"
    embed = await build_leaderboard_embed(interaction.guild.id, cat)
    view = LeaderboardView(interaction.guild.id, cat)
    await interaction.response.send_message(embed=embed, view=view)


@bot.tree.command(description="View privacy policy!")
async def privacy(interaction: discord.Interaction):
    await interaction.response.send_message("https://catbot.minkos.lol/pp", ephemeral=True)


@bot.tree.command(description="View the achievements you can earn!")
async def achievements(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return
    profile = await Profile.get_or_create(user_id=interaction.user.id, guild_id=interaction.guild.id)
    earned = set(json.loads(profile["achievements"]))
    embed = discord.Embed(
        title="Achievements",
        description=(f"You have earned **{len(earned)}/{len(ACHIEVEMENTS)}** achievements.\nEach one grants **+{ACHIEVEMENT_REWARD} inklets**!"),
        color=discord.Color.red(),
    )
    for key, (emoji, name, desc) in ACHIEVEMENTS.items():
        status = "✅" if key in earned else "❔"
        embed.add_field(name=f"{status} {emoji} {name}", value=desc, inline=True)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(description="Start a game of bomb party! (requires Manage Channels)")
@discord.app_commands.default_permissions(manage_channels=True)
@discord.app_commands.choices(mode=[discord.app_commands.Choice(name=label, value=key) for key, label in MODES.items()])
@discord.app_commands.describe(
    seconds="Amount of seconds between each round (default: 8)",
    mode="Which gamemode to play (default: random)",
)
async def play(interaction: discord.Interaction, seconds: int | None, mode: str | None):
    if not interaction.channel or not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message("This command can only be used in a text channel", ephemeral=True)
        return
    await interaction.response.send_message("Starting game...", ephemeral=True)
    if not await start_game(interaction.channel, DEFAULT_LIVES, seconds or DEFAULT_SECONDS, mode=mode):
        await interaction.followup.send("Game is already in progress!", ephemeral=True)


async def get_vote(request: web.Request) -> web.Response:
    signature = request.headers.get("x-topgg-signature", "")
    try:
        wh_verify = os.environ.get("WEBHOOK_VERIFY")
        assert isinstance(wh_verify, str)
        key = wh_verify.encode("utf-8")
        signature_parts = {i.split("=")[0]: i.split("=")[1] for i in signature.split(",")}
        raw_body = await request.read()
        body = f"{signature_parts['t']}.{raw_body.decode()}".encode()
        if hmac.new(key, body, hashlib.sha256).hexdigest() != signature_parts["v1"]:
            raise ValueError
    except Exception:
        return web.Response(text="bad", status=403)
    request_data = json.loads(raw_body)["data"]

    user = await User.get_or_create(user_id=int(request_data["user"]["platform_id"]))
    created_at = datetime.datetime.fromisoformat(request_data["created_at"]).timestamp()

    user.last_vote_time = created_at
    await user.save()

    try:
        person = await bot.fetch_user(user.user_id)
        await person.send("Thanks for voting! You get x1.2 inklets for the next 12 hours!")
    except Exception:
        pass

    return web.Response(text="ok", status=200)


async def setup(bot2: commands.AutoShardedBot) -> None:
    global bot, COMMAND_IDS, _scheduler_task, vote_server

    for command in bot.tree.walk_commands():
        # copy all the commands
        command.guild_only = True
        bot2.tree.add_command(command)

    # copy all the events
    bot2.on_message = on_message
    bot2.on_ready = on_ready  # type: ignore

    vote_server = None
    if os.environ.get("WEBHOOK_VERIFY"):
        app = web.Application()
        app.add_routes([web.post("/", get_vote)])
        vote_server = web.AppRunner(app)
        await vote_server.setup()
        site = web.TCPSite(vote_server, "0.0.0.0", 8066)
        await site.start()

    # finally replace the fake bot with the real one
    bot = bot2

    app_commands = await bot.tree.fetch_commands()
    COMMAND_IDS = {i.name: i.id for i in app_commands}
    _scheduler_task = asyncio.create_task(scheduler_loop(), name="scheduled-game-loop")

    if bot.is_ready() and not _ready_debounce:
        await on_ready()


async def teardown(bot: commands.AutoShardedBot) -> None:
    global _scheduler_task
    if _scheduler_task:
        _scheduler_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _scheduler_task
        _scheduler_task = None
    if vote_server:
        await vote_server.cleanup()
