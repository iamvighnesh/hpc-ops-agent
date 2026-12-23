import type { Mode, ServerInfo } from "../api";
import type { ClustersState } from "../useClusters";
import { useServerInfo } from "../useServerInfo";
import { EraseRuns } from "./EraseRuns";
import { ModeIcon } from "./ModeIcon";
import styles from "./Settings.module.css";

const MODES: { mode: Mode; title: string; text: string }[] = [
  {
    mode: "single",
    title: "Single agent",
    text: "One agent with all six read-only tools. Fewer model calls, so faster and cheaper.",
  },
  {
    mode: "multi",
    title: "Multi-agent",
    text: "An orchestrator hands parts of the question to a cluster-health and a workload-and-cost sub-agent. More model calls.",
  },
];

/**
 * The agent mode for new questions (this browser), erasing your own runs (with sign-in),
 * and what the server runs with (read only).
 */
export function Settings({
  mode,
  onMode,
  clusters,
  onErased,
}: {
  mode: Mode;
  onMode: (mode: Mode) => void;
  clusters: ClustersState;
  onErased: (count: number) => void;
}) {
  const server = useServerInfo();

  return (
    <main className={`${styles.main} view`}>
      <h1>Settings</h1>

      <section className={styles.panel} aria-labelledby="settings-mode">
        <h2 id="settings-mode">Agent for new questions</h2>
        <p className={styles.note}>
          Saved in this browser. A follow-up question and Ask again keep the mode of the question they come from.
        </p>
        <div role="radiogroup" aria-labelledby="settings-mode" className={styles.modes}>
          {MODES.map((m) => (
            <label key={m.mode} className={`${styles.mode} tac`}>
              <input
                type="radio"
                name="mode"
                value={m.mode}
                checked={mode === m.mode}
                onChange={() => onMode(m.mode)}
              />
              <span className={styles.modetitle}>
                <ModeIcon mode={m.mode} size={16} />
                {m.title}
              </span>
              <span className={styles.modetext}>{m.text}</span>
            </label>
          ))}
        </div>
      </section>

      {/* Runs carry a userId only with sign-in on, and there are runs only with recording on. */}
      {server.kind === "ok" && server.info.auth === "oidc" && server.info.recording && <EraseRuns onErased={onErased} />}

      <section className={styles.panel} aria-labelledby="settings-server">
        <h2 id="settings-server">Server</h2>
        <p className={styles.note}>
          Set by the flags <code>hpc-ops serve</code> was started with. Restart it with other flags to change them.
        </p>
        {server.kind === "loading" && <span className="skel" style={{ height: 180, borderRadius: 10 }} aria-busy="true" />}
        {server.kind === "error" && <p role="alert">{server.message}</p>}
        {server.kind === "ok" && <ServerDetails info={server.info} clusters={clusters} />}
      </section>
    </main>
  );
}

function ServerDetails({ info, clusters }: { info: ServerInfo; clusters: ClustersState }) {
  return (
    <dl className={styles.details}>
      <dt>Model</dt>
      <dd className="mono">{info.model}</dd>
      <dt>Effort</dt>
      <dd>{info.effort}</dd>
      <dt>Prompt cache</dt>
      <dd>{info.promptCache ? "On" : "Off"}</dd>
      <dt>Max turns</dt>
      <dd>{info.maxTurns} model calls per agent; each sub-agent has its own</dd>
      <dt>Data source</dt>
      <dd>{dataSource(info)}</dd>
      <dt>Clusters</dt>
      <dd>{clusterNames(clusters)}</dd>
      <dt>Sign-in</dt>
      <dd>{signIn(info.auth, info.authIssuer)}</dd>
      <dt>Run recording</dt>
      <dd>{info.recording ? "On: every answered question is kept and listed in Chats" : "Off (--no-record): Chats is empty"}</dd>
      <dt>Fleet sweep</dt>
      <dd>{info.sweepIntervalSeconds === null ? "Off (--no-sweep)" : `Every ${duration(info.sweepIntervalSeconds)}`}</dd>
      <dt>Agent version</dt>
      <dd>
        <span className="mono">{info.version}</span>
        {info.agentCommit && (
          <>
            {" at "}
            <span className="mono">{info.agentCommit}</span>
            {info.agentDirty && <span className={styles.dirty}>uncommitted changes</span>}
          </>
        )}
      </dd>
      <dt>Prompt SHA-256</dt>
      <dd>
        <span className="mono" title={info.promptSha256.single}>
          single {info.promptSha256.single.slice(0, 12)}
        </span>
        {" · "}
        <span className="mono" title={info.promptSha256.multi}>
          multi {info.promptSha256.multi.slice(0, 12)}
        </span>
      </dd>
    </dl>
  );
}

function dataSource(info: ServerInfo): string {
  switch (info.backend) {
    case "clusters-file":
      return "A clusters file (--clusters)";
    case "fake":
      return `Fake backend, scenario ${info.scenario ?? "default"}`;
    case "kube":
      return `Kubernetes, ${info.clusterName ?? "the kubeconfig context"}`;
    default:
      return info.backend;
  }
}

function clusterNames(clusters: ClustersState): string {
  if (clusters.kind === "loading") return "Loading…";
  if (clusters.kind === "error") return clusters.message;
  const simulated = clusters.clusters.filter((c) => c.simulated).length;
  const names = clusters.clusters.map((c) => c.name).join(", ");
  return simulated === 0 ? names : `${names} (${simulated} of ${clusters.clusters.length} simulated)`;
}

function duration(seconds: number): string {
  if (seconds % 60 === 0) return `${seconds / 60} min`;
  return `${seconds} s`;
}

function signIn(auth: ServerInfo["auth"], issuer: string | null): string {
  if (auth === "off") return "Off (--auth off): anyone who can reach the API can use it";
  return `OpenID Connect, ${issuer ?? "unknown issuer"} (--auth ${auth})`;
}
