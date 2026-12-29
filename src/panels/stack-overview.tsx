import { useEffect, useState } from "react";
import { EmptyState } from "../components/status";

export interface StackAdapter {
  adapter: string;
  loaded: boolean;
  degraded: string[];
  [detail: string]: unknown;
}

const PRODUCER: Record<string, string> = {
  ros2bag: "ROS 2 bag",
  lerobot: "PyRoboFrames dataset",
  "vision-tracks": "PyRoboVision tracks",
  "eval-report": "PyRoboVision evaluation",
  worldsim: "PyRoboSimulator world",
  networkintel: "PyNetworkIntel scan",
  syncfleet: "SyncFleet node",
};

/** The adapter's numbers and texts, with nested names joined by dots. Lists show their length. */
export function flattenDetails(value: unknown, path = ""): Array<[string, string]> {
  if (value === null || value === undefined || value === "") return [];
  if (Array.isArray(value)) return [[path, `${value.length}`]];
  if (typeof value === "object") {
    return Object.entries(value).flatMap(([k, v]) => flattenDetails(v, path ? `${path}.${k}` : k));
  }
  if (typeof value === "number" && !Number.isInteger(value)) return [[path, value.toPrecision(4)]];
  return [[path, String(value)]];
}

export function StackOverviewPanel() {
  const [adapters, setAdapters] = useState<StackAdapter[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const res = await fetch("/api/repos");
        if (!res.ok) throw new Error(`sidecar ${res.status}`);
        const body = (await res.json()) as { adapters: StackAdapter[] };
        if (!cancelled) {
          setAdapters(body.adapters);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      }
    };
    void load();
    const poll = setInterval(load, 4000);
    return () => {
      cancelled = true;
      clearInterval(poll);
    };
  }, []);

  if (error) return <EmptyState label={`Stack overview unavailable: ${error}`} />;
  if (!adapters) return <EmptyState label="Loading…" />;

  return (
    <div className="h-full overflow-auto p-2 text-xs" data-testid="stack-overview">
      {adapters.map(({ adapter, loaded, degraded, ...details }) => (
        <section key={adapter} className="mb-3" data-testid={`stack-${adapter}`}>
          <h3 className="flex items-center gap-2 font-semibold">
            <span className={`studio-status-dot ${loaded ? "bg-ok" : "bg-muted"}`} />
            {PRODUCER[adapter] ?? adapter}
          </h3>
          {degraded.map((d) => (
            <p key={d} className="text-muted">
              {d}
            </p>
          ))}
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 font-mono text-[10px]">
            {flattenDetails(details)
              .map(([k, v]) => [k.replace(/^(summary|statusSummary)\./, ""), v] as const)
              .map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-muted">{k}</dt>
                  <dd className="break-all">{v}</dd>
                </div>
              ))}
          </dl>
        </section>
      ))}
    </div>
  );
}
