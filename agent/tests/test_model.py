import pytest

from hpc_ops.mcp_tools import ToolSpec
from hpc_ops.messages import AssistantMessage, UserMessage
from hpc_ops.model import FakeModel, ModelClient


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_fake_model_returns_replies_in_order_and_records_requests() -> None:
    fake = FakeModel([AssistantMessage("first"), AssistantMessage("second")])
    model: ModelClient = fake  # FakeModel must satisfy the Protocol (checked by mypy)
    tool = ToolSpec("get_job_queue", "Queue.", {"type": "object"})

    first = await model.complete(system="s", messages=[UserMessage("a")], tools=[tool])
    second = await model.complete(system="s", messages=[UserMessage("b")], tools=[])

    assert [first.text, second.text] == ["first", "second"]
    assert [request.messages for request in fake.requests] == [
        (UserMessage("a"),),
        (UserMessage("b"),),
    ]
    assert fake.requests[0].tools == (tool,)


@pytest.mark.anyio
async def test_fake_model_fails_loudly_when_out_of_replies() -> None:
    model = FakeModel([])

    with pytest.raises(AssertionError, match="no scripted replies"):
        await model.complete(system="s", messages=[], tools=[])
