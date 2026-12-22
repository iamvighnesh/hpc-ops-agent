# HPCOps web UI

A React and TypeScript app for the hpc-ops agent. Home shows the fleet (a card per cluster and the items the read-only sweep found, from `GET /api/fleet`) and an ask box. A question, or Investigate on an attention item, streams an answer from `POST /api/ask`: tool calls appear as they finish, then the answer renders as Markdown with tables, code blocks, charts and Mermaid diagrams. Chats lists every recorded run from `GET /api/runs`, with a search over questions and cluster names (⌘K or Ctrl+K). Opening one replays it read only from `GET /api/runs/{runId}`: the recorded answer, each tool call with its output, and the run details. Ask again runs the same question, mode and clusters as a new run on Home. Settings chooses single or multi-agent for new questions (kept in this browser) and shows what the server runs with, from `GET /api/settings`, read only. When the API runs with sign-in on, the app first asks to sign in with the API's OpenID Connect provider (Microsoft Entra ID or any other), sends an access token with every API call, and shows the signed-in user in a header menu with Sign out ([setup](../docs/sign-in.md)).

## Run it

Start the API with the example five-cluster fleet, then the UI:

```bash
cd agent
uv run hpc-ops serve --clusters ../mcp-server/fleet.example.yaml
```

```bash
cd web
npm install
npm run dev
```

Open <http://localhost:5173>. The dev server forwards `/api` to `http://127.0.0.1:8000`; set `HPC_OPS_API` to point it elsewhere. The page polls the fleet once a minute and shows skeleton cards until the first sweep has finished. Every question is a real agent run, so it calls the model and costs tokens.

## Checks

```bash
npm run typecheck
npm test
npm run build
```

Tests run in Vitest with jsdom and Testing Library. `src/test/fleet.json` is a real `/api/fleet` response from the example fleet at agent 0.11.0.

## Answers

- Each question is a separate run. Earlier answers are not sent with a new question.
- The cluster chip under the question box opens the scope picker (filter, sort, select). The scope is sent as `clusters` with every new question until it is changed, and a reload resets it to every cluster. Selecting every cluster sends no `clusters` field, so a cluster added to the server later is included.
- Investigate asks the attention item's own question, scoped to its cluster.
- Stop closes the stream, which makes the API cancel the run. Nothing is recorded as an answer.
- Raw HTML in an answer is not rendered. Links open in a new tab.
- A code block with a kubectl command that has no `--context` carries a warning: kubectl runs it against the current context, which may be a different cluster from the one the answer is about.
- A ```chart block holds one JSON object (`type` bar, stacked or line, `title`, `unit`, `x`, up to 4 `series` and up to 24 `rows`). `src/chart.ts` checks it and Recharts draws it, with a hover tooltip per row and a Table tab with every value. Recharts loads only when an answer contains a chart. A block that does not pass the check is shown as its source with the reason. The agent's prompt describes the same shape (`CHART_RULES`).
- Mermaid loads only when an answer contains a diagram, and runs with `securityLevel: "strict"`. A diagram that does not parse is shown as its source.

## Layout

| Path | What it holds |
|---|---|
| `src/auth.ts` | Sign-in: reads `GET /api/auth/config`, loads oidc-client-ts only when sign-in is on, and `apiFetch`, which adds the access token to every API call, renews it silently when it expires, and goes back to the IdP when it cannot |
| `redirect.html`, `src/redirect.ts` | The page the IdP returns to, after a sign-in redirect and inside the hidden iframe of a silent renewal; it stores the tokens and goes back to the view the sign-in started from |
| `vite.config.ts` | The dev proxy to the API, the two build entries, and the Content Security Policy added to built pages (scripts from this origin only; calls and frames to any https IdP) |
| `src/api.ts` | API types; `fetchFleet`, which maps 404 (sweep off) and 503 (first sweep running) to states; `streamAsk`, which posts a question and yields its events; `fetchRuns` and `fetchRun`, which map 404 with recording off to `RunsOffError` |
| `src/sse.ts` | A server-sent events parser for `fetch()` bodies, since `EventSource` cannot POST |
| `src/useAsk.ts` | One run at a time: running, answered, error or stopped |
| `src/useRuns.ts`, `src/chats.ts` | Chats: a page of runs with a debounced search and Load older; one run read back and shaped like a live run so the answer view shows it |
| `src/mode.ts`, `src/useServerInfo.ts` | Settings: the agent mode for new questions in `localStorage`; the server settings, loaded once |
| `src/useFleet.ts` | Loads the fleet, retries after `Retry-After`, polls, and keeps the last good sweep if a poll fails |
| `src/format.ts` | Greeting, fleet summary line and number formatting |
| `src/route.ts`, `src/theme.ts` | Hash routes for Home, Chats (`#/chats/<runId>` opens one) and Settings; light and dark theme kept in `localStorage` |
| `src/components/` | Sign-in gate, header with the gliding nav pill and the account menu, fleet cards, attention list, simulated-data banner, ask box, answer view, chats list, past chat, settings, Markdown, code block, chart and Mermaid renderers |
| `src/styles/` | Design tokens from the mocks and shared motion classes |

Styling is plain CSS: tokens in `src/styles/tokens.css` and a CSS module per component. Motion respects `prefers-reduced-motion`.
