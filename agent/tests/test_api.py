import json
import time
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from hpc_ops import __version__
from hpc_ops.agent import SYSTEM_PROMPT
from hpc_ops.api import create_app
from hpc_ops.messages import AssistantMessage, ToolCall, ToolResultsMessage, Usage
from hpc_ops.model import FakeModel, ModelClient
from hpc_ops.run_record import RunSettings, current_provenance
from hpc_ops.runs import JsonlRunStore
from hpc_ops.service import AskConfig
from hpc_ops.subagents import MULTI_AGENT_PROMPTS

# The one cluster the server serves when started with -backend fake -scenario default.
CLUSTER = {"cluster": "scenario-default"}

SETTINGS = RunSettings(model="fake", effort="high", max_turns=10)


def _config(server: Path, record: Path | None) -> AskConfig:
    return AskConfig(
        server=str(server),
        server_args=("-backend", "fake", "-scenario", "default"),
        settings=SETTINGS,
        store=None if record is None else JsonlRunStore(record),
    )


def _fleet_config(server: Path, clusters_file: Path, record: Path | None = None) -> AskConfig:
    return AskConfig(
        server=str(server),
        server_args=("-clusters", str(clusters_file)),
        settings=SETTINGS,
        store=None if record is None else JsonlRunStore(record),
    )


def _events(response: httpx2.Response) -> list[tuple[str, Any]]:
    """Parse an SSE body into (event, data) pairs, skipping keep-alive comments."""
    events = []
    for block in response.text.strip().split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if not line.startswith(":")
        )
        if fields:
            events.append((fields["event"], json.loads(fields["data"])))
    return events


def test_health_says_only_that_the_api_is_up(tmp_path: Path) -> None:
    client = TestClient(create_app(_config(tmp_path / "unused", None)))

    assert client.get("/api/health").json() == {"status": "ok", "version": __version__}


def test_settings_reports_what_the_api_runs_with(tmp_path: Path) -> None:
    client = TestClient(create_app(_config(tmp_path / "unused", None)))

    response = client.get("/api/settings")

    assert response.status_code == 200
    assert response.json()["auth"] == "off"
    assert response.json()["backend"] == "fake"
    assert response.json()["scenario"] == "default"
    assert response.json()["promptCache"] is True
    assert response.json()["maxTurns"] == 10
    assert response.json()["recording"] is False
    assert response.json()["sweepIntervalSeconds"] is None
    assert response.json()["promptSha256"] == {
        "single": current_provenance(SYSTEM_PROMPT).prompt_sha256,
        "multi": current_provenance(MULTI_AGENT_PROMPTS).prompt_sha256,
    }
    assert response.json()["agentCommit"] == current_provenance(SYSTEM_PROMPT).commit


def test_ask_streams_run_tool_and_answer_events_and_records_the_run(
    server_binary: Path, tmp_path: Path
) -> None:
    call = ToolCall("call_1", "get_job_queue", CLUSTER)
    replies = [
        AssistantMessage("", (call,), "tool_use", Usage(100, 20)),
        AssistantMessage("rl-sweep-1 waits on quota.", usage=Usage(200, 40)),
    ]
    record = tmp_path / "runs.jsonl"
    app = create_app(_config(server_binary, record), model_factory=lambda: FakeModel(replies))

    response = TestClient(app).post("/api/ask", json={"question": "Why?"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _events(response)
    assert [name for name, _ in events] == ["run", "tool_start", "tool", "answer"]
    run, start, tool, answer = (data for _, data in events)
    assert run["mode"] == "single"
    assert start == {
        "id": "call_1",
        "agent": "hpc-ops",
        "name": "get_job_queue",
        "arguments": CLUSTER,
    }
    assert tool == {
        "id": "call_1",
        "agent": "hpc-ops",
        "name": "get_job_queue",
        "arguments": CLUSTER,
        "isError": False,
    }
    assert answer["answer"] == "rl-sweep-1 waits on quota."
    assert answer["outcome"] == "answered"
    assert answer["usage"] == {"inputTokens": 300, "outputTokens": 60}
    assert answer["runId"] == run["runId"]
    assert json.loads(record.read_text(encoding="utf-8"))["runId"] == run["runId"]


def test_recorded_runs_are_listed_and_read_back(server_binary: Path, tmp_path: Path) -> None:
    call = ToolCall("call_1", "get_job_queue", CLUSTER)
    replies = [
        AssistantMessage("", (call,), "tool_use", Usage(100, 20)),
        AssistantMessage("rl-sweep-1 waits on quota.", usage=Usage(200, 40)),
    ]
    app = create_app(
        _config(server_binary, tmp_path / "runs.jsonl"), model_factory=lambda: FakeModel(replies)
    )
    client = TestClient(app)
    run_id = _events(client.post("/api/ask", json={"question": "Why?"}))[0][1]["runId"]

    listed = client.get("/api/runs").json()
    assert listed["next"] is None
    assert [(r["runId"], r["question"], r["toolCalls"]) for r in listed["runs"]] == [
        (run_id, "Why?", 1)
    ]

    run = client.get(f"/api/runs/{run_id}").json()
    assert run["answer"] == "rl-sweep-1 waits on quota."
    assert run["clusters"] is None
    [tool] = run["tools"]
    assert (tool["agent"], tool["name"], tool["isError"]) == ("hpc-ops", "get_job_queue", False)
    assert json.loads(tool["output"])["cluster"] == "scenario-default"

    assert client.get("/api/runs/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get("/api/runs/not-a-run-id").status_code == 422
    assert client.get("/api/runs", params={"limit": 0}).status_code == 422


def test_mine_and_erase_need_sign_in(tmp_path: Path) -> None:
    client = TestClient(create_app(_config(tmp_path / "unused", tmp_path / "runs.jsonl")))

    assert client.get("/api/runs?mine=true").status_code == 400
    assert client.delete("/api/runs/mine?confirm=erase").status_code == 400


def test_runs_are_404_when_recording_is_off(tmp_path: Path) -> None:
    client = TestClient(create_app(_config(tmp_path / "unused", None)))
    assert client.get("/api/runs").status_code == 404


def test_ask_in_multi_mode_names_the_subagent_on_tool_events(server_binary: Path) -> None:
    delegate = ToolCall("call_1", "ask_workload_and_cost", {"question": "Why?"})
    queue = ToolCall("call_2", "get_job_queue", CLUSTER)
    replies = [
        AssistantMessage("", (delegate,), "tool_use", Usage(100, 20)),
        AssistantMessage("", (queue,), "tool_use", Usage(50, 10)),
        AssistantMessage("gpu-training quota is full.", usage=Usage(60, 10)),
        AssistantMessage("rl-sweep-1 waits on quota.", usage=Usage(200, 40)),
    ]
    app = create_app(_config(server_binary, None), model_factory=lambda: FakeModel(replies))

    response = TestClient(app).post("/api/ask", json={"question": "Why?", "mode": "multi"})

    events = _events(response)
    tools = [(name, data["agent"], data["name"]) for name, data in events if "tool" in name]
    assert tools == [
        ("tool_start", "orchestrator", "ask_workload_and_cost"),
        ("tool_start", "workload-and-cost", "get_job_queue"),
        ("tool", "workload-and-cost", "get_job_queue"),
        ("tool", "orchestrator", "ask_workload_and_cost"),
    ]
    assert events[-1][1]["recorded"] is False


def test_a_model_error_ends_the_stream_with_an_error_event(server_binary: Path) -> None:
    class FailingModel(FakeModel):
        async def complete(self, **kwargs: Any) -> AssistantMessage:
            request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
            raise anthropic.APIConnectionError(request=request)

    def make() -> ModelClient:
        return FailingModel([])

    app = create_app(_config(server_binary, None), model_factory=make)

    events = _events(TestClient(app).post("/api/ask", json={"question": "Why?"}))

    assert [name for name, _ in events] == ["run", "error"]
    assert events[1][1]["message"].startswith("model call failed")


def test_a_missing_server_binary_ends_the_stream_with_an_error_event(tmp_path: Path) -> None:
    app = create_app(_config(tmp_path / "missing", None), model_factory=lambda: FakeModel([]))

    events = _events(TestClient(app).post("/api/ask", json={"question": "Why?"}))

    assert [name for name, _ in events] == ["run", "error"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"question": ""},
        {"question": "x" * 4001},
        {"question": "q", "mode": "both"},
        {"question": "q", "clusters": []},
        {"question": "q", "clusters": ["Not_A_Name"]},
        {"question": "q", "clusters": ["lab-west", "lab-west"]},
    ],
)
def test_ask_rejects_invalid_requests(tmp_path: Path, body: dict[str, Any]) -> None:
    client = TestClient(create_app(_config(tmp_path / "unused", None)))

    assert client.post("/api/ask", json=body).status_code == 422


def test_clusters_lists_what_the_server_serves(server_binary: Path, clusters_file: Path) -> None:
    client = TestClient(create_app(_fleet_config(server_binary, clusters_file)))

    response = client.get("/api/clusters")

    assert response.status_code == 200
    names = [cluster["name"] for cluster in response.json()["clusters"]]
    assert names == ["scenario-default", "lab-west"]


def test_clusters_is_unavailable_when_the_server_cannot_start(
    server_binary: Path, tmp_path: Path
) -> None:
    # The server exits at once because the clusters file does not exist.
    config = _fleet_config(server_binary, tmp_path / "missing.yaml")
    client = TestClient(create_app(config))

    assert client.get("/api/clusters").status_code == 503


def test_ask_rejects_an_unknown_cluster_before_streaming(
    server_binary: Path, clusters_file: Path
) -> None:
    app = create_app(
        _fleet_config(server_binary, clusters_file), model_factory=lambda: FakeModel([])
    )

    response = TestClient(app).post("/api/ask", json={"question": "q", "clusters": ["lab-east"]})

    assert response.status_code == 422
    assert response.json()["detail"] == "unknown clusters: lab-east"


def test_ask_scoped_to_one_cluster_sees_only_that_cluster(
    server_binary: Path, clusters_file: Path, tmp_path: Path
) -> None:
    replies = [
        AssistantMessage(
            "",
            (
                ToolCall("call_1", "list_clusters", {}),
                ToolCall("call_2", "get_job_queue", CLUSTER),
            ),
            "tool_use",
            Usage(100, 20),
        ),
        AssistantMessage("Only lab-west is in scope.", usage=Usage(200, 40)),
    ]
    model = FakeModel(replies)
    record = tmp_path / "runs.jsonl"
    app = create_app(
        _fleet_config(server_binary, clusters_file, record), model_factory=lambda: model
    )

    response = TestClient(app).post("/api/ask", json={"question": "Why?", "clusters": ["lab-west"]})

    events = _events(response)
    assert events[0] == ("run", events[0][1])
    assert events[0][1]["clusters"] == ["lab-west"]
    tools = [(data["name"], data["isError"]) for name, data in events if name == "tool"]
    # Calls in one turn run concurrently, so tool events arrive in completion order.
    # scenario-default is served but outside the scope, so the server refuses it.
    assert sorted(tools) == [("get_job_queue", True), ("list_clusters", False)]
    results = model.requests[1].messages[-1]
    assert isinstance(results, ToolResultsMessage)
    listed = json.loads(results.results[0].output.text)["clusters"]
    assert [cluster["name"] for cluster in listed] == ["lab-west"]
    assert json.loads(record.read_text(encoding="utf-8"))["settings"]["clusters"] == ["lab-west"]


def test_fleet_is_404_when_the_sweep_is_off(tmp_path: Path) -> None:
    client = TestClient(create_app(_config(tmp_path / "unused", None)))

    assert client.get("/api/fleet").status_code == 404


def test_fleet_serves_the_sweep_snapshot(server_binary: Path, clusters_file: Path) -> None:
    app = create_app(_fleet_config(server_binary, clusters_file), sweep_interval=3600)

    with TestClient(app) as client:  # the context runs the lifespan, which starts the sweep
        for _ in range(100):
            response = client.get("/api/fleet")
            if response.status_code != 503:
                break
            time.sleep(0.1)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    fleet = response.json()
    assert [card["name"] for card in fleet["clusters"]] == ["scenario-default", "lab-west"]
    assert {card["health"] for card in fleet["clusters"]} == {"attention"}
    assert len(fleet["attention"]) == 8
    assert fleet["attention"][0]["severity"] == "high"
    assert fleet["intervalSeconds"] == 3600
    assert fleet["lastError"] is None


def test_fleet_is_503_with_the_error_until_a_sweep_succeeds(
    server_binary: Path, tmp_path: Path
) -> None:
    app = create_app(_fleet_config(server_binary, tmp_path / "missing.yaml"), sweep_interval=3600)

    with TestClient(app) as client:
        for _ in range(100):
            response = client.get("/api/fleet")
            if "last error" in response.json()["detail"]:
                break
            time.sleep(0.1)

    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"
