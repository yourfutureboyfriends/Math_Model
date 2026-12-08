/**
 * Ship and aircraft tracking payloads (api/marketdata/tracking.py, vessel_intel.py, airtraffic.py →
 * /api/v1/mkt/ship/…, /api/v1/mkt/fly/…).
 */

/** A columnar position snapshot: `cols` names each position in every row (rows are parsed client-side). */
export interface ColumnarSnapshot {
  cols: string[];
  rows: (string | number | boolean | null)[][];
  /** Ship-type names, indexed by a row's type code. */
  types?: string[];
}

export interface SatelliteSweep { day: string; status: string; /** days since the observation day */ age_days?: number | null; /** more than a week behind: refreshes are failing */ stale?: boolean; boxes_done: number; boxes: number; boxes_failed: number | null; grid_degrees: number; position_basis: string; source: string }
/** GET /mkt/ship/world?layer=live — live AIS positions. */
export interface ShipWorldResponse extends ColumnarSnapshot {
  types: string[];
  by_type?: Record<string, number>;
  phase?: Record<string, number>;
  status?: string;
  live_count?: number;
  satellite_count?: number;
  satellite_by_type?: Record<string, number>;
  satellite?: SatelliteSweep;
  listening_s?: number;
  time?: number;
  built?: number;
  source?: string;
  coverage?: string;
}

export interface PortActivity {
  port: string;
  lat: number;
  lon: number;
  anchored: number;
  moored: number;
  underway: number;
  cargo_waiting: number;
  tankers_waiting: number;
  unknown: number;
  total: number;
  newest_report: number | null;
  oldest_report: number | null;
  sample_status: string;
}
/** GET /mkt/ship/ports — ships at anchor and moored around the big ports. */
export interface ShipPortsResponse {
  ports: PortActivity[];
  radius_km: number;
  listening_s: number;
  as_of: number;
  max_report_age_s: number;
  assignment: string;
  source: string;
  coverage: string;
  note: string;
}

export interface NotableShip {
  mmsi: number;
  name: string;
  type: string;
  lat: number;
  lon: number;
  speed: number | null;
  satellite: boolean;
  position_time: number;
  time_basis: string;
  /** Tag letters (s sanctioned, m military, l gas carrier, g giant, h dangerous goods, z tanker in a hot zone). */
  tags: string;
  priority: number;
  reasons: string[];
  destination: string | null;
}
/** GET /mkt/ship/notable — sanctioned, military and otherwise notable ships. */
export interface ShipNotableResponse {
  ships: NotableShip[];
  total: number;
  counts: Record<string, number>;
  tag_names: Record<string, string>;
  source: string;
  note: string;
}

export interface NamedPlace { name: string; country?: string | null; lat?: number; lon?: number }
/** GET /mkt/ship/live/{mmsi} — one ship's latest report, profile, sanctions and last port. */
export interface ShipDetail {
  mmsi: number;
  name: string | null;
  type: string | null;
  type_code?: number | null;
  callsign: string | null;
  imo: number | null;
  destination: string | null;
  eta: string | null;
  draught: number | null;
  length_m: number | null;
  beam_m: number | null;
  lat: number;
  lon: number;
  speed: number | null;
  course: number | null;
  heading: number | null;
  status: number | null;
  source: string | null;
  collection_type: string | null;
  flag: string | null;
  status_text: string | null;
  phase: string | null;
  seen_s: number | null;
  position_time: number | null;
  time_basis: string;
  satellite?: boolean;
  note?: string;
  /** [unix time, lat, lon, speed] fixes. */
  track: number[][];
  profile: { class?: string; cargo?: string; laden?: string; laden_note?: string; hazard?: string | null; size_from?: string } | null;
  voyage: { raw: string; port: NamedPlace | null; from?: NamedPlace | null } | null;
  sanctions: { name: string; program: string; type: string; flag: string; match: string } | null;
  notable: string[];
  last_port: { port: string; country: string; arrived: string; departed: string; hours: number } | null;
  owners: { name: string; flag: string; from: string; to: string }[];
  built: number | null;
  tonnage_gt: number | null;
  cargo_inference: { text: string; confidence: string; basis: string } | null;
}

/** GET /mkt/ship/vessel/{query} — registry history of a ship (name, flag, owners, port calls). */
export interface VesselRegistryResponse {
  query: string;
  name: string;
  imo: string | null;
  mmsi: string | null;
  flag: string | null;
  callsign: string | null;
  types: string[];
  length_m: number | null;
  tonnage_gt: number | null;
  built: number | null;
  history: { name: string; flag: string; flag_name: string; mmsi: string; callsign: string; from: string; to: string }[];
  owners: { name: string; flag?: string; from?: string; to?: string }[];
  port_calls: { port: string | null; country: string; arrived: string; departed: string; hours: number }[];
  vessel_ids: string[];
  source: string;
}

// ── Aircraft ─────────────────────────────────────────────────────────────────

/** GET /mkt/fly/world — every tracked aircraft, as columnar rows. */
export interface FlyWorldResponse extends ColumnarSnapshot {
  time: number;
  airborne: number;
  on_ground: number;
  military: number;
  emergencies: { hex: string; callsign: string; squawk: string; what: string; lat: number; lon: number }[];
  /** [registration country, aircraft count] pairs. */
  top_registrations: [string, number][];
  refresh_s: number;
  stale: boolean | null;
  credits_left: number | null;
  source: string;
  note: string;
  regions: [string, number][];
  stale_dropped: number;
  computed_at: number;
  oldest_position_time: number | null;
  latest_position_time: number | null;
  coverage: string;
  sweep?: { added: number; refreshed: number; hubs: number; live_aircraft: number };
}

/** GET /mkt/fly/history — airborne counts over time, by region. */
export interface FlyHistoryResponse {
  points: { t: number; airborne: number; regions: Record<string, number> }[];
  every_s: number;
  note: string;
}

export interface NotableFlight { hex: string; callsign: string; type: string | null; lat: number; lon: number; alt: number | null; speed: number | null; tags: string; priority: number; reasons: string[] }
/** GET /mkt/fly/notable — emergencies, VIP, military and notable aircraft. */
export interface FlyNotableResponse {
  flights: NotableFlight[];
  total: number;
  counts: Record<string, number>;
  tag_names: Record<string, string>;
  note: string;
}

/** One aircraft from a local receiver sample (readsb fields, normalised). */
export interface AreaAircraft {
  hex: string;
  flight: string | null;
  reg: string | null;
  type: string | null;
  model: string | null;
  operator: string | null;
  year: string | number | null;
  lat: number;
  lon: number;
  alt: number | null;
  alt_geom?: number | null;
  on_ground: boolean;
  speed: number | null;
  ias?: number | null;
  tas?: number | null;
  mach?: number | null;
  track: number | null;
  vrate: number | null;
  squawk: string | null;
  emergency: string | null;
  category?: string | null;
  wind_dir?: number | null;
  wind_kt?: number | null;
  oat_c?: number | null;
  sel_alt?: number | null;
  military: boolean;
  seen_s: number | null;
  mlat?: boolean;
  position_time: number | null;
}
/** GET /mkt/fly/area — aircraft within a radius. */
export interface FlyAreaResponse {
  center: [number, number];
  radius_nm: number;
  aircraft: AreaAircraft[];
  airborne: number;
  on_ground: number;
  emergencies: unknown[];
  time: number;
  source: string;
  coverage: string;
}

export interface Airport { iata: string; icao: string; name: string; city: string; country: string; lat: number; lon: number }
/** GET /mkt/fly/flight/{hex} — one flight: live state, route, airframe and track (api/marketdata/airtraffic.py detail). */
export interface FlightDetail {
  hex: string;
  callsign: string | null;
  live: {
    /** Epoch seconds of the provider position fix (never last message contact). */
    position_time?: number | null;
    alt?: number | null;
    sel_alt?: number | null;
    speed?: number | null;
    mach?: number | null;
    track?: number | null;
    vrate?: number | null;
    squawk?: string | null;
    type?: string | null;
    model?: string | null;
    operator?: string | null;
    reg?: string | null;
    year?: string | number | null;
    oat_c?: number | null;
    wind_dir?: number | null;
    wind_kt?: number | null;
    seen_s?: number | null;
    on_ground?: boolean;
  } | null;
  notable: string[];
  load: { kind: string; label: string; tonnes?: number | null; seats?: number } | null;
  phase: string | null;
  airframe: { type: string | null; icao_type: string | null; manufacturer: string | null; registration: string | null; owner: string | null; owner_country: string | null; photo: string | null; photo_thumb: string | null } | null;
  route: { airline: string | null; airline_country: string | null; iata: string | null; origin: Airport | null; destination: Airport | null; matches_position: boolean } | null;
  progress?: { total_km: number; remaining_km: number; flown_km: number; pct: number; eta_min?: number } | null;
  /** [lon, lat, …] points. */
  track: number[][];
  source: string;
}

/** GET /mkt/ship/events/{query} — Global Fishing Watch port visits, loitering and AIS gaps (only the fields read here). */
export interface VesselEventsResponse {
  query: string;
  kind: string;
  events: { id: string; start: string; end: string; type: string; position?: { lat: number; lon: number }; regions?: unknown; details?: unknown }[];
  limit: number;
  has_more: boolean;
  retrieved_at: string;
  source: string;
  dataset: string;
  note: string;
}

export interface Photo { url: string; title: string; author: string | null; license: string | null; date?: string | null; source: string }
/** GET /mkt/photos — Wikimedia Commons (ships) or airport-data.com (aircraft) photos. */
export interface PhotosResponse { photos: Photo[]; note?: string; imo?: string; name?: string; registration?: string | null }
