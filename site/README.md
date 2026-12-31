# Documentation site

The site at [iamvighnesh.github.io/hpc-ops-agent](https://iamvighnesh.github.io/hpc-ops-agent/), built with [Starlight](https://starlight.astro.build/). The text lives in [docs/](../docs), so a page reads the same on GitHub and on the site.

## Run it

Node.js 22.23.4 or later is needed.

```bash
cd site
npm ci
npm run dev
```

The site opens at `http://localhost:4321/hpc-ops-agent/` and reloads when a page in `docs/` changes. Search works only in a built site: `npm run build && npm run preview`.

## Change a page

1. Edit or add the Markdown file in `docs/`. It starts with one `#` heading, which becomes the title.
2. Link to other pages with relative paths, as on GitHub.
3. List a new page in [nav.mjs](nav.mjs) and in [docs/README.md](../docs/README.md).
4. Run `npm run build`. It stops at a page that is not in the navigation, and at a link or an anchor that leads nowhere.

The pages under `docs/reference/tools/`, `command-line.md` and `chart-values.md` come from the code. After a change to a tool, a command or the chart values, this writes them again. Go and uv are needed:

```bash
(cd mcp-server && go build -o bin/hpc-ops-mcp ./cmd/server)
uv run --project agent python site/scripts/reference.py
```

## Files

| File | What it does |
| --- | --- |
| `nav.mjs` | The sections and the order of the pages |
| `scripts/sync.mjs` | Copies `docs/` into `src/content/docs` and rewrites the links. Runs with every build |
| `scripts/reference.py` | Writes the reference pages from the code. `--check` only compares |
| `src/pages/index.astro` | The home page |
| `src/components/` | The header and the sidebar |
| `src/styles/site.css` | Colours and fonts, the same as in the web UI |
| `src/scripts/mermaid.ts` | Draws the diagrams |

A pull request runs the same checks. A push to `main` publishes the site with [docs.yml](../.github/workflows/docs.yml).
