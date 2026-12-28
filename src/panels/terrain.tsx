import { useEffect, useRef, useState } from "react";
import { Deck } from "@deck.gl/core";
import { H3HexagonLayer } from "@deck.gl/geo-layers";
import { cellToBoundary, isValidCell } from "h3-js";
import type { PanelMountContextBase, TerrainRegion } from "../sdk/contracts";
import { EmptyState, NotCorrelatedState, OriginBadge } from "../components/status";
import { useCorrelationBanner } from "../sdk/use-selection";

export interface TerrainCell {
  h3Index: string;
  confidence: number;
  ageNs: number;
  sourceRobot: string;
  conflict: boolean;
}

export interface TerrainCellData extends TerrainCell {
  boundary: Array<[number, number]>;
}

export function regionEnvironmentToCells(regions: TerrainRegion[]): TerrainCell[] {
  return regions.map((r) => ({
    h3Index: r.cellId,
    confidence: r.confidence,
    ageNs: Number(r.ageNs),
    sourceRobot: r.sourceRobot,
    conflict: r.conflict,
  }));
}

export function confidenceColor(confidence: number, conflict: boolean): [number, number, number, number] {
  // deck.gl colours are 0 to 255
  if (conflict) return [217, 64, 77, 217];
  const c = Math.max(0, Math.min(1, confidence));
  return [51 + 89 * c, 64 + 128 * c, 51 + 51 * c, 89 + 140 * c].map(Math.round) as [number, number, number, number];
}

/** A view that shows every region, or null when there are none. */
export function viewOfRegions(regions: TerrainRegion[]): { longitude: number; latitude: number; zoom: number } | null {
  if (regions.length === 0) return null;
  const lons = regions.map((r) => r.centroid[0]);
  const lats = regions.map((r) => r.centroid[1]);
  const [west, east] = [Math.min(...lons), Math.max(...lons)];
  const [south, north] = [Math.min(...lats), Math.max(...lats)];
  // zoom z shows about 360 / 2^z degrees per 512 pixels
  const span = Math.max(east - west, north - south, 0.0004) * 2;
  return {
    longitude: (west + east) / 2,
    latitude: (south + north) / 2,
    zoom: Math.max(0, Math.min(20, Math.log2(360 / span))),
  };
}

export function cellsWithBoundary(cells: TerrainCell[]): TerrainCellData[] {
  const out: TerrainCellData[] = [];
  for (const c of cells) {
    if (isValidCell(c.h3Index)) {
      out.push({ ...c, boundary: cellToBoundary(c.h3Index) as Array<[number, number]> });
    }
  }
  return out;
}

export function buildTerrainLayer(cells: TerrainCell[]): H3HexagonLayer<TerrainCellData> {
  return new H3HexagonLayer<TerrainCellData>({
    id: "terrain-confidence",
    data: cellsWithBoundary(cells),
    extruded: false,
    filled: true,
    stroked: true,
    lineWidthMinPixels: 1,
    getHexagon: (d: TerrainCellData) => d.h3Index,
    getFillColor: (d: TerrainCellData) => confidenceColor(d.confidence, d.conflict),
  });
}

export function TerrainPanel({ ctx }: { ctx: PanelMountContextBase }) {
  const [regions, setRegions] = useState<TerrainRegion[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deckOk, setDeckOk] = useState<boolean | null>(null);
  const canvasHolder = useRef<HTMLDivElement | null>(null);
  const deckRef = useRef<Deck | null>(null);
  const [robotFilter, setRobotFilter] = useState("all");
  const { ref: selection, banner } = useCorrelationBanner(ctx);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const r = await ctx.source.mapper.terrainRegions();
        if (!cancelled) {
          setRegions(r);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      }
    };
    void load();
    const poll = setInterval(load, 4000);
    ctx.cleanup.add(() => clearInterval(poll));
    return () => {
      cancelled = true;
    };
  }, [ctx]);

  // The canvas is on the page only once regions have loaded
  const loaded = regions !== null && regions.length > 0 && error === null;
  useEffect(() => {
    if (!loaded) return;
    try {
      if (canvasHolder.current === null) return;
      deckRef.current = new Deck({
        parent: canvasHolder.current,
        initialViewState: viewOfRegions(regions ?? []) ?? { longitude: 0, latitude: 0, zoom: 1 },
        controller: true,
        layers: [],
      });
      setDeckOk(true);
    } catch {
      setDeckOk(false);
    }
    return () => {
      deckRef.current?.finalize();
      deckRef.current = null;
    };
    // The view is set once: later polls must not move the map under the user
  }, [loaded]);

  useEffect(() => {
    const deck = deckRef.current;
    if (!deck || !regions) return;
    const cells = regionEnvironmentToCells(
      robotFilter === "all" ? regions : regions.filter((r) => r.sourceRobot === robotFilter),
    );
    deck.setProps({
      layers: [buildTerrainLayer(cells)],
      getTooltip: (d: unknown) => {
        const obj = (d as { object?: TerrainCell }).object;
        if (!obj) return null;
        return `${obj.conflict ? "[CONFLICT] " : ""}conf ${obj.confidence.toFixed(2)} · robot ${obj.sourceRobot}`;
      },
    });
  }, [regions, loaded, deckOk, robotFilter]);

  useEffect(() => {
    if (!selection || !regions) return;
    if ((selection.kind === "robot" || selection.kind === "node") && regions.some((r) => r.sourceRobot === selection.label)) {
      setRobotFilter(selection.label);
    }
  }, [selection, regions]);

  if (error) return <EmptyState label={`Terrain unavailable: ${error}`} />;
  if (!regions) return <EmptyState label="Loading terrain…" />;
  if (regions.length === 0) {
    return <EmptyState label="No terrain regions. Write them with pyterrain_map.export_regions and start the sidecar with --terrain." />;
  }

  const robots = [...new Set(regions.map((r) => r.sourceRobot))];
  const conflicts = regions.filter((r) => r.conflict).length;

  return (
    <div className="relative flex h-full flex-col" data-testid="terrain-panel">
      {banner ? <NotCorrelatedState reason={banner} /> : null}
      <div className="flex items-center justify-between px-2 py-1 text-[10px] text-muted">
        <span data-testid="terrain-summary">
          regions: {regions.length} · conflicts: {conflicts} · basemap: none (local tiles only)
        </span>
        <div className="flex items-center gap-2">
          <select
            className="rounded border border-border bg-panel px-1 py-0.5"
            value={robotFilter}
            onChange={(e) => setRobotFilter(e.target.value)}
            data-testid="terrain-robot-filter"
          >
            <option value="all">all robots</option>
            {robots.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
          <OriginBadge origin={ctx.source.origin} />
        </div>
      </div>
      <div className="relative min-h-0 flex-1" ref={canvasHolder} data-testid="terrain-canvas" />
      {deckOk === false && (
        <div className="p-2 text-[10px] text-warn" data-testid="terrain-degraded">
          deck.gl canvas unavailable in this browser context.
        </div>
      )}
    </div>
  );
}
