"""RabbitMQ: ingestion job queue.

Topology (declared idempotently by both publisher and worker), for queue name ``Q``
(``ALETHEIA_INGEST_QUEUE``, default ``aletheia.ingest``):

    Q              durable quorum queue, jobs as persistent JSON messages
      └─ rejected ──►  Q.dlx (fanout) ──► Q.dlq

A message that the worker cannot handle for an unexpected reason is rejected without requeue and
lands in the dead-letter queue for inspection and replay, instead of looping forever.
"""

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractQueue

from aletheia.core.config import Settings
from aletheia.ingestion.service import IngestJob


async def check_rabbitmq(settings: Settings) -> None:
    connection = await aio_pika.connect(
        settings.rabbitmq_url.get_secret_value(),
        timeout=settings.readiness_timeout_seconds,
    )
    await connection.close()


async def declare_ingest_topology(channel: AbstractChannel, queue: str) -> AbstractQueue:
    dlx = await channel.declare_exchange(f"{queue}.dlx", aio_pika.ExchangeType.FANOUT, durable=True)
    dlq = await channel.declare_queue(
        f"{queue}.dlq", durable=True, arguments={"x-queue-type": "quorum"}
    )
    await dlq.bind(dlx)
    return await channel.declare_queue(
        queue,
        durable=True,
        arguments={"x-queue-type": "quorum", "x-dead-letter-exchange": f"{queue}.dlx"},
    )


async def publish_ingest_job(channel: AbstractChannel, queue: str, job: IngestJob) -> None:
    await channel.default_exchange.publish(
        aio_pika.Message(
            body=job.model_dump_json().encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=f"{job.document_id}:{job.content_hash}",
        ),
        routing_key=queue,
    )
