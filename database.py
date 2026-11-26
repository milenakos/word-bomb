import os

import catpg


async def connect() -> None:
    await catpg.connect(user="wordbomb", password=os.environ["WORDBOMB_DB_PASS"], database="wordbomb", host=os.environ.get("WORDBOMB_DB_HOST", "localhost"), max_size=10)
    # migration for existing databases
    await catpg._get_pool().execute("ALTER TABLE \"profile\" ADD COLUMN IF NOT EXISTS achievements jsonb NOT NULL DEFAULT '[]'")


async def close() -> None:
    await catpg.close()


class Profile(catpg.Model):
    pass


class Channel(catpg.Model):
    _primary_key = "channel_id"


class User(catpg.Model):
    _primary_key = "user_id"
