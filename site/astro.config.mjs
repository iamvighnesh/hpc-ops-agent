import starlight from "@astrojs/starlight";
import { defineConfig } from "astro/config";
import linksValidator from "starlight-links-validator";
import { sections } from "./nav.mjs";
import { docs } from "./scripts/sync.mjs";

const base = "/hpc-ops-agent";

export default defineConfig({
  site: "https://iamvighnesh.github.io",
  base,
  trailingSlash: "always",
  // Keep quotes and dashes as they are in docs/.
  markdown: { smartypants: false },
  integrations: [
    docs(base),
    starlight({
      title: "HPCOps Docs",
      description: "Documentation for hpc-ops-agent, a read-only AI agent for GPU and HPC clusters.",
      favicon: "/favicon.svg",
      social: [
        { icon: "github", label: "GitHub", href: "https://github.com/iamvighnesh/hpc-ops-agent" },
      ],
      sidebar: sections.flatMap(({ groups }) =>
        groups.map(({ label, pages }) => ({ label, items: pages })),
      ),
      routeMiddleware: "./src/routeData.ts",
      tableOfContents: { minHeadingLevel: 2, maxHeadingLevel: 3 },
      customCss: [
        "@fontsource-variable/inter",
        "@fontsource-variable/jetbrains-mono",
        "@fontsource/newsreader/500.css",
        "./src/styles/site.css",
      ],
      components: {
        Header: "./src/components/Header.astro",
        Sidebar: "./src/components/Sidebar.astro",
        Hero: "./src/components/Hero.astro",
      },
      expressiveCode: { styleOverrides: { borderRadius: "0.75rem", codeFontSize: "0.85rem" } },
      plugins: [linksValidator({ errorOnLocalLinks: false })],
    }),
  ],
});
