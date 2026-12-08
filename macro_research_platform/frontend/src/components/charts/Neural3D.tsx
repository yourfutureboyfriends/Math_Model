/**
 * Interactive 3D Neural Network Architecture & Live Signal-Propagation Visualizer (`NeuralGraph3D`).
 *
 * Renders multi-layer neural networks in true 3D perspective space on a HiDPI 60fps canvas:
 *   • Translucent glowing 3D layer planes with perspective floor grid & stage labels
 *   • Depth-sorted synaptic fibers colored by excitatory (cyan/blue) vs inhibitory (amber/coral)
 *     or attention (violet/gold) signal polarity, with width & opacity driven by real measured values
 *   • Animated travelling photon pulses whose speed & brightness scale with live signal magnitude
 *   • Glowing glass-sphere neurons with concentric activation halos
 *   • Full drag-to-orbit camera, camera presets (ISO / FRONT / TOP / SIDE), live hover ray-picking
 *     telemetry HUD, and click-to-isolate synaptic pathway tracing
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Compass, Cpu, Pause, Play, RotateCcw, Sparkles } from 'lucide-react';
import { alpha, useChartTheme } from '@/components/charts/EChart.lib';
import {
  type Camera3D,
  type Vec3,
  isCanvasDrawable,
  prefersReducedMotion,
  projectPoint,
} from '@/components/charts/Interactive3D.lib';
import { fixedDp } from '@/lib/format';
import { cn } from '@/lib/utils';

export interface NeuralLayer3D {
  id: string;
  label: string;
  /** X coordinate along the forward pipeline in [-1.15, 1.15]. */
  x: number;
  accent?: 'cyan' | 'amber' | 'violet' | 'emerald' | 'coral';
}

export interface NeuralNode3D {
  id: string;
  layerId: string;
  label: string;
  /** World 3D coordinates (x matches layer, y in [-0.75, 0.75], z in [-0.65, 0.65]). */
  pos: Vec3;
  /** Activation or magnitude in [-1, 1] (or [0, 1] for probabilities). */
  activation: number;
  /** Visual radius scale (0.6..2.2). */
  size?: number;
  /** Color polarity override. */
  tone?: 'pos' | 'neg' | 'attn' | 'output' | 'neutral';
  /** Concise value displayed beside key nodes (e.g. "64.2%"). */
  badge?: string;
  /** Multi-line rich tooltip details shown on hover / click inspection. */
  detail: string;
}

export interface NeuralEdge3D {
  from: string;
  to: string;
  /** Signed signal strength (positive = excitatory, negative = inhibitory). */
  signal: number;
  /** Weight magnitude (controls fiber thickness). */
  weight: number;
  kind?: 'flow' | 'attention';
  detail?: string;
}

export interface NeuralGraph3DProps {
  title: string;
  subtitle?: string;
  ariaLabel: string;
  layers: NeuralLayer3D[];
  nodes: NeuralNode3D[];
  edges: NeuralEdge3D[];
  height?: number;
  className?: string;
  /** Controlled motion override (e.g. from LiveModularFlow's Pause signal motion button). */
  animatePhotons?: boolean;
  /** Optional readout badge in top-right HUD (e.g. "2026-11 · 64.2%"). */
  statusPill?: string;
  /** Callback when user clicks a neuron in 3D to pin/inspect it. */
  onSelectNode?: (node: NeuralNode3D | null) => void;
}

const CAM_PRESETS: Record<'iso' | 'front' | 'top' | 'side', Pick<Camera3D, 'yaw' | 'pitch' | 'zoom'>> = {
  iso: { yaw: -0.44, pitch: 0.24, zoom: 1.04 },
  front: { yaw: -0.06, pitch: 0.08, zoom: 1.08 },
  top: { yaw: -0.22, pitch: 1.02, zoom: 1.02 },
  side: { yaw: -1.18, pitch: 0.22, zoom: 1.06 },
};

export function NeuralGraph3D({
  title,
  subtitle,
  ariaLabel,
  layers,
  nodes,
  edges,
  height = 460,
  className,
  animatePhotons = true,
  statusPill,
  onSelectNode,
}: NeuralGraph3DProps) {
  const theme = useChartTheme();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [size, setSize] = useState({ w: 820, h: height });
  const initialCam = useMemo(() => CAM_PRESETS.iso, []);
  const [cam, setCam] = useState<Camera3D>({ ...initialCam, fov: 4.5 });
  const [autoSpin, setAutoSpin] = useState(false);
  const [photonsOn, setPhotonsOn] = useState(() => !prefersReducedMotion());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hovered, setHovered] = useState<{ node: NeuralNode3D; sx: number; sy: number } | null>(null);

  const camRef = useRef(cam);
  camRef.current = cam;
  const dragging = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const pointer = useRef<{ x: number; y: number } | null>(null);

  const nodeMap = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const maxSignal = useMemo(() => Math.max(1e-6, ...edges.map((e) => Math.abs(e.signal))), [edges]);
  const maxWeight = useMemo(() => Math.max(1e-6, ...edges.map((e) => Math.abs(e.weight))), [edges]);

  const effectivePhotons = animatePhotons && photonsOn && !prefersReducedMotion();

  useEffect(() => {
    const el = hostRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect && rect.width > 60) setSize({ w: Math.round(rect.width), h: height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [height]);

  const onPointerDown = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    dragging.current = { x: e.clientX, y: e.clientY, moved: false };
    setAutoSpin(false);
  }, []);

  const onPointerMove = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    pointer.current = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    if (!dragging.current) return;
    const dx = e.clientX - dragging.current.x;
    const dy = e.clientY - dragging.current.y;
    if (Math.hypot(dx, dy) > 2) dragging.current.moved = true;
    dragging.current.x = e.clientX;
    dragging.current.y = e.clientY;
    setCam((c) => ({
      ...c,
      yaw: c.yaw + dx * 0.0075,
      pitch: Math.max(-1.25, Math.min(1.25, c.pitch + dy * 0.0065)),
    }));
  }, []);

  const onPointerUp = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    const wasClick = dragging.current && !dragging.current.moved;
    if (dragging.current) {
      try { e.currentTarget.releasePointerCapture(e.pointerId); } catch { /* released */ }
    }
    dragging.current = null;
    if (wasClick) {
      const hit = hovered?.node ?? null;
      const nextId = hit && hit.id === selectedId ? null : hit?.id ?? null;
      setSelectedId(nextId);
      onSelectNode?.(nextId ? hit : null);
    }
  }, [hovered, onSelectNode, selectedId]);

  const onPointerLeave = useCallback(() => {
    dragging.current = null;
    pointer.current = null;
    setHovered(null);
  }, []);

  useEffect(() => {
    if (!isCanvasDrawable()) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let rafId = 0;
    let running = true;
    let phase = 0;

    const accentHex = (kind?: NeuralLayer3D['accent']) => {
      if (kind === 'amber') return theme.accent;
      if (kind === 'violet') return '#a855f7';
      if (kind === 'emerald') return theme.green;
      if (kind === 'coral') return theme.red;
      return '#38bdf8';
    };

    const toneColor = (node: NeuralNode3D) => {
      if (node.tone === 'output') return theme.red;
      if (node.tone === 'attn') return '#f59e0b';
      if (node.tone === 'pos') return '#38bdf8';
      if (node.tone === 'neg') return '#fb923c';
      if (node.tone === 'neutral') return theme.series[0];
      return node.activation >= 0 ? '#38bdf8' : '#fb923c';
    };

    const render = () => {
      if (!running) return;
      if (effectivePhotons) phase = (phase + 0.011) % 1000;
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

      const unitScale = Math.min(w * 0.37, h * 0.56);
      const pr = (v: Vec3) => projectPoint(v, c, w, h, unitScale);

      // 1. Holographic perspective floor grid at y = -0.84
      const floorY = -0.84;
      ctx.lineWidth = 0.7;
      ctx.strokeStyle = alpha('#38bdf8', 0.13);
      for (let gx = -1.25; gx <= 1.26; gx += 0.25) {
        const p0 = pr({ x: gx, y: floorY, z: -0.72 });
        const p1 = pr({ x: gx, y: floorY, z: 0.72 });
        ctx.beginPath();
        ctx.moveTo(p0.sx, p0.sy);
        ctx.lineTo(p1.sx, p1.sy);
        ctx.stroke();
      }
      for (let gz = -0.72; gz <= 0.73; gz += 0.24) {
        const p0 = pr({ x: -1.25, y: floorY, z: gz });
        const p1 = pr({ x: 1.25, y: floorY, z: gz });
        ctx.beginPath();
        ctx.moveTo(p0.sx, p0.sy);
        ctx.lineTo(p1.sx, p1.sy);
        ctx.stroke();
      }

      // 2. Translucent glowing 3D layer glass planes (sorted back-to-front)
      const layerRender = layers
        .map((lay) => {
          const center = pr({ x: lay.x, y: 0, z: 0 });
          return { lay, depth: center.depth };
        })
        .sort((a, b) => a.depth - b.depth);

      for (const { lay } of layerRender) {
        const col = accentHex(lay.accent);
        const corners = [
          pr({ x: lay.x, y: 0.78, z: -0.64 }),
          pr({ x: lay.x, y: 0.78, z: 0.64 }),
          pr({ x: lay.x, y: -0.78, z: 0.64 }),
          pr({ x: lay.x, y: -0.78, z: -0.64 }),
        ];
        ctx.beginPath();
        ctx.moveTo(corners[0].sx, corners[0].sy);
        ctx.lineTo(corners[1].sx, corners[1].sy);
        ctx.lineTo(corners[2].sx, corners[2].sy);
        ctx.lineTo(corners[3].sx, corners[3].sy);
        ctx.closePath();
        ctx.fillStyle = alpha(col, 0.045);
        ctx.fill();
        ctx.strokeStyle = alpha(col, 0.28);
        ctx.lineWidth = 1;
        ctx.stroke();

        // Layer stage header pill floating above top edge
        const topPt = pr({ x: lay.x, y: 0.87, z: 0 });
        ctx.font = `600 9.5px ${theme.mono}`;
        ctx.fillStyle = alpha(col, 0.92);
        ctx.textAlign = 'center';
        ctx.fillText(lay.label.toUpperCase(), topPt.sx, topPt.sy);
      }

      // Project all nodes once
      const projMap = new Map<string, { node: NeuralNode3D; sx: number; sy: number; depth: number; scale: number }>();
      for (const node of nodes) {
        const p = pr(node.pos);
        projMap.set(node.id, { node, sx: p.sx, sy: p.sy, depth: p.depth, scale: p.scale });
      }

      // 3. Synaptic fibers + animated travelling signal photons
      const focusId = selectedId ?? hovered?.node.id ?? null;
      const connectedNodes = new Set<string>();
      if (focusId) connectedNodes.add(focusId);

      // Sort edges farthest-first for proper 3D layering
      const drawEdges = edges
        .map((e, idx) => {
          const a = projMap.get(e.from);
          const b = projMap.get(e.to);
          if (!a || !b) return null;
          return { e, a, b, depth: (a.depth + b.depth) * 0.5, idx };
        })
        .filter((x): x is NonNullable<typeof x> => x !== null)
        .sort((x, y) => x.depth - y.depth);

      for (const { e, a, b, idx } of drawEdges) {
        const isConnected = !focusId || e.from === focusId || e.to === focusId;
        if (focusId && isConnected) {
          connectedNodes.add(e.from);
          connectedNodes.add(e.to);
        }
        const sigShare = Math.min(1, Math.abs(e.signal) / maxSignal);
        const wtShare = Math.min(1, Math.abs(e.weight) / maxWeight);
        const edgeCol =
          e.kind === 'attention'
            ? '#f59e0b'
            : e.signal >= 0
              ? '#38bdf8'
              : '#fb923c';

        const baseOpacity = isConnected
          ? 0.14 + sigShare * 0.68
          : 0.045;
        const widthPx = (isConnected ? 0.65 + wtShare * 2.1 : 0.45);

        // Smooth curved synaptic Bezier arc
        const mx = (a.sx + b.sx) * 0.5;
        const my = (a.sy + b.sy) * 0.5 - (b.sx - a.sx) * 0.035;
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.quadraticCurveTo(mx, my, b.sx, b.sy);
        ctx.strokeStyle = alpha(edgeCol, baseOpacity);
        ctx.lineWidth = widthPx;
        ctx.stroke();

        // Travelling photon packet along active fibers
        if (effectivePhotons && isConnected && sigShare >= 0.14) {
          const speed = 0.35 + sigShare * 0.85;
          const t = (phase * speed + ((idx * 0.173) % 1)) % 1;
          const inv = 1 - t;
          const px = inv * inv * a.sx + 2 * inv * t * mx + t * t * b.sx;
          const py = inv * inv * a.sy + 2 * inv * t * my + t * t * b.sy;
          const rPhot = 1.6 + sigShare * 2.3;

          ctx.beginPath();
          ctx.arc(px, py, rPhot * 2.1, 0, Math.PI * 2);
          ctx.fillStyle = alpha(edgeCol, 0.24);
          ctx.fill();

          ctx.beginPath();
          ctx.arc(px, py, rPhot, 0, Math.PI * 2);
          ctx.fillStyle = '#ffffff';
          ctx.fill();
        }
      }

      // 4. Depth-sorted 3D glowing glass neurons + hover picking
      const sortedNodes = Array.from(projMap.values()).sort((a, b) => a.depth - b.depth);
      let bestHover: { node: NeuralNode3D; sx: number; sy: number } | null = null;
      let bestDist = 24;

      for (const item of sortedNodes) {
        const { node, sx, sy } = item;
        const col = toneColor(node);
        const mag = Math.min(1, Math.abs(node.activation));
        const isFocus = !focusId || connectedNodes.has(node.id);
        const isPicked = node.id === selectedId;
        const rad = (5.2 + mag * 4.8) * (node.size ?? 1);

        // Outer activation energy halo
        const haloRad = rad * (1.85 + mag * 0.85);
        const halo = ctx.createRadialGradient(sx, sy, rad * 0.2, sx, sy, haloRad);
        halo.addColorStop(0, alpha(col, isFocus ? 0.42 + mag * 0.32 : 0.1));
        halo.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.fillStyle = halo;
        ctx.beginPath();
        ctx.arc(sx, sy, haloRad, 0, Math.PI * 2);
        ctx.fill();

        // Pulsing outer orbital ring for high-activation or output core nodes
        if ((node.tone === 'output' || isPicked) && isFocus) {
          const pulse = effectivePhotons ? 1 + 0.24 * Math.sin(phase * 4.5) : 1.15;
          ctx.beginPath();
          ctx.arc(sx, sy, rad * 1.48 * pulse, 0, Math.PI * 2);
          ctx.strokeStyle = alpha(col, 0.65);
          ctx.lineWidth = 1.4;
          ctx.stroke();
        }

        // Glass-sphere neuron body with specular top-left highlight
        const sphere = ctx.createRadialGradient(
          sx - rad * 0.32,
          sy - rad * 0.32,
          rad * 0.1,
          sx,
          sy,
          rad,
        );
        sphere.addColorStop(0, '#ffffff');
        sphere.addColorStop(0.35, alpha(col, isFocus ? 0.95 : 0.35));
        sphere.addColorStop(1, alpha(col, isFocus ? 0.62 : 0.18));
        ctx.fillStyle = sphere;
        ctx.beginPath();
        ctx.arc(sx, sy, rad, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = isPicked ? '#ffffff' : alpha(col, isFocus ? 0.9 : 0.3);
        ctx.lineWidth = isPicked ? 2 : 1.1;
        ctx.stroke();

        // Crisp labels on outer layers & important nodes (never cluttered)
        if (isFocus && (node.badge || node.layerId === layers[0]?.id || node.layerId === layers[layers.length - 1]?.id)) {
          const isLeft = node.layerId === layers[0]?.id;
          ctx.font = `500 9.5px ${theme.mono}`;
          ctx.fillStyle = alpha(theme.textStrong, 0.92);
          ctx.textAlign = isLeft ? 'right' : 'left';
          const textX = isLeft ? sx - rad - 6 : sx + rad + 6;
          const shortLabel = node.label.length > 22 ? `${node.label.slice(0, 21)}…` : node.label;
          ctx.fillText(node.badge ? `${shortLabel} · ${node.badge}` : shortLabel, textX, sy + 3);
        }

        if (pointer.current) {
          const d = Math.hypot(sx - pointer.current.x, sy - pointer.current.y);
          if (d < bestDist) {
            bestDist = d;
            bestHover = { node, sx, sy };
          }
        }
      }

      setHovered((prev) => {
        if (!prev && !bestHover) return prev;
        if (prev && bestHover && prev.node.id === bestHover.node.id && Math.abs(prev.sx - bestHover.sx) < 1) {
          return prev;
        }
        return bestHover;
      });

      if (effectivePhotons || autoSpin) {
        rafId = requestAnimationFrame(render);
      }
    };

    render();
    return () => {
      running = false;
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [autoSpin, cam, edges, effectivePhotons, hovered, layers, maxSignal, maxWeight, nodeMap, nodes, selectedId, size, theme]);

  return (
    <div ref={hostRef} className={cn('stage-3d-shell select-none', className)}>
      {/* Futuristic Neural Core HUD Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-border/60 bg-surface-1/65 backdrop-blur-md">
        <div className="flex items-center gap-2 min-w-0">
          <span className="fx-beacon fx-beacon-cyan" aria-hidden="true" />
          <Cpu className="w-3.5 h-3.5 text-bloomberg shrink-0" />
          <span className="text-[11px] font-semibold uppercase tracking-wider text-text-primary truncate">{title}</span>
          {subtitle && <span className="text-[10px] text-text-tertiary truncate hidden md:inline">· {subtitle}</span>}
        </div>
        <div className="flex items-center gap-1 flex-wrap">
          {statusPill && (
            <span className="stage-3d-hud-chip font-mono text-bloomberg border-bloomberg/40 mr-1">
              {statusPill}
            </span>
          )}
          {(['iso', 'front', 'top', 'side'] as const).map((p) => (
            <button
              key={p}
              type="button"
              className="stage-3d-btn"
              onClick={() => { setAutoSpin(false); setCam((c) => ({ ...c, ...CAM_PRESETS[p] })); }}
            >
              {p.toUpperCase()}
            </button>
          ))}
          <button
            type="button"
            className="stage-3d-btn"
            data-active={photonsOn}
            onClick={() => setPhotonsOn((v) => !v)}
            title="Toggle travelling synaptic photon pulses"
          >
            <Sparkles className="w-3 h-3" />
            Photons
          </button>
          <button
            type="button"
            className="stage-3d-btn"
            data-active={autoSpin}
            onClick={() => setAutoSpin((v) => !v)}
            title={autoSpin ? 'Pause 3D orbit' : 'Auto-orbit neural architecture'}
            aria-label={autoSpin ? 'Pause 3D orbit' : 'Auto-orbit neural architecture'}
          >
            {autoSpin ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
          </button>
          <button
            type="button"
            className="stage-3d-btn"
            onClick={() => { setSelectedId(null); onSelectNode?.(null); setCam({ ...initialCam, fov: 4.5 }); }}
            title="Reset 3D camera and selection"
            aria-label="Reset 3D camera"
          >
            <RotateCcw className="w-3 h-3" />
          </button>
        </div>
      </div>

      {/* 3D Canvas Stage */}
      <div className="relative" style={{ height }}>
        <canvas
          ref={canvasRef}
          className="w-full h-full cursor-grab active:cursor-grabbing block"
          style={{ width: '100%', height }}
          role="img"
          aria-label={ariaLabel}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={onPointerLeave}
        />

        {/* Bottom HUD Legend & Instructions */}
        <div className="pointer-events-none absolute bottom-2.5 left-3 flex flex-wrap items-center gap-1.5">
          <span className="stage-3d-hud-chip">
            <Compass className="w-3 h-3 text-bloomberg" />
            Drag to orbit · Click neuron to isolate synapses
          </span>
          {selectedId && (
            <span className="stage-3d-hud-chip border-bloomberg/50 text-bloomberg">
              Isolating: {nodeMap.get(selectedId)?.label ?? selectedId}
            </span>
          )}
        </div>

        <div className="pointer-events-none absolute bottom-2.5 right-3 hidden sm:flex items-center gap-2 stage-3d-hud-chip font-mono">
          <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-[#38bdf8]" /> Excitatory (+)</span>
          <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-[#fb923c]" /> Inhibitory (−)</span>
          <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-[#f59e0b]" /> Attention</span>
          <span className="text-text-tertiary">· {nodes.length}N / {edges.length}E</span>
        </div>

        {/* Live Ray-Picked Neuron Tooltip */}
        {hovered && (
          <div
            className="pointer-events-none absolute z-20 max-w-[260px] px-3 py-2 rounded-lg border border-bloomberg/55 bg-surface-1/92 backdrop-blur-md shadow-2xl text-[11px] font-mono"
            style={{
              left: Math.min(size.w - 270, Math.max(12, hovered.sx + 14)),
              top: Math.max(12, hovered.sy - 62),
            }}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-text-primary truncate">{hovered.node.label}</span>
              {hovered.node.badge && <span className="text-bloomberg font-bold shrink-0">{hovered.node.badge}</span>}
            </div>
            <div className="text-[10px] text-text-secondary mt-0.5 leading-snug whitespace-pre-line">
              {hovered.node.detail}
            </div>
            <div className="text-[9.5px] text-text-tertiary mt-1">
              Activation: {fixedDp(hovered.node.activation, 3)} · Click to {selectedId === hovered.node.id ? 'clear' : 'trace'}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
