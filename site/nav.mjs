/**
 * The order of the pages. Each section is one entry in the top navigation, and its groups
 * are the sidebar of that section. A page is its path under docs/, without .md.
 * The build stops when a page in docs/ is missing here.
 */
export const sections = [
  {
    label: "Guides",
    groups: [
      { label: "Get started", pages: ["overview", "quickstart", "local-clusters", "asking-questions"] },
      { label: "Install", pages: ["deployment", "several-clusters", "upgrade-and-remove", "aks-trial", "scaleway-trial"] },
      { label: "Connect data", pages: ["gpu-utilisation", "spot-evictions", "cost"] },
      { label: "Secure", pages: ["permissions", "sign-in", "entra-id"] },
      { label: "Operate", pages: ["postgres-hosting", "fleet-sweep", "tracing", "troubleshooting"] },
    ],
  },
  {
    label: "Reference",
    groups: [
      {
        label: "Tools",
        pages: [
          "reference/tools/list-clusters",
          "reference/tools/get-cluster-summary",
          "reference/tools/get-nodepool-status",
          "reference/tools/get-job-queue",
          "reference/tools/get-gpu-utilization",
          "reference/tools/get-cost-summary",
          "reference/tools/get-spot-eviction-risk",
        ],
      },
      {
        label: "Interfaces",
        pages: ["reference/command-line", "reference/http-api", "reference/run-record"],
      },
      {
        label: "Configuration",
        pages: ["reference/chart-values", "reference/clusters-file", "reference/environment-variables"],
      },
    ],
  },
  {
    label: "How it works",
    groups: [
      { label: "Design", pages: ["architecture", "agent-modes"] },
      {
        label: "Decision records",
        pages: [
          "adr/0001-architecture",
          "adr/0002-no-agent-framework",
          "adr/0003-multi-cluster-and-sweep",
          "adr/0004-run-storage",
        ],
      },
    ],
  },
  {
    label: "Results",
    groups: [
      { label: "Results", pages: ["evals", "results/aks-2026-12-30", "results/scaleway-2027-01-01", "engagement"] },
      { label: "Project", pages: ["development", "releasing", "changelog"] },
    ],
  },
];
