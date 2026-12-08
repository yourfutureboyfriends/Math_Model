import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  faceNormal,
  greatCircleArc,
  latLonToVec3,
  projectPoint,
  rotatePoint,
  samplePaletteRgba,
  shadeFace,
} from '@/components/charts/Interactive3D.lib';
import { MacroGlobe3D, PhaseSpace3D, Surface3D } from '@/components/charts/Visuals3D';
import { NeuralGraph3D } from '@/components/charts/Neural3D';

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

describe('Interactive3D pure projection math & React visualizers', () => {
  it('computes accurate 3D rotations, projections, unit normals, lighting, and spherical arcs', () => {
    const r = rotatePoint({ x: 1, y: 0, z: 0 }, Math.PI / 2, 0);
    expect(Math.abs(r.x)).toBeLessThan(1e-6);
    expect(Math.abs(r.z - 1)).toBeLessThan(1e-6);

    const p = projectPoint({ x: 0, y: 0, z: 0 }, { yaw: 0, pitch: 0, zoom: 1, fov: 4 }, 400, 300);
    expect(p.sx).toBeCloseTo(200, 3);
    expect(p.visible).toBe(true);

    const n = faceNormal({ x: 0, y: 0, z: 0 }, { x: 1, y: 0, z: 0 }, { x: 0, y: 1, z: 0 });
    expect(Math.hypot(n.x, n.y, n.z)).toBeCloseTo(1, 5);
    expect(shadeFace(n)).toBeGreaterThan(0.4);

    const rgba = samplePaletteRgba(0.5, 'cyber', 1, 0.85);
    expect(rgba).toMatch(/^rgba\(\d+,\d+,\d+,0\.85\)$/);

    const nyc = latLonToVec3(40.7, -74.0, 1);
    expect(Math.hypot(nyc.x, nyc.y, nyc.z)).toBeCloseTo(1, 5);

    const arc = greatCircleArc({ lat: 40.7, lon: -74.0 }, { lat: 51.5, lon: -0.1 }, 16, 0.2);
    expect(arc).toHaveLength(17);
    const midRadius = Math.hypot(arc[8].x, arc[8].y, arc[8].z);
    expect(midRadius).toBeGreaterThan(1.15);
  });

  it('renders Surface3D, MacroGlobe3D, and PhaseSpace3D cleanly with HUD controls', () => {
    act(() => {
      root.render(
        <div>
          <Surface3D
            title="Test 3D Yield Surface"
            xLabels={['2Y', '5Y', '10Y']}
            yLabels={['US', 'DE']}
            zMatrix={[[4.2, 4.1, 4.3], [2.4, 2.3, 2.5]]}
            zUnit="%"
          />
          <MacroGlobe3D
            title="Test 3D Sovereign Globe"
            hubs={[
              { id: 'US', label: 'New York', lat: 40.7, lon: -74.0, value: 4.3, valueText: '4.30%', tone: 'accent' },
              { id: 'JP', label: 'Tokyo', lat: 35.7, lon: 139.7, value: 1.1, valueText: '1.10%', tone: 'positive' },
            ]}
            arcs={[{ fromId: 'US', toId: 'JP' }]}
          />
          <PhaseSpace3D
            title="Test 3D Regime Cube"
            points={[
              { label: 'Q1', x: 1, y: -0.5, z: -0.5 },
              { label: 'NOW', x: 0.4, y: 0.3, z: 0.2, regime: 'Expansion' },
            ]}
            xAxisLabel="Growth"
            yAxisLabel="Rates"
            zAxisLabel="Vol"
          />
          <NeuralGraph3D
            title="Test 3D Neural Brain"
            ariaLabel="Test 3D neural signal flow"
            layers={[
              { id: 'in', label: 'Inputs', x: -0.9, accent: 'cyan' },
              { id: 'out', label: 'Output', x: 0.9, accent: 'coral' },
            ]}
            nodes={[
              { id: 'n1', layerId: 'in', label: 'Yield Curve', pos: { x: -0.9, y: 0.2, z: 0 }, activation: 0.8, detail: 'z = +0.8' },
              { id: 'n2', layerId: 'out', label: 'Recession Prob', pos: { x: 0.9, y: 0, z: 0 }, activation: 0.42, tone: 'output', badge: '42.0%', detail: 'Calibrated 42%' },
            ]}
            edges={[{ from: 'n1', to: 'n2', signal: 0.6, weight: 0.9 }]}
          />
        </div>,
      );
    });

    expect(host.textContent).toContain('Test 3D Yield Surface');
    expect(host.textContent).toContain('Test 3D Sovereign Globe');
    expect(host.textContent).toContain('2 LIVE HUBS');
    expect(host.textContent).toContain('Test 3D Regime Cube');
    expect(host.textContent).toContain('Test 3D Neural Brain');
    expect(host.querySelectorAll('canvas')).toHaveLength(4);
  });
});
