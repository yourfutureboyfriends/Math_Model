/**
 * Pure 3D camera projection, directional lighting, color-ramp interpolation,
 * and spherical geometry helpers powering the platform's interactive 3D visuals
 * (Surface3D, MacroGlobe3D, PhaseSpace3D).
 *
 * Zero DOM dependencies — fully deterministic and unit-testable.
 */

export interface Vec3 {
  x: number;
  y: number;
  z: number;
}

export interface Camera3D {
  yaw: number;      // radians around vertical Y axis
  pitch: number;    // radians tilt up/down
  zoom: number;     // scale multiplier (0.6..2.2)
  fov: number;      // perspective camera distance
}

export interface ProjectedPoint {
  sx: number;
  sy: number;
  depth: number;
  scale: number;
  visible: boolean;
}

export type ColorPalette3D = 'cyber' | 'thermal' | 'diverging' | 'emerald';

/** Rotate a 3D point by camera yaw (around Y) then pitch (around X). */
export function rotatePoint(p: Vec3, yaw: number, pitch: number): Vec3 {
  const cy = Math.cos(yaw);
  const sy = Math.sin(yaw);
  const x1 = p.x * cy - p.z * sy;
  const z1 = p.x * sy + p.z * cy;
  const cp = Math.cos(pitch);
  const sp = Math.sin(pitch);
  const y2 = p.y * cp - z1 * sp;
  const z2 = p.y * sp + z1 * cp;
  return { x: x1, y: y2, z: z2 };
}

/** Project a rotated 3D point onto a 2D viewport canvas. */
export function projectPoint(
  p: Vec3,
  cam: Camera3D,
  width: number,
  height: number,
  unitScale?: number,
): ProjectedPoint {
  const r = rotatePoint(p, cam.yaw, cam.pitch);
  const dist = cam.fov - r.z;
  const safeDist = Math.max(0.6, dist);
  const base = unitScale ?? Math.min(width, height) * 0.42;
  const scale = (cam.fov / safeDist) * base * cam.zoom;
  return {
    sx: width * 0.5 + r.x * scale,
    sy: height * 0.52 - r.y * scale,
    depth: r.z,
    scale,
    visible: dist > 0.6,
  };
}

/** Compute normalized face normal for three 3D vertices (for Lambertian + specular lighting). */
export function faceNormal(a: Vec3, b: Vec3, c: Vec3): Vec3 {
  const ux = b.x - a.x;
  const uy = b.y - a.y;
  const uz = b.z - a.z;
  const vx = c.x - a.x;
  const vy = c.y - a.y;
  const vz = c.z - a.z;
  const nx = uy * vz - uz * vy;
  const ny = uz * vx - ux * vz;
  const nz = ux * vy - uy * vx;
  const len = Math.hypot(nx, ny, nz) || 1;
  return { x: nx / len, y: ny / len, z: nz / len };
}

/** Compute directional illumination intensity in [0.42, 1.25] for crisp 3D depth shading. */
export function shadeFace(normal: Vec3, lightDir: Vec3 = { x: 0.45, y: 0.82, z: 0.36 }): number {
  const lLen = Math.hypot(lightDir.x, lightDir.y, lightDir.z) || 1;
  const dot = Math.abs(
    normal.x * (lightDir.x / lLen) +
    normal.y * (lightDir.y / lLen) +
    normal.z * (lightDir.z / lLen),
  );
  const spec = Math.pow(dot, 6) * 0.24;
  return 0.48 + dot * 0.56 + spec;
}

type RgbStop = [number, number, number];

const PALETTES: Record<ColorPalette3D, RgbStop[]> = {
  cyber: [
    [14, 116, 144],   // deep teal
    [56, 189, 248],   // cyan
    [99, 102, 241],   // indigo
    [245, 158, 11],   // amber
    [251, 113, 133],  // coral
  ],
  thermal: [
    [30, 64, 175],    // cobalt
    [6, 182, 212],    // cyan
    [34, 197, 94],    // emerald
    [245, 158, 11],   // amber
    [239, 68, 68],    // crimson
  ],
  diverging: [
    [239, 68, 68],    // negative red
    [249, 115, 22],   // orange
    [100, 116, 139],  // neutral slate
    [56, 189, 248],   // cyan
    [34, 197, 94],    // positive green
  ],
  emerald: [
    [15, 118, 110],
    [20, 184, 166],
    [56, 189, 248],
    [129, 140, 248],
    [192, 132, 252],
  ],
};

/** Sample a smooth lit RGBA color along an institutional palette for normalized t in [0, 1]. */
export function samplePaletteRgba(
  tRaw: number,
  palette: ColorPalette3D = 'cyber',
  shade = 1,
  alphaVal = 0.9,
): string {
  const stops = PALETTES[palette];
  const t = Math.max(0, Math.min(1, Number.isFinite(tRaw) ? tRaw : 0.5));
  const scaled = t * (stops.length - 1);
  const idx = Math.min(stops.length - 2, Math.floor(scaled));
  const frac = scaled - idx;
  const a = stops[idx];
  const b = stops[idx + 1];
  const r = Math.min(255, Math.max(0, Math.round((a[0] + (b[0] - a[0]) * frac) * shade)));
  const g = Math.min(255, Math.max(0, Math.round((a[1] + (b[1] - a[1]) * frac) * shade)));
  const bl = Math.min(255, Math.max(0, Math.round((a[2] + (b[2] - a[2]) * frac) * shade)));
  return `rgba(${r},${g},${bl},${alphaVal})`;
}

/** Convert geographic (lat, lon in degrees) to unit-sphere 3D Cartesian coordinates. */
export function latLonToVec3(latDeg: number, lonDeg: number, radius = 1): Vec3 {
  const lat = (latDeg * Math.PI) / 180;
  const lon = (lonDeg * Math.PI) / 180;
  const cosLat = Math.cos(lat);
  return {
    x: radius * cosLat * Math.sin(lon),
    y: radius * Math.sin(lat),
    z: radius * cosLat * Math.cos(lon),
  };
}

/** Generate an elevated great-circle arc between two lat/lon hubs for 3D globe capital flows. */
export function greatCircleArc(
  from: { lat: number; lon: number },
  to: { lat: number; lon: number },
  segments = 24,
  altitude = 0.22,
): Vec3[] {
  const a = latLonToVec3(from.lat, from.lon, 1);
  const b = latLonToVec3(to.lat, to.lon, 1);
  const dot = Math.max(-1, Math.min(1, a.x * b.x + a.y * b.y + a.z * b.z));
  const omega = Math.acos(dot);
  const pts: Vec3[] = [];
  for (let i = 0; i <= segments; i++) {
    const t = i / segments;
    let p: Vec3;
    if (omega < 1e-4) {
      p = { x: a.x, y: a.y, z: a.z };
    } else {
      const sinO = Math.sin(omega);
      const w0 = Math.sin((1 - t) * omega) / sinO;
      const w1 = Math.sin(t * omega) / sinO;
      p = {
        x: a.x * w0 + b.x * w1,
        y: a.y * w0 + b.y * w1,
        z: a.z * w0 + b.z * w1,
      };
    }
    const lift = 1 + Math.sin(t * Math.PI) * altitude;
    pts.push({ x: p.x * lift, y: p.y * lift, z: p.z * lift });
  }
  return pts;
}

/**
 * Simplified low-poly continental outlines (lat, lon pairs) for the holographic 3D globe.
 * Keeps rendering instant at 60fps with zero network or topojson fetch delay.
 */
export const CONTINENT_POLYLINES: Array<Array<[number, number]>> = [
  // North America
  [[60, -165], [70, -140], [66, -95], [58, -65], [45, -60], [32, -80], [25, -80], [28, -96], [18, -94], [15, -84], [22, -106], [33, -118], [48, -124], [60, -145], [60, -165]],
  // South America
  [[11, -74], [9, -61], [0, -50], [-8, -35], [-23, -43], [-36, -57], [-54, -68], [-46, -75], [-20, -70], [-5, -81], [6, -77], [11, -74]],
  // Europe
  [[36, -9], [43, -9], [48, -4], [51, 2], [58, 6], [69, 18], [70, 30], [60, 30], [54, 20], [45, 14], [40, 18], [38, 24], [41, 29], [46, 14], [43, 5], [36, -5], [36, -9]],
  // UK & Ireland
  [[50, -5], [58, -5], [58, -2], [51, 1], [50, -5]],
  // Africa
  [[36, -6], [37, 10], [31, 32], [12, 44], [10, 51], [-3, 41], [-18, 36], [-34, 26], [-34, 18], [-17, 12], [4, 9], [5, -8], [15, -17], [28, -13], [36, -6]],
  // Asia
  [[41, 29], [43, 40], [55, 60], [68, 70], [72, 110], [68, 170], [60, 162], [44, 135], [38, 128], [31, 121], [22, 114], [12, 109], [1, 104], [16, 97], [22, 88], [8, 77], [24, 68], [26, 56], [13, 45], [30, 35], [36, 36], [41, 29]],
  // Japan
  [[31, 131], [35, 140], [43, 145], [40, 140], [34, 135], [31, 131]],
  // Australia
  [[-12, 131], [-14, 143], [-27, 153], [-38, 148], [-35, 136], [-32, 115], [-21, 114], [-14, 125], [-12, 131]],
  // Greenland
  [[60, -44], [70, -22], [82, -32], [78, -68], [66, -54], [60, -44]],
];

/** Detect whether canvas 2D drawing is available (false in jsdom tests). */
export function isCanvasDrawable(): boolean {
  if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) return false;
  if (typeof document === 'undefined') return false;
  try {
    return !!document.createElement('canvas').getContext('2d');
  } catch {
    return false;
  }
}

/** Detect user or terminal reduced-motion preference. */
export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined') return true;
  if (document.documentElement.classList.contains('terminal-reduce-motion')) return true;
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}
