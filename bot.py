import asyncio
import importlib
import os

import discord
import winuvloop
from discord.ext import commands

import database

winuvloop.install()


bot = commands.AutoShardedBot(
    command_prefix="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    help_command=None,
    chunk_guilds_at_startup=False,
    allowed_contexts=discord.app_commands.AppCommandContext(guild=True, dm_channel=False, private_channel=False),
    intents=discord.Intents(message_content=True, messages=True, guilds=True),
    member_cache_flags=discord.MemberCacheFlags.none(),
)


@bot.event
async def setup_hook() -> None:
    await database.connect()
    await bot.load_extension("main")


async def reload(reload_db: bool) -> None:
    try:
        await bot.unload_extension("main")
    except commands.ExtensionNotLoaded:
        pass
    if reload_db:
        await database.close()
        importlib.reload(database)
        await database.connect()
    await bot.load_extension("main")


async def shutdown() -> None:
    await database.close()


bot.word_bomb_reload_hook = reload  # pyright: ignore
bot.games: dict[int, dict] = {}  # pyright: ignore


try:
    bot.run(os.environ["WORDBOMB_TOKEN"])
except KeyboardInterrupt:
    pass
finally:
    asyncio.run(shutdown())
