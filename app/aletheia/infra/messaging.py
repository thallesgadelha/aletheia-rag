"""RabbitMQ access (ingestion jobs)."""

import aio_pika

from aletheia.core.config import Settings


async def check_rabbitmq(settings: Settings) -> None:
    connection = await aio_pika.connect(
        settings.rabbitmq_url.get_secret_value(),
        timeout=settings.readiness_timeout_seconds,
    )
    await connection.close()
