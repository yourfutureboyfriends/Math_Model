import { geoCentroid } from 'd3-geo';
import { echarts } from '@/components/charts/echartsCore';
import { feature } from 'topojson-client';

export let world: Promise<Record<string, [number, number]>> | null = null;
export const WORLD = 'world-equal-earth';
/** Register the world map once; resolves to each country's centroid (lon, lat) by numeric id. */

/** Country id → display name, filled when the world map loads. */
let worldLabels: Record<string, string> | null = null;

export function loadWorld(): Promise<Record<string, [number, number]>> {
  world ??= fetch('/world-atlas/countries-50m.json').then((r) => r.json()).then((topo) => {
    const fc = feature(topo, topo.objects.countries) as unknown as GeoJSON.FeatureCollection;
    const centroids: Record<string, [number, number]> = {};
    fc.features = fc.features.filter((f) => String(f.id) !== '010').map((f) => {
      const id = String(f.id ?? f.properties?.name);
      centroids[id] = geoCentroid(f as never) as [number, number];
      return { ...f, properties: { name: id, label: (f.properties as { name?: string } | null)?.name ?? id } };
    });
    echarts.registerMap(WORLD, fc as never);
    worldLabels = Object.fromEntries(fc.features.map((f) => [f.properties!.name, f.properties!.label]));
    return centroids;
  }).catch((e) => { world = null; throw e; });
  return world;
}
export const countryLabel = (id: string): string => worldLabels?.[id] ?? id;
