import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { checkResults } from "./checks";
import { fleetFixture, jsonResponse, withClusters } from "./test/fixtures";

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function states(name: string, change: Partial<ReturnType<typeof fleetFixture>["clusters"][number]> = {}) {
  const fleet = fleetFixture();
  const card = { ...fleet.clusters.find((c) => c.name === name)!, ...change };
  return checkResults(card, fleet.attention).map((r) => [r.check.id, r.state, r.text]);
}

describe("check states", () => {
  it("takes findings from the cluster's attention items, worst severity first", () => {
    expect(states("train-uksouth")).toEqual([
      ["queue", "high", "1 finding: rl-sweep-1 has been pending for 3 h"],
      ["pools", "medium", "1 finding: 1 NotReady node in gpu-spot"],
      ["gpu", "medium", "1 finding: eval-e averages 12% GPU utilisation"],
      ["spot", "medium", "1 finding: High spot eviction risk on gpu-spot"],
    ]);
    expect(states("research-eastus")[0]).toEqual([
      "queue",
      "high",
      "2 findings: sweep-a has been pending for 5 h, and 1 more",
    ]);
  });

  it("says when a check passed, was not covered or failed", () => {
    expect(
      states("dev-uksouth", { notCovered: ["get_gpu_utilization"], failed: ["get_spot_eviction_risk"] }),
    ).toEqual([
      ["queue", "clear", "Checked: nothing has waited 2 h or more"],
      ["pools", "clear", "Checked: every node is Ready"],
      ["gpu", "off", "Not covered: this cluster's backend does not provide GPU metrics"],
      ["spot", "failed", "Failed: the tool returned an error on the last sweep"],
    ]);
  });
});

async function home(fleet = fleetFixture()) {
  vi.stubGlobal("fetch", vi.fn(withClusters(async () => jsonResponse(fleet))));
  render(<App />);
  return screen.findByRole("region", { name: "Clusters" });
}

describe("fleet overview", () => {
  it("counts clusters by health above the cards", async () => {
    await home();
    const strip = screen.getByRole("region", { name: "Clusters by health" });
    const tiles = within(strip)
      .getAllByRole("term")
      .map((term) => `${term.textContent} ${term.nextElementSibling?.textContent}`);
    expect(tiles).toEqual(["Clusters 5", "Healthy 1", "Warning 2", "Needs attention 2", "Unknown 0"]);
  });

  it("leaves the counts out for one or two clusters", async () => {
    const fleet = fleetFixture();
    fleet.clusters = fleet.clusters.slice(0, 2);
    await home(fleet);
    expect(screen.queryByRole("region", { name: "Clusters by health" })).not.toBeInTheDocument();
  });

  it("shows each check as an icon whose tooltip says what was found", async () => {
    const clusters = await home();
    const card = within(clusters).getByRole("article", { name: "train-uksouth: Needs attention" });
    expect(card).toHaveTextContent("64/80 GPUs4 pending");
    const checks = within(within(card).getByRole("list", { name: "Checks" })).getAllByRole("listitem");
    expect(checks.map((c) => c.getAttribute("aria-label"))).toEqual([
      "Job queue: high finding",
      "Node pools: finding",
      "GPU utilisation: finding",
      "Spot eviction risk: finding",
    ]);
    expect(checks[0]).toHaveAccessibleDescription("Job queue1 finding: rl-sweep-1 has been pending for 3 h");
  });

  it("lists one cluster's attention items from its card, and every cluster's again", async () => {
    const user = userEvent.setup();
    await home();
    const attention = screen.getByRole("region", { name: "Needs attention" });
    expect(within(attention).getAllByRole("listitem")).toHaveLength(10);

    const show = screen.getByRole("button", { name: "Show only research-eastus in Needs attention" });
    await user.click(show);
    expect(show).toHaveAttribute("aria-pressed", "true");
    expect(within(attention).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringContaining("sweep-a"),
      expect.stringContaining("sweep-b"),
    ]);

    await user.click(screen.getByRole("button", { name: "Show only dev-uksouth in Needs attention" }));
    expect(within(attention).getByText("Nothing needs attention on dev-uksouth.")).toBeInTheDocument();

    await user.click(within(attention).getByRole("button", { name: "Show all clusters" }));
    expect(within(attention).getAllByRole("listitem")).toHaveLength(10);
    expect(show).toHaveAttribute("aria-pressed", "false");
  });
});
