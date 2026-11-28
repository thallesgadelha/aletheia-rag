"""Redis access (cache, rate limiting)."""

from redis.asyncio import Redis

from aletheia.core.config import Settings


def create_redis(settings: Settings) -> "Redis":
    return Redis.from_url(settings.redis_url.get_secret_value())


async def check_redis(client: "Redis") -> None:
    if not await client.ping():
        raise RuntimeError("redis did not answer PING")
