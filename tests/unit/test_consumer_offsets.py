"""A crash midway through a multi-partition poll must leave unfinished work replayable."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

import pytest
from aiokafka import TopicPartition

from resana_core.kit.bus import Consumer


@pytest.mark.anyio
@pytest.mark.parametrize("interrupted", [False, True])
async def test_commit_only_finished_partitions(interrupted: bool) -> None:
    first = TopicPartition("core.calendar", 0)
    second = TopicPartition("core.calendar", 1)
    empty = TopicPartition("core.calendar", 2)
    broker = AsyncMock()
    broker.getmany.return_value = {
        empty: [],
        first: [SimpleNamespace(offset=n, key=None, value=b"event") for n in (7, 11)],
        second: [SimpleNamespace(offset=36, key=None, value=b"next")],
    }
    with patch("resana_core.kit.bus.AIOKafkaConsumer", return_value=broker):
        consumer = Consumer(
            bootstrap="unused", group_id="calendar", topics=[first.topic], handler=AsyncMock()
        )

    async def dispatch(topic: str, payload: bytes, key: bytes | None) -> None:
        if payload == b"next":
            consumer.stop()
            if interrupted:
                raise ConnectionError

    with patch.object(consumer, "_dispatch", side_effect=dispatch) as handler:
        if interrupted:
            with pytest.raises(ConnectionError):
                await consumer.run()
        else:
            await consumer.run()
        assert handler.await_count == 3

    expected = [call({first: 12})]
    if not interrupted:
        expected.append(call({second: 37}))
    assert broker.commit.await_args_list == expected
    broker.stop.assert_awaited_once()
