import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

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
});
