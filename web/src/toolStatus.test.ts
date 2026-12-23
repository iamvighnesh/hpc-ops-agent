import { describe, expect, it } from "vitest";

import type { ToolEvent, ToolStart } from "./api";
import { runningStatus, toolAction } from "./toolStatus";
import { finish } from "./useAsk";

function start(id: string, agent: string, name: string, cluster?: string): ToolStart {
  return { id, agent, name, arguments: cluster ? { cluster } : {} };
}

describe("running tool status", () => {
  it("is null when no tool is running, so the view says Thinking", () => {
    expect(runningStatus([], false)).toBeNull();
  });

  it("names one tool in plain words with its cluster", () => {
    expect(runningStatus([start("1", "hpc-ops", "get_job_queue", "train-uksouth")], false)).toEqual({
      agent: null,
      text: "Checking the job queue",
      cluster: "train-uksouth",
    });
  });

  it("joins two calls and counts the rest, keeping the cluster only when all share it", () => {
    const two = [start("1", "hpc-ops", "get_job_queue", "a"), start("2", "hpc-ops", "get_gpu_utilization", "a")];
    expect(runningStatus(two, false)).toEqual({ agent: null, text: "Measuring GPU use and checking the job queue", cluster: "a" });
    const three = [...two, start("3", "hpc-ops", "get_cost_summary", "b")];
    expect(runningStatus(three, false)).toEqual({ agent: null, text: "Adding up GPU cost and 2 more", cluster: null });
  });

  it("in multi mode leads with the specialist's own calls and names the agent", () => {
    const running = [
      start("1", "orchestrator", "ask_workload_and_cost"),
      start("2", "workload-and-cost", "get_job_queue", "train-uksouth"),
    ];
    expect(runningStatus(running, true)).toEqual({
      agent: "workload-and-cost",
      text: "Checking the job queue",
      cluster: "train-uksouth",
    });
    expect(runningStatus([running[0]!], true)).toEqual({
      agent: "orchestrator",
      text: "Asking the workload-and-cost specialist",
      cluster: null,
    });
  });

  it("names an unknown tool as it is", () => {
    expect(toolAction("get_power_draw")).toBe("Running get_power_draw");
  });
});

describe("finish", () => {
  const running = [start("1", "a", "get_job_queue"), start("2", "a", "get_job_queue")];
  const done = (extra: Partial<ToolEvent>): ToolEvent => ({ agent: "a", name: "get_job_queue", arguments: {}, isError: false, ...extra });

  it("drops the call with the finished id", () => {
    expect(finish(running, done({ id: "2" })).map((t) => t.id)).toEqual(["1"]);
  });

  it("drops the first call with the same agent and name when the event has no id", () => {
    expect(finish(running, done({})).map((t) => t.id)).toEqual(["2"]);
  });

  it("leaves the list alone when nothing matches", () => {
    expect(finish(running, done({ id: "9" }))).toBe(running);
  });
});
