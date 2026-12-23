import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { parseChart } from "../chart";
import { ChartTip } from "./Chart";
import { Markdown } from "./Markdown";

const mermaid = vi.hoisted(() => ({
  initialize: vi.fn(),
  render: vi.fn(async (id: string, code: string) => {
    if (code.includes("broken")) throw new Error("Parse error");
    return { svg: `<svg id="${id}"><text>diagram</text></svg>` };
  }),
}));
vi.mock("mermaid", () => ({ default: mermaid }));

describe("Markdown", () => {
  it("renders GFM tables and opens links in a new tab", () => {
    render(<Markdown theme="light" text={"| GPUs | Free |\n|---|---:|\n| 64 | 8 |\n\n[Grafana](https://example.com)"} />);

    expect(screen.getByRole("columnheader", { name: "Free" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Grafana" })).toHaveAttribute("target", "_blank");
  });

  it("does not render raw HTML from the answer", () => {
    const { container } = render(<Markdown theme="light" text={'Hello <img src="x" onerror="alert(1)"> <b>bold</b>'} />);

    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
  });

  it("copies a code block", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    render(<Markdown theme="light" text={"```bash\nkubectl get workloads -n team-research\n```"} />);

    expect(screen.getByText("bash")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copy" }));

    expect(writeText).toHaveBeenCalledWith("kubectl get workloads -n team-research");
    expect(screen.getByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("warns when kubectl commands do not name a context", () => {
    render(
      <Markdown
        theme="light"
        text={"```bash\nkubectl get workloads -n team-ml\n```\n\n```bash\nkubectl --context kind-hpc-ops get nodes\n```\n\n```bash\necho hi\n```"}
      />,
    );

    const notes = screen.getAllByRole("note");
    expect(notes).toHaveLength(1);
    expect(notes[0]).toHaveTextContent("kubectl runs them against your current context");
  });

  it("draws Mermaid blocks in strict mode and falls back to the source when they fail", async () => {
    render(<Markdown theme="dark" text={"```mermaid\ngraph TD; A-->B\n```\n\n```mermaid\nbroken\n```"} />);

    await waitFor(() => expect(screen.getByRole("img", { name: "Diagram from the answer" })).toHaveTextContent("diagram"));
    expect(mermaid.initialize).toHaveBeenCalledWith(expect.objectContaining({ securityLevel: "strict", theme: "dark" }));
    expect(await screen.findByText("broken")).toBeInTheDocument();
  });

  it("draws a chart block, with a table view of every value", async () => {
    const user = userEvent.setup();
    const chart = {
      type: "bar",
      title: "Idle GPU-equivalents",
      unit: "GPUs",
      x: "workload",
      series: ["idle"],
      rows: [
        { workload: "eval-e", idle: 7.04 },
        { workload: "serve-llm", idle: 5.2 },
      ],
    };
    const { container } = render(<Markdown theme="light" text={"```chart\n" + JSON.stringify(chart) + "\n```"} />);

    const figure = await screen.findByRole("figure", { name: "Idle GPU-equivalents" });
    // jsdom has no layout, so Recharts draws no bars here; the browser check covers drawing.
    expect(container.querySelector(".recharts-responsive-container")).not.toBeNull();
    // One series needs no legend.
    expect(within(figure).queryByRole("list", { name: "Series" })).toBeNull();

    await user.click(within(figure).getByRole("tab", { name: "Table" }));
    expect(within(figure).getByRole("columnheader", { name: "Idle (GPUs)" })).toBeInTheDocument();
    expect(within(figure).getByRole("cell", { name: "7.04" })).toBeInTheDocument();
  });

  it("names chart keys in plain words, without repeating the unit", async () => {
    const user = userEvent.setup();
    const chart = {
      type: "bar",
      title: "GPUs by pool",
      unit: "GPUs",
      x: "nodePool",
      series: ["allocatedGpus", "freeOnReadyNodes"],
      rows: [{ nodePool: "gpu-spot", allocatedGpus: 40, freeOnReadyNodes: 0 }],
    };
    render(<Markdown theme="light" text={"```chart\n" + JSON.stringify(chart) + "\n```"} />);

    const figure = await screen.findByRole("figure", { name: "GPUs by pool" });
    expect(within(figure).getByRole("list", { name: "Series" })).toHaveTextContent("Allocated GPUsFree on ready nodes");
    await user.click(within(figure).getByRole("tab", { name: "Table" }));
    expect(within(figure).getByRole("columnheader", { name: "Node pool" })).toBeInTheDocument();
    expect(within(figure).getByRole("columnheader", { name: "Allocated GPUs" })).toBeInTheDocument();
    expect(within(figure).getByRole("columnheader", { name: "Free on ready nodes (GPUs)" })).toBeInTheDocument();
  });

  it("lists a row's series, with a total for a stack, in the tooltip", async () => {
    const chart = {
      type: "stacked",
      title: "GPUs by pool",
      unit: "GPUs",
      x: "pool",
      series: ["allocated", "free"],
      rows: [{ pool: "gpu-spot", allocated: 40, free: 8 }],
    };
    render(<Markdown theme="light" text={"```chart\n" + JSON.stringify(chart) + "\n```"} />);
    expect(await screen.findByRole("list", { name: "Series" })).toHaveTextContent("AllocatedFree");

    const parsed = parseChart(JSON.stringify(chart));
    if (!parsed.ok) throw new Error(parsed.reason);
    render(<ChartTip spec={parsed.spec} label="gpu-spot" />);
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveTextContent("gpu-spot");
    expect(tip).toHaveTextContent("Allocated40 GPUs");
    expect(tip).toHaveTextContent("Total48 GPUs");
  });

  it("shows a chart block that does not validate as its source, with the reason", async () => {
    render(<Markdown theme="light" text={'```chart\n{"type": "pie"}\n```'} />);

    expect(await screen.findByRole("note")).toHaveTextContent("The chart was not drawn: type must be one of bar, stacked, line.");
    expect(screen.getByText('{"type": "pie"}')).toBeInTheDocument();
  });
});
