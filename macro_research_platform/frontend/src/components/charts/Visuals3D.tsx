/**
 * Interactive 3D Institutional Data Visualizers (`Surface3D`, `MacroGlobe3D`, `PhaseSpace3D`).
 *
 * Built on a lightweight, HiDPI 60fps 3D perspective engine (`Interactive3D.lib.ts`) with:
 *   • Drag-to-orbit camera, scroll-to-zoom, auto-orbit toggle, and one-click camera presets (ISO / TOP / SIDE / RESET)
 *   • Real directional Lambertian + specular face lighting, glowing contour wireframes, and floor drop-grids
 *   • Live hover ray-picking tooltips & click-to-drill handlers
 *   • Automatic light/dark/terminal theme reactivity via `useChartTheme()` and `prefers-reduced-motion` safety
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Compass, Pause, Play, RotateCcw } from 'lucide-react';
import { alpha, useChartTheme } from '@/components/charts/EChart.lib';
import {
  CONTINENT_POLYLINES,
  type Camera3D,
  type ColorPalette3D,
  type Vec3,
  faceNormal,
  greatCircleArc,
  isCanvasDrawable,
  latLonToVec3,
  prefersReducedMotion,
  projectPoint,
  rotatePoint,
  samplePaletteRgba,
  shadeFace,
} from '@/components/charts/Interactive3D.lib';
import { fixedDp } from '@/lib/format';
import { cn } from '@/lib/utils';

const PRESETS: Record<'iso' | 'top' | 'side', Pick<Camera3D, 'yaw' | 'pitch' | 'zoom'>> = {
  iso: { yaw: -0.68, pitch: 0.52, zoom: 1.0 },
  top: { yaw: -0.25, pitch: 1.18, zoom: 1.02 },
  side: { yaw: -1.42, pitch: 0.24, zoom: 1.06 },
};

function useOrbitCamera(initial: Pick<Camera3D, 'yaw' | 'pitch' | 'zoom'>, autoSpinDefault: boolean) {
  const [cam, setCam] = useState<Camera3D>({ ...initial, fov: 4.4 });
  const [autoSpin, setAutoSpin] = useState(() => autoSpinDefault && !prefersReducedMotion());
  const dragging = useRef<{ x: number; y: number } | null>(null);
  const pointer = useRef<{ x: number; y: number } | null>(null);
  const camRef = useRef(cam);
  camRef.current = cam;

  const onPointerDown = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    dragging.current = { x: e.clientX, y: e.clientY };
    setAutoSpin(false);
  }, []);

  const onPointerMove = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    pointer.current = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    if (!dragging.current) return;
    const dx = e.clientX - dragging.current.x;
    const dy = e.clientY - dragging.current.y;
    dragging.current = { x: e.clientX, y: e.clientY };
    setCam((c) => ({
      ...c,
      yaw: c.yaw + dx * 0.008,
      pitch: Math.max(-1.35, Math.min(1.42, c.pitch + dy * 0.007)),
    }));
  }, []);

  const onPointerUp = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    if (dragging.current) {
      try { e.currentTarget.releasePointerCapture(e.pointerId); } catch { /* released */ }
    }
    dragging.current = null;
  }, []);

  const onPointerLeave = useCallback(() => {
    dragging.current = null;
    pointer.current = null;
  }, []);

  const onWheel = useCallback((e: React.WheelEvent<HTMLCanvasElement>) => {
    if (!e.ctrlKey && !e.shiftKey && Math.abs(e.deltaY) > 0) {
      // Allow zoom only when holding alt/shift or gentle wheel inside canvas without trapping page scroll
      return;
    }
    e.preventDefault();
    setCam((c) => ({
      ...c,
      zoom: Math.max(0.65, Math.min(1.85, c.zoom * (e.deltaY < 0 ? 1.07 : 0.93))),
    }));
  }, []);

  const reset = useCallback(() => {
    setCam({ ...initial, fov: 4.4 });
  }, [initial]);

  return {
    cam,
    setCam,
    camRef,
    autoSpin,
    setAutoSpin,
    pointer,
    handlers: { onPointerDown, onPointerMove, onPointerUp, onPointerLeave, onWheel },
    reset,
  };
}

// ═════════════════════════════════════════════════════════════════════════════
// 1. Surface3D — Lit Depth-Sorted 3D Mesh Surface (Yields, Vol Surfaces, Shocks)
// ═════════════════════════════════════════════════════════════════════════════
export interface Surface3DProps {
  title: string;
  subtitle?: string;
  xLabels: string[];
  yLabels: string[];
  /** Matrix [yIndex][xIndex] of Z values; null cells are skipped gracefully. */
  zMatrix: Array<Array<number | null>>;
  xTitle?: string;
  yTitle?: string;
  zUnit?: string;
  zDecimals?: number;
  palette?: ColorPalette3D;
  height?: number;
  className?: string;
  autoOrbit?: boolean;
}

interface HoverCell {
  xLabel: string;
  yLabel: string;
  z: number;
  sx: number;
  sy: number;
}

export function Surface3D({
  title,
  subtitle,
  xLabels,
  yLabels,
  zMatrix,
  xTitle = 'X',
  yTitle = 'Y',
  zUnit = '',
  zDecimals = 2,
  palette = 'cyber',
  height = 310,
  className,
  autoOrbit = true,
}: Surface3DProps) {
  const theme = useChartTheme();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [size, setSize] = useState({ w: 620, h: height });
  const [hover, setHover] = useState<HoverCell | null>(null);
  const initialCam = useMemo(() => ({ yaw: -0.68, pitch: 0.52, zoom: 1.0 }), []);
  const { cam, setCam, camRef, autoSpin, setAutoSpin, pointer, handlers, reset } = useOrbitCamera(initialCam, autoOrbit);

  const bounds = useMemo(() => {
    let min = Infinity;
    let max = -Infinity;
    for (const row of zMatrix) {
      for (const v of row) {
        if (typeof v === 'number' && Number.isFinite(v)) {
          if (v < min) min = v;
          if (v > max) max = v;
        }
      }
    }
    if (!Number.isFinite(min) || !Number.isFinite(max)) return { min: 0, max: 1, span: 1 };
    const span = Math.max(1e-6, max - min);
    return { min, max, span };
  }, [zMatrix]);

  useEffect(() => {
    const el = hostRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect && rect.width > 40) setSize({ w: Math.round(rect.width), h: height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [height]);

  useEffect(() => {
    if (!isCanvasDrawable()) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let rafId = 0;
    let running = true;

    const render = () => {
      if (!running) return;
      if (autoSpin) {
        camRef.current = { ...camRef.current, yaw: camRef.current.yaw + 0.0032 };
      }
      const c = camRef.current;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = size.w;
      const h = size.h;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const ny = yLabels.length;
      const nx = xLabels.length;
      if (nx < 2 || ny < 2) return;

      const toWorld = (ix: number, iy: number, zVal: number): Vec3 => {
        const x = (ix / (nx - 1)) * 2 - 1;
        const z = (iy / (ny - 1)) * 2 - 1;
        const yNorm = (zVal - bounds.min) / bounds.span;
        const y = -0.52 + yNorm * 1.18;
        return { x: x * 0.96, y, z: z * 0.96 };
      };

      const unitScale = Math.min(w, h) * 0.43;

      // 1. Floor holographic reference grid at y = -0.58
      const floorY = -0.58;
      ctx.lineWidth = 0.75;
      ctx.strokeStyle = alpha(theme.borderStrong, 0.32);
      for (let i = 0; i < nx; i++) {
        const x = ((i / (nx - 1)) * 2 - 1) * 0.96;
        const p0 = projectPoint({ x, y: floorY, z: -0.96 }, c, w, h, unitScale);
        const p1 = projectPoint({ x, y: floorY, z: 0.96 }, c, w, h, unitScale);
        ctx.beginPath();
        ctx.moveTo(p0.sx, p0.sy);
        ctx.lineTo(p1.sx, p1.sy);
        ctx.stroke();
      }
      for (let j = 0; j < ny; j++) {
        const z = ((j / (ny - 1)) * 2 - 1) * 0.96;
        const p0 = projectPoint({ x: -0.96, y: floorY, z }, c, w, h, unitScale);
        const p1 = projectPoint({ x: 0.96, y: floorY, z }, c, w, h, unitScale);
        ctx.beginPath();
        ctx.moveTo(p0.sx, p0.sy);
        ctx.lineTo(p1.sx, p1.sy);
        ctx.stroke();
      }

      // 2. Build depth-sorted lit quads
      interface Quad {
        pts: Array<{ sx: number; sy: number }>;
        depth: number;
        fill: string;
        stroke: string;
        cx: number;
        cy: number;
        ix: number;
        iy: number;
        zVal: number;
      }
      const quads: Quad[] = [];
      for (let iy = 0; iy < ny - 1; iy++) {
        for (let ix = 0; ix < nx - 1; ix++) {
          const z00 = zMatrix[iy]?.[ix];
          const z10 = zMatrix[iy]?.[ix + 1];
          const z11 = zMatrix[iy + 1]?.[ix + 1];
          const z01 = zMatrix[iy + 1]?.[ix];
          if (z00 == null || z10 == null || z11 == null || z01 == null) continue;
          const v00 = toWorld(ix, iy, z00);
          const v10 = toWorld(ix + 1, iy, z10);
          const v11 = toWorld(ix + 1, iy + 1, z11);
          const v01 = toWorld(ix, iy + 1, z01);

          const p00 = projectPoint(v00, c, w, h, unitScale);
          const p10 = projectPoint(v10, c, w, h, unitScale);
          const p11 = projectPoint(v11, c, w, h, unitScale);
          const p01 = projectPoint(v01, c, w, h, unitScale);

          const depth = (p00.depth + p10.depth + p11.depth + p01.depth) * 0.25;
          const nrm = faceNormal(v00, v10, v11);
          const shade = shadeFace(nrm);
          const zAvg = (z00 + z10 + z11 + z01) * 0.25;
          const t = (zAvg - bounds.min) / bounds.span;

          quads.push({
            pts: [p00, p10, p11, p01],
            depth,
            fill: samplePaletteRgba(t, palette, shade, 0.88),
            stroke: samplePaletteRgba(Math.min(1, t + 0.14), palette, 1.15, 0.55),
            cx: (p00.sx + p10.sx + p11.sx + p01.sx) * 0.25,
            cy: (p00.sy + p10.sy + p11.sy + p01.sy) * 0.25,
            ix,
            iy,
            zVal: zAvg,
          });
        }
      }

      // Painter's algorithm: farthest first (lowest rotated z is farther away)
      quads.sort((a, b) => a.depth - b.depth);

      for (const q of quads) {
        ctx.beginPath();
        ctx.moveTo(q.pts[0].sx, q.pts[0].sy);
        ctx.lineTo(q.pts[1].sx, q.pts[1].sy);
        ctx.lineTo(q.pts[2].sx, q.pts[2].sy);
        ctx.lineTo(q.pts[3].sx, q.pts[3].sy);
        ctx.closePath();
        ctx.fillStyle = q.fill;
        ctx.fill();
        ctx.lineWidth = 0.7;
        ctx.strokeStyle = q.stroke;
        ctx.stroke();
      }

      // 3. Axis ticks along front edges + vertical Z axis
      ctx.font = `500 9.5px ${theme.mono}`;
      ctx.fillStyle = alpha(theme.text, 0.86);
      ctx.textAlign = 'center';
      const xStep = Math.max(1, Math.ceil(nx / 6));
      for (let i = 0; i < nx; i += xStep) {
        const x = ((i / (nx - 1)) * 2 - 1) * 0.96;
        const p = projectPoint({ x, y: floorY - 0.06, z: 1.08 }, c, w, h, unitScale);
        ctx.fillText(xLabels[i], p.sx, p.sy);
      }
      const yStep = Math.max(1, Math.ceil(ny / 5));
      for (let j = 0; j < ny; j += yStep) {
        const z = ((j / (ny - 1)) * 2 - 1) * 0.96;
        const p = projectPoint({ x: 1.12, y: floorY - 0.04, z }, c, w, h, unitScale);
        ctx.fillText(yLabels[j], p.sx, p.sy);
      }

      // Vertical Z axis pillar on back-left corner
      const zBot = projectPoint({ x: -1.04, y: -0.54, z: -1.04 }, c, w, h, unitScale);
      const zTop = projectPoint({ x: -1.04, y: 0.72, z: -1.04 }, c, w, h, unitScale);
      ctx.strokeStyle = alpha(theme.accent, 0.55);
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(zBot.sx, zBot.sy);
      ctx.lineTo(zTop.sx, zTop.sy);
      ctx.stroke();

      ctx.textAlign = 'right';
      for (const frac of [0, 0.5, 1]) {
        const val = bounds.min + frac * bounds.span;
        const pt = projectPoint({ x: -1.12, y: -0.52 + frac * 1.18, z: -1.04 }, c, w, h, unitScale);
        ctx.fillText(`${fixedDp(val, zDecimals)}${zUnit}`, pt.sx, pt.sy + 3);
      }

      // 4. Hover ray-picking (nearest mesh vertex)
      if (pointer.current) {
        const { x: mx, y: my } = pointer.current;
        let best: HoverCell | null = null;
        let bestDist = 28;
        for (let iy = 0; iy < ny; iy++) {
          for (let ix = 0; ix < nx; ix++) {
            const zv = zMatrix[iy]?.[ix];
            if (zv == null) continue;
            const p = projectPoint(toWorld(ix, iy, zv), c, w, h, unitScale);
            const d = Math.hypot(p.sx - mx, p.sy - my);
            if (d < bestDist) {
              bestDist = d;
              best = { xLabel: xLabels[ix], yLabel: yLabels[iy], z: zv, sx: p.sx, sy: p.sy };
            }
          }
        }
        if (best) {
          // Glowing beacon dot on surface
          ctx.beginPath();
          ctx.arc(best.sx, best.sy, 6.5, 0, Math.PI * 2);
          ctx.fillStyle = alpha(theme.accent, 0.28);
          ctx.fill();
          ctx.beginPath();
          ctx.arc(best.sx, best.sy, 3.2, 0, Math.PI * 2);
          ctx.fillStyle = '#ffffff';
          ctx.fill();
          ctx.strokeStyle = theme.accent;
          ctx.lineWidth = 1.5;
          ctx.stroke();
        }
        setHover((prev) => {
          if (!prev && !best) return prev;
          if (prev && best && prev.xLabel === best.xLabel && prev.yLabel === best.yLabel && Math.abs(prev.sx - best.sx) < 1) {
            return prev;
          }
          return best;
        });
      } else {
        setHover((prev) => (prev ? null : prev));
      }

      if (autoSpin) {
        rafId = requestAnimationFrame(render);
      }
    };

    render();
    return () => {
      running = false;
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [autoSpin, bounds, cam, camRef, palette, pointer, size, theme, xLabels, yLabels, zDecimals, zMatrix, zUnit]);

  return (
    <div ref={hostRef} className={cn('stage-3d-shell select-none', className)}>
      {/* Top HUD Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-border/60 bg-surface-1/60 backdrop-blur-md">
        <div className="flex items-center gap-2 min-w-0">
          <span className="fx-beacon fx-beacon-cyan" aria-hidden="true" />
          <span className="text-[11px] font-semibold uppercase tracking-wider text-text-primary truncate">{title}</span>
          {subtitle && <span className="text-[10px] text-text-tertiary truncate hidden sm:inline">· {subtitle}</span>}
        </div>
        <div className="flex items-center gap-1">
          {(['iso', 'top', 'side'] as const).map((p) => (
            <button
              key={p}
              type="button"
              className="stage-3d-btn"
              onClick={() => { setAutoSpin(false); setCam((c) => ({ ...c, ...PRESETS[p] })); }}
            >
              {p.toUpperCase()}
            </button>
          ))}
          <button
            type="button"
            className="stage-3d-btn"
            data-active={autoSpin}
            onClick={() => setAutoSpin((v) => !v)}
            title={autoSpin ? 'Pause 3D orbit' : 'Auto-orbit 3D surface'}
            aria-label={autoSpin ? 'Pause 3D orbit' : 'Auto-orbit 3D surface'}
          >
            {autoSpin ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
          </button>
          <button
            type="button"
            className="stage-3d-btn"
            onClick={reset}
            title="Reset 3D camera"
            aria-label="Reset 3D camera"
          >
            <RotateCcw className="w-3 h-3" />
          </button>
        </div>
      </div>

      {/* 3D Canvas Viewport */}
      <div className="relative" style={{ height }}>
        <canvas
          ref={canvasRef}
          className="w-full h-full cursor-grab active:cursor-grabbing block"
          style={{ width: '100%', height }}
          aria-label={title}
          role="img"
          {...handlers}
        />

        {/* Axis metadata pills */}
        <div className="pointer-events-none absolute bottom-2 left-2.5 flex items-center gap-1.5 flex-wrap">
          <span className="stage-3d-hud-chip">
            <Compass className="w-3 h-3 text-bloomberg" />
            Drag to orbit
          </span>
          <span className="stage-3d-hud-chip font-mono">
            {xTitle} × {yTitle}
          </span>
        </div>

        {/* Scale Legend */}
        <div className="pointer-events-none absolute bottom-2 right-2.5 flex items-center gap-2 stage-3d-hud-chip font-mono">
          <span>{fixedDp(bounds.min, zDecimals)}{zUnit}</span>
          <span
            className="inline-block w-14 h-2 rounded-full"
            style={{
              background: `linear-gradient(90deg, ${samplePaletteRgba(0, palette, 1, 1)}, ${samplePaletteRgba(0.5, palette, 1, 1)}, ${samplePaletteRgba(1, palette, 1, 1)})`,
            }}
          />
          <span>{fixedDp(bounds.max, zDecimals)}{zUnit}</span>
        </div>

        {/* Live Ray-Picked Hover Readout */}
        {hover && (
          <div
            className="pointer-events-none absolute z-10 px-2.5 py-1.5 rounded-lg border border-bloomberg/50 bg-surface-1/90 backdrop-blur-md shadow-xl text-[11px] font-mono"
            style={{
              left: Math.min(size.w - 165, Math.max(10, hover.sx + 12)),
              top: Math.max(10, hover.sy - 46),
            }}
          >
            <div className="text-[10px] text-text-tertiary">{yTitle}: <span className="text-text-primary font-semibold">{hover.yLabel}</span></div>
            <div className="text-[10px] text-text-tertiary">{xTitle}: <span className="text-text-primary font-semibold">{hover.xLabel}</span></div>
            <div className="text-xs font-bold text-bloomberg mt-0.5">{fixedDp(hover.z, zDecimals)}{zUnit}</div>
          </div>
        )}
      </div>
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// 2. MacroGlobe3D — Interactive 3D Holographic Global Sovereign & Market Globe
// ═════════════════════════════════════════════════════════════════════════════
export interface GlobeHub {
  id: string;
  label: string;
  sublabel?: string;
  lat: number;
  lon: number;
  /** Primary metric displayed in tooltip & encoded in beacon height. */
  value: number;
  /** Optional formatted display value (e.g., "4.28%" or "+1.24%"). */
  valueText: string;
  /** Tone for beacon color ('positive' | 'negative' | 'accent' | 'neutral'). */
  tone?: 'positive' | 'negative' | 'accent' | 'neutral';
  /** Optional ticker or action key when clicked. */
  symbol?: string;
}

export interface MacroGlobe3DProps {
  title: string;
  subtitle?: string;
  hubs: GlobeHub[];
  arcs?: Array<{ fromId: string; toId: string }>;
  height?: number;
  className?: string;
  onSelectHub?: (hub: GlobeHub) => void;
}

export function MacroGlobe3D({
  title,
  subtitle,
  hubs,
  arcs = [],
  height = 320,
  className,
  onSelectHub,
}: MacroGlobe3DProps) {
  const theme = useChartTheme();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [size, setSize] = useState({ w: 620, h: height });
  const [hovered, setHovered] = useState<{ hub: GlobeHub; sx: number; sy: number } | null>(null);
  const initialCam = useMemo(() => ({ yaw: 0.45, pitch: 0.28, zoom: 1.05 }), []);
  const { cam, camRef, autoSpin, setAutoSpin, pointer, handlers, reset } = useOrbitCamera(initialCam, true);

  const hubMap = useMemo(() => new Map(hubs.map((h) => [h.id, h])), [hubs]);
  const arcCurves = useMemo(() => {
    const out: Array<{ pts: Vec3[]; key: string }> = [];
    for (const a of arcs) {
      const f = hubMap.get(a.fromId);
      const t = hubMap.get(a.toId);
      if (f && t) out.push({ pts: greatCircleArc(f, t, 22, 0.22), key: `${a.fromId}-${a.toId}` });
    }
    return out;
  }, [arcs, hubMap]);

  useEffect(() => {
    const el = hostRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect && rect.width > 40) setSize({ w: Math.round(rect.width), h: height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [height]);

  useEffect(() => {
    if (!isCanvasDrawable()) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let rafId = 0;
    let running = true;
    let tick = 0;

    const render = () => {
      if (!running) return;
      tick += 0.018;
      if (autoSpin) {
        camRef.current = { ...camRef.current, yaw: camRef.current.yaw + 0.0042 };
      }
      const c = camRef.current;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = size.w;
      const h = size.h;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const radiusPx = Math.min(w, h) * 0.38 * c.zoom;
      const cx = w * 0.5;
      const cy = h * 0.52;

      // 1. Atmospheric outer halo
      const halo = ctx.createRadialGradient(cx, cy, radiusPx * 0.72, cx, cy, radiusPx * 1.24);
      halo.addColorStop(0, alpha(theme.series[0], 0.16));
      halo.addColorStop(0.6, alpha(theme.series[0], 0.06));
      halo.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = halo;
      ctx.beginPath();
      ctx.arc(cx, cy, radiusPx * 1.24, 0, Math.PI * 2);
      ctx.fill();

      // 2. Sphere core shading
      const sphereGrad = ctx.createRadialGradient(
        cx - radiusPx * 0.32,
        cy - radiusPx * 0.34,
        radiusPx * 0.08,
        cx,
        cy,
        radiusPx,
      );
      sphereGrad.addColorStop(0, alpha(theme.series[0], 0.24));
      sphereGrad.addColorStop(0.65, alpha(theme.surface1, 0.88));
      sphereGrad.addColorStop(1, alpha(theme.surface, 0.96));
      ctx.fillStyle = sphereGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, radiusPx, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = alpha(theme.series[0], 0.42);
      ctx.lineWidth = 1.2;
      ctx.stroke();

      const projectSphere = (p: Vec3) => {
        const r = rotatePoint(p, c.yaw, c.pitch);
        return { sx: cx + r.x * radiusPx, sy: cy - r.y * radiusPx, z: r.z };
      };

      // 3. Graticule (lat/lon wireframe on front hemisphere)
      ctx.lineWidth = 0.6;
      ctx.strokeStyle = alpha(theme.borderStrong, 0.34);
      for (let lat = -60; lat <= 60; lat += 30) {
        ctx.beginPath();
        let pen = false;
        for (let lon = -180; lon <= 180; lon += 10) {
          const pt = projectSphere(latLonToVec3(lat, lon, 1));
          if (pt.z >= -0.05) {
            if (!pen) { ctx.moveTo(pt.sx, pt.sy); pen = true; } else ctx.lineTo(pt.sx, pt.sy);
          } else {
            pen = false;
          }
        }
        ctx.stroke();
      }
      for (let lon = -180; lon < 180; lon += 30) {
        ctx.beginPath();
        let pen = false;
        for (let lat = -80; lat <= 80; lat += 8) {
          const pt = projectSphere(latLonToVec3(lat, lon, 1));
          if (pt.z >= -0.05) {
            if (!pen) { ctx.moveTo(pt.sx, pt.sy); pen = true; } else ctx.lineTo(pt.sx, pt.sy);
          } else {
            pen = false;
          }
        }
        ctx.stroke();
      }

      // 4. Holographic continent outlines
      ctx.lineWidth = 1.15;
      ctx.strokeStyle = alpha(theme.series[0], 0.68);
      for (const poly of CONTINENT_POLYLINES) {
        ctx.beginPath();
        let pen = false;
        for (const [lat, lon] of poly) {
          const pt = projectSphere(latLonToVec3(lat, lon, 1.003));
          if (pt.z >= -0.02) {
            if (!pen) { ctx.moveTo(pt.sx, pt.sy); pen = true; } else ctx.lineTo(pt.sx, pt.sy);
          } else {
            pen = false;
          }
        }
        ctx.stroke();
      }

      // 5. Animated capital-flow great-circle arcs
      for (const arc of arcCurves) {
        ctx.beginPath();
        let pen = false;
        const visiblePts: Array<{ sx: number; sy: number; z: number }> = [];
        for (const v of arc.pts) {
          const pt = projectSphere(v);
          visiblePts.push(pt);
          if (pt.z > -0.1) {
            if (!pen) { ctx.moveTo(pt.sx, pt.sy); pen = true; } else ctx.lineTo(pt.sx, pt.sy);
          } else {
            pen = false;
          }
        }
        ctx.strokeStyle = alpha(theme.accent, 0.42);
        ctx.lineWidth = 1.2;
        ctx.stroke();

        // Moving photon pulse along arc
        const pulseIdx = Math.floor(((tick * 0.45) % 1) * (visiblePts.length - 1));
        const pp = visiblePts[pulseIdx];
        if (pp && pp.z > 0) {
          ctx.beginPath();
          ctx.arc(pp.sx, pp.sy, 2.6, 0, Math.PI * 2);
          ctx.fillStyle = theme.accent;
          ctx.fill();
        }
      }

      // 6. Sovereign / Market Hub Beacons
      const maxAbs = Math.max(1, ...hubs.map((hub) => Math.abs(hub.value)));
      let bestHover: { hub: GlobeHub; sx: number; sy: number } | null = null;
      let bestDist = 26;

      const sortedHubs = hubs
        .map((hub) => {
          const base = projectSphere(latLonToVec3(hub.lat, hub.lon, 1.005));
          const lift = 1.06 + (Math.abs(hub.value) / maxAbs) * 0.24;
          const tip = projectSphere(latLonToVec3(hub.lat, hub.lon, lift));
          return { hub, base, tip };
        })
        .sort((a, b) => a.base.z - b.base.z);

      for (const { hub, base, tip } of sortedHubs) {
        if (base.z < -0.05) continue;
        const toneColor =
          hub.tone === 'positive'
            ? theme.green
            : hub.tone === 'negative'
              ? theme.red
              : hub.tone === 'accent'
                ? theme.accent
                : theme.series[0];

        // Vertical glowing telemetry pillar
        ctx.strokeStyle = alpha(toneColor, 0.85);
        ctx.lineWidth = 2.2;
        ctx.beginPath();
        ctx.moveTo(base.sx, base.sy);
        ctx.lineTo(tip.sx, tip.sy);
        ctx.stroke();

        // Base ring
        ctx.beginPath();
        ctx.arc(base.sx, base.sy, 4.5, 0, Math.PI * 2);
        ctx.fillStyle = alpha(toneColor, 0.25);
        ctx.fill();

        // Tip orb
        ctx.beginPath();
        ctx.arc(tip.sx, tip.sy, 3.6, 0, Math.PI * 2);
        ctx.fillStyle = toneColor;
        ctx.fill();
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1;
        ctx.stroke();

        // Crisp hub label on front-facing nodes
        if (base.z > 0.22) {
          ctx.font = `600 9.5px ${theme.mono}`;
          ctx.fillStyle = theme.textStrong;
          ctx.textAlign = 'left';
          ctx.fillText(`${hub.label} ${hub.valueText}`, tip.sx + 6, tip.sy + 3);
        }

        if (pointer.current) {
          const d = Math.hypot(tip.sx - pointer.current.x, tip.sy - pointer.current.y);
          const dBase = Math.hypot(base.sx - pointer.current.x, base.sy - pointer.current.y);
          const minD = Math.min(d, dBase);
          if (minD < bestDist) {
            bestDist = minD;
            bestHover = { hub, sx: tip.sx, sy: tip.sy };
          }
        }
      }

      setHovered((prev) => {
        if (!prev && !bestHover) return prev;
        if (prev && bestHover && prev.hub.id === bestHover.hub.id && Math.abs(prev.sx - bestHover.sx) < 1) {
          return prev;
        }
        return bestHover;
      });

      if (autoSpin || arcCurves.length > 0) {
        rafId = requestAnimationFrame(render);
      }
    };

    render();
    return () => {
      running = false;
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [arcCurves, autoSpin, cam, camRef, hubs, pointer, size, theme]);

  return (
    <div ref={hostRef} className={cn('stage-3d-shell select-none', className)}>
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-border/60 bg-surface-1/60 backdrop-blur-md">
        <div className="flex items-center gap-2 min-w-0">
          <span className="fx-beacon" aria-hidden="true" />
          <span className="text-[11px] font-semibold uppercase tracking-wider text-text-primary truncate">{title}</span>
          {subtitle && <span className="text-[10px] text-text-tertiary truncate hidden sm:inline">· {subtitle}</span>}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            className="stage-3d-btn"
            data-active={autoSpin}
            onClick={() => setAutoSpin((v) => !v)}
            title={autoSpin ? 'Pause globe rotation' : 'Rotate 3D globe'}
            aria-label={autoSpin ? 'Pause globe rotation' : 'Rotate 3D globe'}
          >
            {autoSpin ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
          </button>
          <button type="button" className="stage-3d-btn" onClick={reset} title="Reset globe view" aria-label="Reset globe view">
            <RotateCcw className="w-3 h-3" />
          </button>
        </div>
      </div>

      <div className="relative" style={{ height }}>
        <canvas
          ref={canvasRef}
          className="w-full h-full cursor-grab active:cursor-grabbing block"
          style={{ width: '100%', height }}
          aria-label={title}
          role="img"
          onClick={() => { if (hovered && onSelectHub) onSelectHub(hovered.hub); }}
          {...handlers}
        />

        <div className="pointer-events-none absolute bottom-2 left-2.5 flex items-center gap-1.5">
          <span className="stage-3d-hud-chip">
            <Compass className="w-3 h-3 text-bloomberg" />
            Drag to spin globe{onSelectHub ? ' · Click hub to inspect' : ''}
          </span>
        </div>

        <div className="pointer-events-none absolute bottom-2 right-2.5 stage-3d-hud-chip font-mono">
          {hubs.length} LIVE HUBS
        </div>

        {hovered && (
          <div
            className="pointer-events-none absolute z-10 px-2.5 py-1.5 rounded-lg border border-bloomberg/55 bg-surface-1/92 backdrop-blur-md shadow-xl text-[11px] font-mono"
            style={{
              left: Math.min(size.w - 175, Math.max(10, hovered.sx + 12)),
              top: Math.max(10, hovered.sy - 48),
            }}
          >
            <div className="font-semibold text-text-primary">{hovered.hub.label}</div>
            {hovered.hub.sublabel && <div className="text-[10px] text-text-tertiary">{hovered.hub.sublabel}</div>}
            <div className="text-xs font-bold text-bloomberg mt-0.5">{hovered.hub.valueText}</div>
          </div>
        )}
      </div>
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════════════
// 3. PhaseSpace3D — Interactive 3D Macro Regime & Risk State-Space Cube
// ═════════════════════════════════════════════════════════════════════════════
export interface PhasePoint3D {
  label: string;
  x: number;
  y: number;
  z: number;
  regime?: string;
}

export interface PhaseSpace3DProps {
  title: string;
  subtitle?: string;
  points: PhasePoint3D[];
  xAxisLabel: string;
  yAxisLabel: string;
  zAxisLabel: string;
  height?: number;
  className?: string;
}

export function PhaseSpace3D({
  title,
  subtitle,
  points,
  xAxisLabel,
  yAxisLabel,
  zAxisLabel,
  height = 290,
  className,
}: PhaseSpace3DProps) {
  const theme = useChartTheme();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [size, setSize] = useState({ w: 540, h: height });
  const [hovered, setHovered] = useState<{ pt: PhasePoint3D; sx: number; sy: number } | null>(null);
  const initialCam = useMemo(() => ({ yaw: -0.62, pitch: 0.44, zoom: 1.0 }), []);
  const { cam, setCam, camRef, autoSpin, setAutoSpin, pointer, handlers, reset } = useOrbitCamera(initialCam, true);

  const ext = useMemo(() => {
    const maxAbs = Math.max(
      1.5,
      ...points.map((p) => Math.max(Math.abs(p.x), Math.abs(p.y), Math.abs(p.z))),
    );
    return maxAbs;
  }, [points]);

  useEffect(() => {
    const el = hostRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect && rect.width > 40) setSize({ w: Math.round(rect.width), h: height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [height]);

  useEffect(() => {
    if (!isCanvasDrawable()) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let rafId = 0;
    let running = true;

    const render = () => {
      if (!running) return;
      if (autoSpin) {
        camRef.current = { ...camRef.current, yaw: camRef.current.yaw + 0.0038 };
      }
      const c = camRef.current;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = size.w;
      const h = size.h;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const unitScale = Math.min(w, h) * 0.42;
      const pr = (v: Vec3) => projectPoint(v, c, w, h, unitScale);

      // 1. Wireframe cube [-0.85, 0.85]^3
      const s = 0.85;
      const corners: Vec3[] = [
        { x: -s, y: -s, z: -s }, { x: s, y: -s, z: -s }, { x: s, y: -s, z: s }, { x: -s, y: -s, z: s },
        { x: -s, y: s, z: -s }, { x: s, y: s, z: -s }, { x: s, y: s, z: s }, { x: -s, y: s, z: s },
      ];
      const edges: Array<[number, number]> = [
        [0, 1], [1, 2], [2, 3], [3, 0],
        [4, 5], [5, 6], [6, 7], [7, 4],
        [0, 4], [1, 5], [2, 6], [3, 7],
      ];
      ctx.strokeStyle = alpha(theme.borderStrong, 0.38);
      ctx.lineWidth = 0.9;
      for (const [i, j] of edges) {
        const a = pr(corners[i]);
        const b = pr(corners[j]);
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.lineTo(b.sx, b.sy);
        ctx.stroke();
      }

      // 2. Central zero axes (Growth X, Inflation Y, Liquidity/Vol Z)
      const axes: Array<{ a: Vec3; b: Vec3; label: string; color: string }> = [
        { a: { x: -s, y: 0, z: 0 }, b: { x: s, y: 0, z: 0 }, label: xAxisLabel, color: theme.green },
        { a: { x: 0, y: -s, z: 0 }, b: { x: 0, y: s, z: 0 }, label: yAxisLabel, color: theme.accent },
        { a: { x: 0, y: 0, z: -s }, b: { x: 0, y: 0, z: s }, label: zAxisLabel, color: theme.series[0] },
      ];
      ctx.font = `600 9.5px ${theme.mono}`;
      for (const ax of axes) {
        const p0 = pr(ax.a);
        const p1 = pr(ax.b);
        ctx.strokeStyle = alpha(ax.color, 0.52);
        ctx.lineWidth = 1.25;
        ctx.beginPath();
        ctx.moveTo(p0.sx, p0.sy);
        ctx.lineTo(p1.sx, p1.sy);
        ctx.stroke();
        ctx.fillStyle = ax.color;
        ctx.textAlign = 'center';
        ctx.fillText(ax.label, p1.sx, p1.sy - 6);
      }

      // 3. Trajectory Ribbon + Floor Shadow + Pulsing Current State Orb
      const norm = (p: PhasePoint3D): Vec3 => ({
        x: Math.max(-s, Math.min(s, (p.x / ext) * s)),
        y: Math.max(-s, Math.min(s, (p.y / ext) * s)),
        z: Math.max(-s, Math.min(s, (p.z / ext) * s)),
      });

      const projPts = points.map((pt) => {
        const v = norm(pt);
        return { pt, v, p: pr(v), floor: pr({ x: v.x, y: -s, z: v.z }) };
      });

      // Floor projection ribbon
      if (projPts.length > 1) {
        ctx.strokeStyle = alpha(theme.series[0], 0.22);
        ctx.lineWidth = 1.1;
        ctx.beginPath();
        projPts.forEach((item, idx) => {
          if (idx === 0) ctx.moveTo(item.floor.sx, item.floor.sy);
          else ctx.lineTo(item.floor.sx, item.floor.sy);
        });
        ctx.stroke();
      }

      // 3D trajectory segments colored chronologically
      for (let i = 1; i < projPts.length; i++) {
        const t = i / Math.max(1, projPts.length - 1);
        ctx.strokeStyle = samplePaletteRgba(t, 'cyber', 1.05, 0.38 + t * 0.58);
        ctx.lineWidth = 1.5 + t * 1.8;
        ctx.beginPath();
        ctx.moveTo(projPts[i - 1].p.sx, projPts[i - 1].p.sy);
        ctx.lineTo(projPts[i].p.sx, projPts[i].p.sy);
        ctx.stroke();
      }

      // Nodes & Hover detection
      let bestHover: { pt: PhasePoint3D; sx: number; sy: number } | null = null;
      let bestDist = 22;
      projPts.forEach((item, idx) => {
        const isLast = idx === projPts.length - 1;
        const t = idx / Math.max(1, projPts.length - 1);
        if (isLast) {
          // Drop stem to floor
          ctx.setLineDash([3, 3]);
          ctx.strokeStyle = alpha(theme.accent, 0.5);
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(item.p.sx, item.p.sy);
          ctx.lineTo(item.floor.sx, item.floor.sy);
          ctx.stroke();
          ctx.setLineDash([]);

          // Glowing current state orb
          ctx.beginPath();
          ctx.arc(item.p.sx, item.p.sy, 10, 0, Math.PI * 2);
          ctx.fillStyle = alpha(theme.accent, 0.25);
          ctx.fill();
          ctx.beginPath();
          ctx.arc(item.p.sx, item.p.sy, 4.8, 0, Math.PI * 2);
          ctx.fillStyle = theme.accent;
          ctx.fill();
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 1.4;
          ctx.stroke();
        } else {
          ctx.beginPath();
          ctx.arc(item.p.sx, item.p.sy, 2.2 + t * 1.2, 0, Math.PI * 2);
          ctx.fillStyle = samplePaletteRgba(t, 'cyber', 1.1, 0.85);
          ctx.fill();
        }

        if (pointer.current) {
          const d = Math.hypot(item.p.sx - pointer.current.x, item.p.sy - pointer.current.y);
          if (d < bestDist) {
            bestDist = d;
            bestHover = { pt: item.pt, sx: item.p.sx, sy: item.p.sy };
          }
        }
      });

      setHovered((prev) => {
        if (!prev && !bestHover) return prev;
        if (prev && bestHover && prev.pt.label === bestHover.pt.label) return prev;
        return bestHover;
      });

      if (autoSpin) {
        rafId = requestAnimationFrame(render);
      }
    };

    render();
    return () => {
      running = false;
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [autoSpin, cam, camRef, ext, pointer, points, size, theme, xAxisLabel, yAxisLabel, zAxisLabel]);

  return (
    <div ref={hostRef} className={cn('stage-3d-shell select-none', className)}>
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-border/60 bg-surface-1/60 backdrop-blur-md">
        <div className="flex items-center gap-2 min-w-0">
          <span className="fx-beacon fx-beacon-amber" aria-hidden="true" />
          <span className="text-[11px] font-semibold uppercase tracking-wider text-text-primary truncate">{title}</span>
          {subtitle && <span className="text-[10px] text-text-tertiary truncate hidden sm:inline">· {subtitle}</span>}
        </div>
        <div className="flex items-center gap-1">
          {(['iso', 'top', 'side'] as const).map((p) => (
            <button
              key={p}
              type="button"
              className="stage-3d-btn"
              onClick={() => { setAutoSpin(false); setCam((c) => ({ ...c, ...PRESETS[p] })); }}
            >
              {p.toUpperCase()}
            </button>
          ))}
          <button
            type="button"
            className="stage-3d-btn"
            data-active={autoSpin}
            onClick={() => setAutoSpin((v) => !v)}
            aria-label={autoSpin ? 'Pause orbit' : 'Auto orbit'}
          >
            {autoSpin ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
          </button>
          <button type="button" className="stage-3d-btn" onClick={reset} aria-label="Reset camera">
            <RotateCcw className="w-3 h-3" />
          </button>
        </div>
      </div>

      <div className="relative" style={{ height }}>
        <canvas
          ref={canvasRef}
          className="w-full h-full cursor-grab active:cursor-grabbing block"
          style={{ width: '100%', height }}
          aria-label={title}
          role="img"
          {...handlers}
        />

        <div className="pointer-events-none absolute bottom-2 left-2.5 flex items-center gap-1.5">
          <span className="stage-3d-hud-chip">
            <Compass className="w-3 h-3 text-bloomberg" />
            3D State-Space · Drag to orbit
          </span>
        </div>

        {hovered && (
          <div
            className="pointer-events-none absolute z-10 px-2.5 py-1.5 rounded-lg border border-bloomberg/55 bg-surface-1/92 backdrop-blur-md shadow-xl text-[11px] font-mono"
            style={{
              left: Math.min(size.w - 175, Math.max(10, hovered.sx + 12)),
              top: Math.max(10, hovered.sy - 56),
            }}
          >
            <div className="font-semibold text-text-primary">{hovered.pt.label}{hovered.pt.regime ? ` · ${hovered.pt.regime}` : ''}</div>
            <div className="text-[10px] text-text-secondary">
              {xAxisLabel}: {fixedDp(hovered.pt.x, 2)} · {yAxisLabel}: {fixedDp(hovered.pt.y, 2)} · {zAxisLabel}: {fixedDp(hovered.pt.z, 2)}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
