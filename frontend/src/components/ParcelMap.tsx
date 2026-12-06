"use client";
// The explorer's map (FR-5, NFR-14): an attributed OpenFreeMap basemap that matches the theme, the restricted zones, a
// heatmap of flagged parcels when zoomed out and parcel polygons coloured by their worst flag when zoomed in.
// MapLibre draws; the page owns the selection and hears about clicks.
import "maplibre-gl/dist/maplibre-gl.css";
import type { FeatureCollection } from "geojson"; // GeoJSON's types, installed with maplibre-gl
import {
  MapLibreMap,
  NavigationControl,
  setWorkerUrl,
  type ExpressionSpecification,
  type FilterSpecification,
  type GeoJSONSource,
  type LayerSpecification,
} from "maplibre-gl";
import { useEffect, useEffectEvent, useRef, useState, type CSSProperties } from "react";
import { SEVERITY_LABEL } from "@/components/SeverityChip";
import { api, type MapParcel, type Severity } from "@/lib/api";
import styles from "./ParcelMap.module.css";

// MapLibre looks for its web worker next to its own script, which bundling moves; point it at the bundled copy
setWorkerUrl(new URL("maplibre-gl/dist/maplibre-gl-worker.mjs", import.meta.url).href);

// OpenFreeMap basemaps: OpenStreetMap data, no API key (§15). Their backgrounds match the dark and light themes.
const STYLE = {
  dark: "https://tiles.openfreemap.org/styles/dark",
  light: "https://tiles.openfreemap.org/styles/positron",
};
const START = { center: [75.4, 18.8] as [number, number], zoom: 5.6 }; // all twenty seeded villages in view
const PARCEL_ZOOM = 12; // parcels are fetched and drawn from here; further out, the heatmap shows where the flags are
const FOCUS_ZOOM = 16.5; // a parcel found by search fills a good part of the screen

// What colours a parcel, and how much it heats the heatmap. P4 switches this to the risk tier: the property, its
// classes and the legend title change together.
const COLOR_BY = "worst_severity";
const LEGEND_TITLE = "Worst flag";
const CLASSES: { value: Severity; color: string; heat: number }[] = [
  { value: "HIGH", color: "--risk-high", heat: 1 },
  { value: "MEDIUM", color: "--risk-medium", heat: 0.5 },
  { value: "LOW", color: "--risk-low", heat: 0.2 },
]; // parcels without a flag add no heat

type Sources = Record<"zones" | "points" | "parcels", FeatureCollection>;
const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };
const isSelected = (id: number | null) => ["==", ["id"], id ?? -1] as FilterSpecification;
const inTray = (ids: number[]) => ["in", ["id"], ["literal", ids]] as FilterSpecification;

type Props = {
  selectedId: number | null;
  trayIds: number[];
  focus: [number, number] | null; // [lon, lat]; the map flies there whenever a new array arrives
  onPick: (parcel: MapParcel, add: boolean) => void; // a click on a parcel; add = shift was held (multi-select)
};

export function ParcelMap({ selectedId, trayIds, focus, onPick }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const sources = useRef<Sources>({ zones: EMPTY, points: EMPTY, parcels: EMPTY }); // redrawn after a theme switch
  const [zoomedIn, setZoomedIn] = useState(false);
  const [status, setStatus] = useState("");
  const pick = useEffectEvent(onPick);
  const drawOverlays = useEffectEvent((map: MapLibreMap) => addOverlays(map, sources.current, selectedId, trayIds));

  useEffect(() => {
    let alive = true; // false once unmounted, so late answers are dropped
    let newest = 0; // the latest viewport request; answers to older ones are stale
    const theme = () => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
    const map = new MapLibreMap({
      container: container.current!,
      style: STYLE[theme()],
      ...savedView(),
      boxZoom: false, // shift-click selects parcels here, instead of zooming to a box
    });
    mapRef.current = map;
    map.addControl(new NavigationControl(), "bottom-right");

    // The view lives in the URL hash (#zoom/lat/lon), so links and Back return to it. Not MapLibre's own `hash`
    // option: it deletes the hash when a map is removed, which loses the view whenever React remounts the map.
    const page = window.location.pathname;
    map.on("moveend", () => {
      // A flight that ends after a link was clicked must not write its view onto the next page's address
      if (window.location.pathname !== page) return;
      const { lng, lat } = map.getCenter();
      history.replaceState(history.state, "", `#${map.getZoom().toFixed(2)}/${lat.toFixed(5)}/${lng.toFixed(5)}`);
    });

    function show(name: keyof Sources, data: FeatureCollection) {
      sources.current[name] = data;
      map.getSource<GeoJSONSource>(name)?.setData(data);
    }

    async function loadParcels() {
      const zoomed = map.getZoom() >= PARCEL_ZOOM;
      setZoomedIn(zoomed);
      if (!zoomed) return;
      const b = map.getBounds();
      // Longitudes pass ±180 where the world repeats; the API wants them inside it
      const box = [Math.max(b.getWest(), -180), b.getSouth(), Math.min(b.getEast(), 180), b.getNorth()];
      const request = ++newest;
      setStatus("Loading parcels…");
      try {
        const data = await api<FeatureCollection>(`/parcels?bbox=${box.map((n) => n.toFixed(5)).join(",")}`);
        if (!alive || request !== newest) return;
        show("parcels", data);
        setStatus("");
      } catch (error) {
        if (alive && request === newest) setStatus(`${(error as Error).message} Move the map to try again.`);
      }
    }

    // The zones and the heatmap's points load once; parcels load for each view, when zoomed in
    const failed = (error: Error) => alive && setStatus(error.message);
    api<FeatureCollection>("/parcels/zones").then((data) => alive && show("zones", data), failed);
    api<FeatureCollection>("/parcels?bbox=-180,-90,180,90&shape=point").then(
      (data) => alive && show("points", data),
      failed,
    );
    map.on("style.load", () => drawOverlays(map)); // the first style, and every theme switch
    map.on("load", loadParcels);
    map.on("moveend", loadParcels);

    map.on("click", "parcels-fill", (event) => {
      const feature = event.features?.[0];
      if (feature) pick({ ...(feature.properties as MapParcel), id: Number(feature.id) }, event.originalEvent.shiftKey);
    });
    map.on("mouseenter", "parcels-fill", () => {
      map.getCanvas().style.cursor = "pointer";
    });
    map.on("mouseleave", "parcels-fill", () => {
      map.getCanvas().style.cursor = "";
    });

    // The theme switch changes <html data-theme>; swap the basemap to match (a full swap redraws the overlays too)
    const observer = new MutationObserver(() => map.setStyle(STYLE[theme()], { diff: false }));
    observer.observe(document.documentElement, { attributeFilter: ["data-theme"] });

    return () => {
      alive = false;
      observer.disconnect();
      map.remove();
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map?.getLayer("parcels-selected")) return; // not drawn yet: addOverlays applies them
    map.setFilter("parcels-selected", isSelected(selectedId));
    map.setFilter("parcels-tray", inTray(trayIds));
  }, [selectedId, trayIds]);

  useEffect(() => {
    if (focus) mapRef.current?.flyTo({ center: focus, zoom: FOCUS_ZOOM }); // a jump, with reduced motion
  }, [focus]);

  return (
    <div className={styles.wrap}>
      <div ref={container} className={styles.map} />
      <div className={`panel ${styles.legend}`}>
        {zoomedIn ? (
          <>
            <h2>{LEGEND_TITLE}</h2>
            <ul>
              {CLASSES.map((c) => (
                <li key={c.value}>
                  <span className={styles.swatch} style={{ "--swatch": `var(${c.color})` } as CSSProperties} />
                  {SEVERITY_LABEL[c.value]}
                </li>
              ))}
              <li>
                <span className={`${styles.swatch} ${styles.clean}`} />
                No flags
              </li>
              <li>
                <span className={`${styles.swatch} ${styles.zone}`} />
                Restricted zone
              </li>
            </ul>
            <p className={`${styles.hint} ${styles.mouse}`}>
              Click a parcel for its summary; shift-click to select several.
            </p>
            <p className={`${styles.hint} ${styles.touch}`}>Tap a parcel for its summary.</p>
          </>
        ) : (
          <>
            <h2>Flagged parcels</h2>
            <span className={styles.ramp} />
            <p className={styles.rampScale}>
              <span>Fewer, milder</span>
              <span>More, severe</span>
            </p>
            <ul>
              <li>
                <span className={`${styles.swatch} ${styles.zone}`} />
                Restricted zone
              </li>
            </ul>
            <p className={styles.hint}>Zoom in to see each parcel.</p>
          </>
        )}
        <p role="status" className={styles.status}>
          {status}
        </p>
      </div>
    </div>
  );
}

/** The view saved in the URL hash (#zoom/lat/lon), or the start view when there is none or it is not valid. */
function savedView() {
  const [zoom, lat, lon] = window.location.hash.slice(1).split("/").map(Number);
  const valid = Math.abs(lat) <= 85 && Math.abs(lon) <= 180 && zoom >= 0; // false for NaN, so for any junk
  return valid ? { zoom, center: [lon, lat] as [number, number] } : START;
}

/** Add the sources and layers to the current style, in the theme's colours: over every basemap shape (roads,
 * buildings), under the place names drawn after them. */
function addOverlays(map: MapLibreMap, sources: Sources, selectedId: number | null, trayIds: number[]) {
  const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const text = css("--text");
  const zone = css("--zone");
  const [medium, high] = [css("--risk-medium"), css("--risk-high")];
  // ["match", property, "HIGH", value, "MEDIUM", value, …, otherwise]; MapLibre's types cannot follow the spread
  const byClass = (values: (c: (typeof CLASSES)[number]) => string | number, otherwise: string | number) => {
    const pairs = CLASSES.flatMap((c) => [c.value, values(c)]);
    return ["match", ["get", COLOR_BY], ...pairs, otherwise] as unknown as ExpressionSpecification;
  };
  const basemap = map.getStyle().layers;
  const labels = basemap[basemap.findLastIndex((layer) => layer.type !== "symbol") + 1]?.id;

  for (const [name, data] of Object.entries(sources)) map.addSource(name, { type: "geojson", data });
  const layers: LayerSpecification[] = [
    { id: "zones-fill", type: "fill", source: "zones", paint: { "fill-color": zone, "fill-opacity": 0.14 } },
    {
      id: "zones-line",
      type: "line",
      source: "zones",
      paint: { "line-color": zone, "line-width": 1.5, "line-dasharray": [3, 2] },
    },
    {
      id: "heat",
      type: "heatmap",
      source: "points",
      maxzoom: PARCEL_ZOOM + 1,
      paint: {
        "heatmap-weight": byClass((c) => c.heat, 0),
        "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 5, 8, 8, 10, 10, 12, PARCEL_ZOOM, 20],
        // Tuned by eye on the seeded data: zoomed out, each village is one spot; from zoom 10 the intensity climbs
        // (fewer parcels fall under each point's radius) so a village's worst corners stand out without saturating
        "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 8, 0.04, 10, 0.1, PARCEL_ZOOM, 0.2],
        "heatmap-color": [
          "interpolate",
          ["linear"],
          ["heatmap-density"],
          ...[0, rgba(medium, 0), 0.25, rgba(medium, 0.55), 0.6, rgba(high, 0.8), 1, high],
        ] as ExpressionSpecification,
        "heatmap-opacity": ["interpolate", ["linear"], ["zoom"], PARCEL_ZOOM, 0.9, PARCEL_ZOOM + 1, 0],
      },
    },
    {
      id: "parcels-fill",
      type: "fill",
      source: "parcels",
      minzoom: PARCEL_ZOOM,
      paint: { "fill-color": byClass((c) => css(c.color), rgba(text, 0.04)), "fill-opacity": 0.5 },
    },
    {
      id: "parcels-line",
      type: "line",
      source: "parcels",
      minzoom: PARCEL_ZOOM,
      paint: { "line-color": rgba(text, 0.35), "line-width": 0.6 },
    },
    // Selection is an outline in the text colour, never the gold accent, which is kept for actions (§12)
    {
      id: "parcels-tray",
      type: "line",
      source: "parcels",
      filter: inTray(trayIds),
      paint: { "line-color": text, "line-width": 2, "line-dasharray": [2, 1] },
    },
    {
      id: "parcels-selected",
      type: "line",
      source: "parcels",
      filter: isSelected(selectedId),
      paint: { "line-color": text, "line-width": 3 },
    },
  ];
  for (const layer of layers) map.addLayer(layer, labels);
}

/** "#f2aa2c" at the given opacity, for colours MapLibre must blend (it cannot read color-mix). */
function rgba(hex: string, alpha: number) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}
