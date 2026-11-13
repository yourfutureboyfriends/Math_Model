"""
FLY — live air traffic, free sources:

  world()          every aircraft with a position worldwide: OpenSky Network state vectors
                   (anonymous: 400 credits a day, 4 per world snapshot → refreshed every 15
                   minutes; every 3 minutes with OPENSKY_CLIENT_ID + OPENSKY_CLIENT_SECRET),
                   plus military aircraft from adsb.lol (refreshed every minute)
  area()           everything around a point, live (seconds old) and in detail — model,
                   operator, registration, Mach, wind, outside air temperature: adsb.fi open
                   data (adsb.lol as fallback); 250 nautical miles at most
  detail()         one aircraft: route (origin → destination) and airframe from adsbdb.com,
                   the track flown on this flight from OpenSky, and its live state

Positions in the world snapshot carry their own fix time; the screen may project them forward
along their track and labels that it does.
"""
from __future__ import annotations

import json
import logging
import re
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from api.marketdata.core import NotFound, Upstream, _cached
from api.marketdata.tracker_quality import position, recent, finite

logger = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (macro research terminal)"}
EMERGENCY = {"7500": "Hijack", "7600": "Radio failure", "7700": "Emergency"}
SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "processed" / "opensky_states.json"
M_TO_FT, MS_TO_KT, MS_TO_FPM = 3.28084, 1.943844, 196.8504

# world snapshot columns (compact rows keep ~10,000 aircraft to a few hundred kB)
WORLD_COLS = ["hex", "callsign", "country", "lon", "lat", "alt", "ground", "speed", "track", "vrate", "squawk", "fix", "mil", "type", "tag", "source", "collection_type"]


def _km(a_lat, a_lon, b_lat, b_lon) -> float:
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


# ── What a flight is and why it might matter ────────────────────────────────
GOV_CALLSIGNS = {"SAM": "US Special Air Mission (VIP / government)", "EXEC": "US executive transport", "AF1": "Air Force One",
                 "VENUS": "US government transport", "RCH": "US Air Force airlift (REACH)", "CNV": "US Navy", "PAT": "US Army priority transport",
                 "NATO": "NATO", "ASCOT": "Royal Air Force transport", "RRR": "Royal Air Force", "CFC": "Canadian Forces", "GAF": "German Air Force",
                 "IAM": "Italian Air Force", "CTM": "French Air Force transport", "FAF": "French Air Force", "BAF": "Belgian Air Force",
                 "NAF": "Royal Netherlands Air Force", "PLF": "Polish Air Force", "SHF": "Swedish Air Force", "HAF": "Hellenic Air Force",
                 "TUAF": "Turkish Air Force", "JASDF": "Japan Air Self-Defense Force", "KAF": "Kuwait Air Force", "RSAF": "Royal Saudi Air Force",
                 "UAF": "UAE Air Force", "QAF": "Qatar Emiri Air Force", "IAF": "Indian Air Force", "RFF": "Russian government (Rossiya)"}
NOTABLE_TYPES = {"A388": "Airbus A380 (largest airliner)", "B748": "Boeing 747-8", "A124": "Antonov An-124 heavy freighter",
                 "A225": "Antonov An-225", "BLCF": "Boeing Dreamlifter (787 parts)", "A3ST": "Airbus Beluga", "A337": "Airbus BelugaXL",
                 "C17": "C-17 Globemaster (military airlift)", "C5M": "C-5M Galaxy (military airlift)", "E3TF": "E-3 AWACS", "E3CF": "E-3 AWACS",
                 "E6": "E-6 Mercury (nuclear command)", "E4": "E-4B Nightwatch (nuclear command)", "R135": "RC-135 reconnaissance",
                 "P8": "P-8 Poseidon maritime patrol", "K35R": "KC-135 tanker", "KC46": "KC-46 tanker", "B52": "B-52 bomber", "U2": "U-2 spy plane",
                 "GLHK": "RQ-4 Global Hawk drone", "Q4": "MQ-4C Triton drone", "VC25": "VC-25 (Air Force One)", "E7WW": "E-7 Wedgetail AEW",
                 "A400": "Airbus A400M military airlift", "IL76": "Ilyushin Il-76", "AN22": "Antonov An-22"}
CARGO_AIRLINES = {"FDX": "FedEx", "UPS": "UPS", "GTI": "Atlas Air", "CLX": "Cargolux", "ABW": "AirBridgeCargo", "CKS": "Kalitta Air",
                  "BCS": "DHL (EAT Leipzig)", "DHK": "DHL Air UK", "DAE": "DHL Aero Expreso", "CAO": "Air China Cargo", "CKK": "China Cargo Airlines",
                  "PAC": "Polar Air Cargo", "ABX": "ABX Air (Amazon/DHL)", "ATN": "Air Transport International", "NCA": "Nippon Cargo Airlines",
                  "ADB": "Antonov Airlines", "MPH": "Martinair Cargo", "LCO": "LATAM Cargo", "CSS": "SF Airlines", "YZR": "YTO Cargo",
                  "TAY": "ASL Airlines (TNT)", "QTR": None, "CPA": None}
# typical seats (passenger) or payload in tonnes (freighter) by ICAO type
SEATS = {"A20N": 186, "A320": 180, "A21N": 220, "A321": 200, "A319": 140, "A19N": 140, "B738": 189, "B38M": 189, "B39M": 204, "B737": 149,
         "A333": 300, "A332": 250, "A339": 300, "A359": 325, "A35K": 366, "B77W": 365, "B772": 314, "B788": 242, "B789": 290, "B78X": 318,
         "B744": 416, "B748": 410, "A388": 525, "B763": 218, "B752": 200, "E190": 100, "E195": 120, "E75L": 76, "CRJ9": 76, "AT76": 70,
         "DH8D": 78, "A223": 140, "BCS3": 140, "C919": 168}
FREIGHT_T = {"B77L": 102, "B744": 113, "B748": 137, "MD11": 91, "A332": 70, "B763": 52, "B752": 39, "B738": 23, "A124": 120, "A225": 250,
             "BLCF": 0, "B77F": 102, "A306": 48}


def flight_tags(callsign: str, actype: Optional[str], mil: bool, squawk: Optional[str]) -> List[tuple]:
    """[(priority, tag, reason)] — tag letters: e emergency, v VIP/government, m military, n notable aircraft, c cargo
    flight.
    """
    cs = (callsign or "").upper().strip()
    out = []
    if str(squawk or "") in EMERGENCY:
        out.append((0, "e", f"Squawking {squawk}: {EMERGENCY[str(squawk)]}"))
    pre = next((p for p in sorted(GOV_CALLSIGNS, key=len, reverse=True) if cs.startswith(p) and (len(cs) == len(p) or cs[len(p)].isdigit())), None)
    if pre:
        out.append((1, "v", GOV_CALLSIGNS[pre]))
    if mil:
        out.append((2, "m", "Military aircraft"))
    t = (actype or "").upper()
    if t in NOTABLE_TYPES:
        out.append((3, "n", NOTABLE_TYPES[t]))
    al = cs[:3] if len(cs) > 3 and cs[:3].isalpha() and cs[3].isdigit() else None
    if al and CARGO_AIRLINES.get(al):
        out.append((6, "c", f"Cargo flight — {CARGO_AIRLINES[al]}"))
    return sorted(out)


def load_estimate(callsign: str, actype: Optional[str], airframe_type: Optional[str]) -> Optional[Dict[str, Any]]:
    """What the aircraft carries: passenger seats, or freighter payload (typical figures for the type)."""
    t = (actype or "").upper()
    cs = (callsign or "").upper()
    freighter = bool(re.search(r"(^|[\s-])F($|[\s\d])|FREIGHT|\dF\b|LCF", (airframe_type or "").upper())) or bool(CARGO_AIRLINES.get(cs[:3]))
    if freighter:
        t2 = "B77L" if t in ("B77L", "B77W", "B772") else t
        tonnes = FREIGHT_T.get(t2)
        return {"kind": "cargo", "label": f"Freighter — up to ~{tonnes} t of cargo" if tonnes else "Freighter (cargo)", "tonnes": tonnes}
    if t in SEATS:
        return {"kind": "passengers", "label": f"Passenger jet — ~{SEATS[t]} seats (typical layout)", "seats": SEATS[t]}
    return None


def phase(alt: Optional[float], vrate: Optional[float], ground: bool) -> Optional[str]:
    """Flight phase from altitude, vertical rate and the ground flag (on the ground, climbing, descending, cruising),
    or None.
    """
    if ground:
        return "On the ground"
    if alt is None:
        return None
    if vrate is not None and vrate > 400:
        return "Climbing"
    if vrate is not None and vrate < -400:
        return "Descending" + (" — on approach" if alt < 10000 else "")
    return "Cruising" if alt >= 18000 else "Level, low altitude"


# ── OpenSky ─────────────────────────────────────────────────────────────────
_token: Dict[str, Any] = {"value": None, "expires": 0.0}
_credits: Dict[str, Any] = {"remaining": None, "at": None}


def _opensky_auth() -> Dict[str, str]:
    """OAuth2 client-credentials token when both id and secret are configured; anonymous otherwise."""
    cid, sec = os.getenv("OPENSKY_CLIENT_ID") or "", os.getenv("OPENSKY_CLIENT_SECRET") or ""
    if not (cid and sec):
        return {}
    if _token["value"] and time.time() < _token["expires"] - 60:
        return {"Authorization": f"Bearer {_token['value']}"}
    import requests
    try:
        r = requests.post("https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token",
                          data={"grant_type": "client_credentials", "client_id": cid, "client_secret": sec}, timeout=20)
        r.raise_for_status()
        j = r.json()
        _token.update(value=j["access_token"], expires=time.time() + float(j.get("expires_in", 1800)))
        return {"Authorization": f"Bearer {_token['value']}"}
    except Exception as e:
        logger.warning("[opensky] token request failed, using anonymous access: %s", e)
        return {}


def _authenticated() -> bool:
    return bool(os.getenv("OPENSKY_CLIENT_ID") and os.getenv("OPENSKY_CLIENT_SECRET"))


def _opensky_states() -> Dict[str, Any]:
    import requests
    r = requests.get("https://opensky-network.org/api/states/all", params={"extended": 1}, headers={**UA, **_opensky_auth()}, timeout=40)
    rem = r.headers.get("X-Rate-Limit-Remaining")
    if rem is not None:
        _credits.update(remaining=int(rem), at=time.time())
    if r.status_code == 429:
        raise Upstream("OpenSky's daily request allowance is used up")
    r.raise_for_status()
    return r.json()


def _kt(v: Optional[float]) -> Optional[int]:
    """Ground speed in knots; above 750 kt (no airliner, few fighters at cruise) is a bad fix."""
    return round(v) if v is not None and 0 <= v <= 750 else None


def _world_rows(j: Dict[str, Any]) -> List[list]:
    rows = []
    for s in j.get("states") or []:
        # icao24, callsign, origin_country, time_position, last_contact, lon, lat, baro_alt, on_ground,
        # velocity, true_track, vertical_rate, sensors, geo_alt, squawk, spi, position_source, category
        if len(s) < 17 or not position(s[6], s[5]) or not recent(s[3], j.get("time") or time.time(), STALE_S):
            continue
        alt = s[7] if s[7] is not None else s[13]
        rows.append([s[0], (s[1] or "").strip(), s[2], round(s[5], 4), round(s[6], 4),
                     round(alt * M_TO_FT) if alt is not None and not s[8] else None, 1 if s[8] else 0,
                     _kt(s[9] * MS_TO_KT if s[9] is not None else None), round(s[10]) if s[10] is not None else None,
                     round(s[11] * MS_TO_FPM) if s[11] is not None else None, s[14], s[3], 0, None])
    return rows


MIL_DISK = Path(__file__).resolve().parents[2] / "data" / "processed" / "military_aircraft.json"


def _military() -> List[Dict[str, Any]]:
    """Military aircraft worldwide from two community networks (adsb.fi and adsb.lol), merged by hex.
    Either can fail or rate-limit without emptying the list; the last list is kept on disk (30 min)."""
    def fetch():
        import requests
        got: Dict[str, Dict[str, Any]] = {}
        errors = []
        try:
            for a in (_adsbfi("mil").get("ac") or []):
                if a.get("lat") is not None:
                    got[a["hex"]] = a
        except Exception as e:
            errors.append(f"adsb.fi: {e}")
        try:
            r = requests.get("https://api.adsb.lol/v2/mil", headers=UA, timeout=20)
            r.raise_for_status()
            for a in r.json().get("ac") or []:
                if a.get("lat") is not None and (a["hex"] not in got or (a.get("seen_pos") or 99) < (got[a["hex"]].get("seen_pos") or 99)):
                    got[a["hex"]] = a
        except Exception as e:
            errors.append(f"adsb.lol: {e}")
        if not got:
            raise Upstream("; ".join(errors) or "no military aircraft returned")
        out = list(got.values())
        try:
            MIL_DISK.parent.mkdir(parents=True, exist_ok=True)
            MIL_DISK.write_text(json.dumps({"t": time.time(), "ac": out}))
        except Exception:
            pass
        return out
    try:
        return _cached("fly:mil", 90, fetch)
    except Exception as e:
        logger.info("[mil] %s", e)
        try:                                              # after a restart while both are failing: the last list, if recent
            d = json.loads(MIL_DISK.read_text())
            if time.time() - d["t"] < 1800:
                return d["ac"]
        except Exception:
            pass
        return []


STALE_S = 20 * 60          # a position older than this is no longer where the aircraft is: dropped, not drawn

# Coarse regions for traffic counts (first match wins: China and the Middle East before wider Asia)
REGIONS: List[tuple] = [("China", 18, 54, 73, 135), ("Middle East", 12, 42, 34, 63), ("Europe", 35, 72, -25, 45),
                        ("North America", 15, 75, -170, -50), ("Latin America", -60, 15, -120, -30), ("East & SE Asia", -11, 50, 90, 150),
                        ("South Asia", 5, 37, 60, 92), ("Africa", -36, 37, -20, 55), ("Oceania", -50, -10, 110, 180)]


def region_of(lat: float, lon: float) -> str:
    for name, la0, la1, lo0, lo1 in REGIONS:
        if la0 <= lat <= la1 and lo0 <= lon <= lo1:
            return name
    return "Oceans & other"


HISTORY = Path(__file__).resolve().parents[2] / "data" / "processed" / "fly_history.json"
_hist_lock = threading.Lock()


def _record_history(t: float, airborne: int, regions: Dict[str, int]) -> None:
    """Keep the worldwide airborne count every 10 minutes for 30 days (a free, live activity gauge)."""
    with _hist_lock:
        try:
            h = json.loads(HISTORY.read_text())
        except Exception:
            h = []
        if h and t - h[-1]["t"] < 600:
            return
        h.append({"t": int(t), "airborne": airborne, "regions": regions})
        h = [x for x in h if t - x["t"] < 30 * 86400]
        try:
            HISTORY.parent.mkdir(parents=True, exist_ok=True)
            HISTORY.write_text(json.dumps(h, separators=(",", ":")))
        except Exception:
            pass


def history() -> Dict[str, Any]:
    try:
        h = json.loads(HISTORY.read_text())
    except Exception:
        h = []
    return {"points": h, "every_s": 600, "note": "Airborne aircraft worldwide, sampled every 10 minutes while the platform runs; "
            "counts depend on receiver coverage, so compare like with like (same hour, same weekday)."}


def world() -> Dict[str, Any]:
    """OpenSky snapshot (cached by its allowance) merged with the live regional sweep (refreshed often).
    Positions more than 20 minutes old are dropped: they are not where the aircraft is any more."""
    def merge():
        try:
            base = _world_base()
        except Exception as exc:
            # A failed global snapshot must not discard valid regional observations.
            base = {"cols": WORLD_COLS, "rows": [], "time": None, "stale": f"OpenSky unavailable; regional sample only: {exc}",
                    "source": "Regional community ADS-B receivers only", "refresh_s": 20}
        by_hex = {r[0]: r for r in base["rows"]}
        added = replaced = 0
        for r in _sweep_rows():
            old = by_hex.get(r[0])
            if old is None:
                added += 1
            elif (old[11] or 0) >= (r[11] or 0):
                continue
            else:
                replaced += 1
                r[2] = old[2]                              # keep OpenSky's registration country
                r[12] = r[12] or old[12]
            by_hex[r[0]] = r
        from api.marketdata.global_tracking import flight_snapshot
        for v in flight_snapshot():
            old=by_hex.get(v["hex"])
            if old is None or v["fix"]>(old[11] or 0):
                by_hex[v["hex"]]=[v["hex"],v["flight"],old[2] if old else None,v["lon"],v["lat"],v["alt"],int(v["on_ground"]),
                    v["speed"],v["track"],None,None,v["fix"],old[12] if old else 0,v.get("type"),None,v['source'],v['collection_type']]
        now = time.time()
        usable = lambda r: position(r[4], r[3]) and recent(r[11], now, STALE_S)
        stale = [r for r in by_hex.values() if not usable(r)]
        rows = [r[:14] + ["".join(t for _, t, _ in flight_tags(r[1], r[13], bool(r[12]), r[10])), r[15] if len(r)>15 else "community / OpenSky", r[16] if len(r)>16 else "receiver observation"]
                for r in by_hex.values() if usable(r)]
        air = [r for r in rows if not r[6]]
        countries: Dict[str, int] = {}
        regions: Dict[str, int] = {}
        for r in air:
            if r[2]:
                countries[r[2]] = countries.get(r[2], 0) + 1
            g = region_of(r[4], r[3])
            regions[g] = regions.get(g, 0) + 1
        if not base.get("stale"):
            _record_history(now, len(air), regions)
        return {**base, "rows": rows, "airborne": len(air), "on_ground": len(rows) - len(air), "military": sum(1 for r in rows if r[12]),
                "top_registrations": sorted(countries.items(), key=lambda kv: -kv[1])[:12],
                "regions": sorted(regions.items(), key=lambda kv: -kv[1]), "stale_dropped": len(stale),
                "computed_at": now, "oldest_position_time": min((r[11] for r in rows),default=None), "latest_position_time": max((r[11] for r in rows),default=None), "coverage": "Observed receiver sample, not a global census or passenger/cargo volumes.",
                "sweep": {"added": added, "refreshed": replaced, "hubs": len(SWEEP), "live_aircraft": added + replaced},
                "emergencies": [{"hex": r[0], "callsign": r[1], "squawk": r[10], "what": EMERGENCY[str(r[10])], "lat": r[4], "lon": r[3]}
                                for r in rows if str(r[10] or "") in EMERGENCY]}
    return _cached("fly:world:merged", 20, merge)


def _world_base() -> Dict[str, Any]:
    ttl = 180 if _authenticated() else 900

    def build():
        stale = None
        try:
            j = _opensky_states()
            rows, at = _world_rows(j), j.get("time")
            try:
                SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
                SNAPSHOT.write_text(json.dumps({"time": at, "rows": rows}, separators=(",", ":")))
            except Exception:
                pass
        except Exception as e:
            try:                                            # out of allowance / down: the last snapshot, labelled
                d = json.loads(SNAPSHOT.read_text())
                rows, at, stale = d["rows"], d["time"], str(e)
            except Exception:
                raise Upstream(f"OpenSky unavailable: {e}")
        by_hex = {r[0]: r for r in rows}
        now = int(time.time())
        for a in _military():                               # live military positions replace or join OpenSky's
            alt = a.get("alt_baro")
            row = [a.get("hex"), (a.get("flight") or "").strip(), (by_hex.get(a.get("hex")) or [None, None, None])[2],
                   round(a["lon"], 4), round(a["lat"], 4), None if alt == "ground" else alt, 1 if alt == "ground" else 0,
                   _kt(a.get("gs")), round(a["track"]) if a.get("track") is not None else None,
                   a.get("baro_rate"), a.get("squawk"), now - int(a.get("seen_pos") or a.get("seen") or 0), 1, a.get("t")]
            by_hex[row[0]] = row
        rows = list(by_hex.values())
        air = [r for r in rows if not r[6]]
        emerg = [{"hex": r[0], "callsign": r[1], "squawk": r[10], "what": EMERGENCY[str(r[10])], "lat": r[4], "lon": r[3]}
                 for r in rows if str(r[10] or "") in EMERGENCY]
        countries: Dict[str, int] = {}
        for r in air:
            if r[2]:
                countries[r[2]] = countries.get(r[2], 0) + 1
        return {"cols": WORLD_COLS, "rows": rows, "time": at, "airborne": len(air), "on_ground": len(rows) - len(air),
                "military": sum(1 for r in rows if r[12]), "emergencies": emerg,
                "top_registrations": sorted(countries.items(), key=lambda kv: -kv[1])[:12],
                "refresh_s": ttl, "stale": stale, "credits_left": _credits["remaining"],
                "source": "OpenSky Network (state vectors" + (", authenticated" if _authenticated() else ", anonymous") + "); military: adsb.fi + adsb.lol",
                "note": ("World positions refresh every " + ("3" if _authenticated() else "15") + " minutes (OpenSky's free allowance); "
                         "regional queries attempt to supplement coverage around hubs in China, Asia, the Middle East, Africa and Latin America (adsb.fi + adsb.lol); "
                         "zoom in to request recent local reports where receivers are available.")}
    return _cached("fly:world", ttl, build)


# ── Live area (adsb.fi, adsb.lol fallback) ─────────────────────────────────
_adsbfi_lock = threading.Lock()
_adsbfi_last = [0.0]


def _adsbfi(path: str) -> Dict[str, Any]:
    """adsb.fi open data allows one request a second per client: space them out."""
    import requests
    with _adsbfi_lock:
        wait = 1.1 - (time.time() - _adsbfi_last[0])
        if wait > 0:
            time.sleep(wait)
        _adsbfi_last[0] = time.time()
    version = "v3" if path.startswith("lat/") else "v2"
    r = requests.get(f"https://opendata.adsb.fi/api/{version}/{path}", headers=UA, timeout=20)
    r.raise_for_status()
    return r.json()


def _ac(a: Dict[str, Any]) -> Dict[str, Any]:
    alt = a.get("alt_baro")
    sq = str(a.get("squawk") or "")
    em = EMERGENCY.get(sq) or (a.get("emergency") if a.get("emergency") not in (None, "none") else None)
    return {"hex": a.get("hex"), "flight": (a.get("flight") or "").strip(), "reg": a.get("r"), "type": a.get("t"), "model": a.get("desc"),
            "operator": a.get("ownOp"), "year": a.get("year"), "lat": a.get("lat"), "lon": a.get("lon"),
            "alt": None if alt == "ground" else alt, "alt_geom": a.get("alt_geom"), "on_ground": alt == "ground",
            "speed": _kt(a.get("gs")), "ias": a.get("ias"), "tas": a.get("tas"), "mach": a.get("mach"), "track": a.get("track"),
            "vrate": a.get("baro_rate") if a.get("baro_rate") is not None else a.get("geom_rate"),
            "squawk": a.get("squawk"), "emergency": em, "category": a.get("category"),
            "wind_dir": a.get("wd"), "wind_kt": a.get("ws"), "oat_c": a.get("oat"), "sel_alt": a.get("nav_altitude_mcp") or a.get("nav_altitude_fms"),
            "military": bool((a.get("dbFlags") or 0) & 1), "seen_s": a.get("seen_pos"), "mlat": bool(a.get("mlat"))}


def _position_fix(row, snapshot, received):
    """Position age belongs to the provider snapshot, never to last message contact."""
    stamp = snapshot if finite(snapshot) else received
    if stamp > 1e12:
        stamp /= 1000
    age = row.get("seen_s")
    fix = stamp - age if finite(age) and age >= 0 else None
    return fix if recent(fix, received, 120) else None


def area(lat: float, lon: float, radius_nm: int = 120) -> Dict[str, Any]:
    """Aircraft within `radius_nm` (5–250 nm) of a point from adsb.fi; nearby requests share one fetch."""
    radius_nm = max(5, min(int(radius_nm), 250))
    key_lat, key_lon = round(lat * 4) / 4, round(lon * 4) / 4          # nearby requests share one fetch

    def fetch():
        src = "adsb.fi open data"
        try:
            j = _adsbfi(f"lat/{key_lat}/lon/{key_lon}/dist/{radius_nm}")
            raw = j.get("aircraft") or j.get("ac") or []
        except Exception as e:
            logger.info("[fly] adsb.fi failed (%s) — adsb.lol", e)
            import requests
            r = requests.get(f"https://api.adsb.lol/v2/point/{key_lat}/{key_lon}/{radius_nm}", headers=UA, timeout=20)
            if r.status_code != 200:
                raise Upstream(f"adsb.fi and adsb.lol unavailable ({r.status_code})")
            j = r.json()
            raw, src = j.get("ac", []), "adsb.lol"
        now = time.time()
        ac = [_ac(a) for a in raw if position(a.get("lat"), a.get("lon"))]
        for a in ac:
            a["position_time"] = _position_fix(a, j.get("now"), now)
        ac = [a for a in ac if a["position_time"] is not None]
        air = [x for x in ac if not x["on_ground"]]
        return {"center": [key_lat, key_lon], "radius_nm": radius_nm, "aircraft": ac, "airborne": len(air), "on_ground": len(ac) - len(air),
                "emergencies": [x for x in ac if x["emergency"]], "time": int(time.time()),
                "source": f"{src} (community ADS-B receivers)", "coverage": "Only reported positions at most 120 seconds old; missing aircraft do not imply absent traffic."}
    return _cached(f"fly:area:{key_lat}:{key_lon}:{radius_nm}", 8, fetch)


# ── Live sweep of thinly covered regions ────────────────────────────────────
# OpenSky's receivers are sparse in China, South & Southeast Asia, the Middle East, Africa and
# Latin America. adsb.fi and adsb.lol have different volunteer feeders there; a background loop
# queries both around ~55 hubs (250 nm each) and keeps every aircraft heard in the last 5 minutes.
# These live positions replace OpenSky's (up to 15-minute-old) ones in the world layer.
SWEEP = [(40.08, 116.58), (31.14, 121.8), (23.39, 113.3), (30.58, 103.95), (25.1, 102.93), (34.45, 108.75), (30.78, 114.21), (43.9, 87.47),
         (45.62, 126.25), (36.27, 120.37), (22.31, 113.92), (25.08, 121.23), (14.51, 121.02), (10.82, 106.65), (21.22, 105.81), (13.69, 100.75),
         (2.75, 101.71), (1.36, 103.99), (-6.13, 106.65), (-7.38, 112.79), (-8.75, 115.17), (28.56, 77.1), (19.09, 72.87), (13.2, 77.71),
         (22.65, 88.45), (17.24, 78.43), (24.91, 67.16), (31.52, 74.4), (25.25, 55.36), (25.27, 51.61), (24.96, 46.7), (21.68, 39.16),
         (30.12, 31.41), (35.42, 51.15), (33.26, 44.23), (9.03, 38.8), (-1.32, 36.93), (6.58, 3.32), (5.6, -0.17), (-26.14, 28.25),
         (-33.97, 18.6), (33.37, -7.59), (36.69, 3.21), (-23.43, -46.47), (-22.81, -43.25), (-15.87, -47.92), (-34.82, -58.54),
         (-33.39, -70.79), (-12.02, -77.11), (4.7, -74.15), (19.44, -99.07), (21.04, -86.87), (9.07, -79.38), (55.97, 37.41), (43.36, 77.04),
         (41.26, 69.28), (33.62, 73.1), (27.7, 85.36), (23.84, 90.4), (16.9, 96.13)]
_sweep: Dict[str, Dict[str, Any]] = {}
_sweep_lock = threading.Lock()
_lol_last = [0.0]
_lol_lock = threading.Lock()
_sweep_health: Dict[str, Dict[str, Any]] = {}
SWEEP_KEEP = 420


def _adsblol_point(lat: float, lon: float) -> List[Dict[str, Any]]:
    import requests
    with _lol_lock:
        wait = 4.0 - (time.time() - _lol_last[0])
        if wait > 0: time.sleep(wait)
        _lol_last[0] = time.time()
    r = requests.get(f"https://api.adsb.lol/v2/point/{lat}/{lon}/250", headers=UA, timeout=20)
    r.raise_for_status()
    payload=r.json()
    received=time.time()
    return [{**a,"_position_time":_position_fix(_ac(a),payload.get("now"),received)} for a in (payload.get("ac") or [])]


_sweep_n = [0]


def _sweep_once() -> int:
    """Bounded concurrency prevents one slow hub starving the rest; provider rate gates remain shared."""
    from concurrent.futures import ThreadPoolExecutor
    _sweep_n[0] += 1
    use_lol = _sweep_n[0] % 2 == 0
    def hub(coords):
        lat,lon=coords;n=0
        def regional():
            j=_adsbfi(f"lat/{lat}/lon/{lon}/dist/250")
            received=time.time()
            return [{**a,"_position_time":_position_fix(_ac(a),j.get("now"),received)} for a in (j.get("aircraft") or j.get("ac") or [])]
        sources=[("adsb.fi",regional)]
        if use_lol:sources.append(("adsb.lol",lambda:_adsblol_point(lat,lon)))
        for provider,fetch in sources:
            key=f"{provider}:{lat}:{lon}"
            try:
                raw=fetch();now=time.time();accepted=0
                with _sweep_lock:
                    for a in raw:
                        age=a.get("seen_pos")
                        if not position(a.get("lat"),a.get("lon")) or not a.get("hex") or not isinstance(age,(int,float)) or isinstance(age,bool) or not math.isfinite(age) or not 0<=age<=SWEEP_KEEP:continue
                        fix=a.get("_position_time") if "_position_time" in a else now-age
                        if not recent(fix,now,SWEEP_KEEP):continue
                        cur=_sweep.get(a["hex"]);accepted+=1
                        if cur is None or cur["fix"]<fix:_sweep[a["hex"]]={**_ac(a),"fix":fix};n+=1
                    previous=_sweep_health.get(key,{})
                    _sweep_health[key]={"provider":provider,"lat":lat,"lon":lon,"last_attempt":now,"last_success":now,
                        "revisit_s":now-previous["last_attempt"] if previous.get("last_attempt") else None,
                        "accepted":accepted,"status":"observed" if accepted else "request succeeded; no recent reports"}
            except Exception:
                with _sweep_lock:
                    _sweep_health[key]={**_sweep_health.get(key,{}),"provider":provider,"lat":lat,"lon":lon,"last_attempt":time.time(),"status":"request failed"}
        return n
    with ThreadPoolExecutor(max_workers=4,thread_name_prefix="regional-adsb") as pool:
        total=sum(pool.map(hub,SWEEP))
    with _sweep_lock:
        cut=time.time()-SWEEP_KEEP
        for key in [k for k,v in _sweep.items() if v["fix"]<cut]:del _sweep[key]
    return total


def sweep_start() -> None:
    """Start the background thread that sweeps global aircraft positions for the tracker."""
    def loop():
        while True:
            try:
                _sweep_once()
            except Exception as e:
                logger.warning("[sweep] %s", e)
            time.sleep(20)
    threading.Thread(target=loop, name="adsb-sweep", daemon=True).start()


def _sweep_rows() -> List[list]:
    with _sweep_lock:
        return [[v["hex"], v["flight"], None, round(v["lon"], 4), round(v["lat"], 4), v["alt"], 1 if v["on_ground"] else 0,
                 _kt(v.get("speed")), round(v["track"]) if v.get("track") is not None else None,
                 v.get("vrate"), v.get("squawk"), int(v["fix"]), 1 if v.get("military") else 0, v.get("type")] for v in _sweep.values() if recent(v.get("fix"), time.time(), SWEEP_KEEP)]


# ── One aircraft ────────────────────────────────────────────────────────────
def _adsbdb(path: str) -> Optional[Dict[str, Any]]:
    import requests
    try:
        r = requests.get(f"https://api.adsbdb.com/v0/{path}", headers=UA, timeout=15)
        if r.status_code != 200:
            return None
        resp = r.json().get("response")
        return resp if isinstance(resp, dict) else None
    except Exception as e:
        logger.debug("[adsbdb] %s: %s", path, e)
        return None


def _airport(a: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not a:
        return None
    return {"iata": a.get("iata_code"), "icao": a.get("icao_code"), "name": a.get("name"), "city": a.get("municipality"),
            "country": a.get("country_name"), "lat": a.get("latitude"), "lon": a.get("longitude")}


def detail(hex_id: str, callsign: Optional[str] = None) -> Dict[str, Any]:
    """One aircraft by ICAO hex address: registration, type, operator and route where known.

    Raises:
        NotFound: not a valid address.
    """
    h = hex_id.strip().lower()
    if not h or len(h) > 8 or not all(c in "0123456789abcdef~" for c in h):
        raise NotFound("Not an aircraft address.")
    cs = (callsign or "").strip().upper() or None

    airframe = _cached(f"fly:frame:{h}", 86400, lambda: (_adsbdb(f"aircraft/{h}") or {}).get("aircraft") or {})
    route = _cached(f"fly:route:{cs}", 6 * 3600, lambda: (_adsbdb(f"callsign/{cs}") or {}).get("flightroute") or {}) if cs else {}

    def track():
        import requests
        try:
            r = requests.get("https://opensky-network.org/api/tracks/all", params={"icao24": h, "time": 0},
                             headers={**UA, **_opensky_auth()}, timeout=20)
            if r.status_code != 200:
                return []
            return [[p[2], p[1], round(p[3] * M_TO_FT) if p[3] is not None else None, p[0]] for p in (r.json().get("path") or []) if len(p) >= 4 and position(p[1], p[2]) and recent(p[0], time.time(), 86400)]
        except Exception:
            return []
    path = _cached(f"fly:track:{h}", 120, track)

    def live_state():
        try:
            j = _adsbfi(f"hex/{h}")
            raw = j.get("ac") or j.get("aircraft") or []
            if not raw:
                return None
            value = _ac(raw[0])
            value["position_time"] = _position_fix(value, j.get("now"), time.time())
            return value if position(value["lat"], value["lon"]) and value["position_time"] is not None else None
        except Exception:
            return None
    live = _cached(f"fly:hex:{h}", 8, live_state)
    if live and not recent(live.get("position_time"), time.time(), 120):
        live = None

    org, dst = _airport(route.get("origin")), _airport(route.get("destination"))
    progress, on_route = None, None
    pos = (live["lat"], live["lon"]) if live and live.get("lat") is not None else ((path[-1][1], path[-1][0]) if path and recent(path[-1][3], time.time(), 120) else None)
    if org and dst and org.get("lat") is not None and dst.get("lat") is not None and pos:
        total = _km(org["lat"], org["lon"], dst["lat"], dst["lon"])
        left = _km(pos[0], pos[1], dst["lat"], dst["lon"])
        flown = _km(org["lat"], org["lon"], pos[0], pos[1])
        # the route database is the callsign's usual schedule: if the aircraft is well off the
        # great circle between those airports, it is flying something else today
        on_route = flown + left <= total * 1.25 + 150
        if total > 0 and on_route:
            progress = {"total_km": round(total), "remaining_km": round(left), "flown_km": round(flown),
                        "pct": round(max(0.0, min(1.0, flown / (flown + left))) * 100) if flown + left else None}
            spd = (live or {}).get("speed")
            if spd and spd > 80 and not (live or {}).get("on_ground"):
                progress["eta_min"] = round(left / (spd * 1.852) * 60)
    al = route.get("airline") or {}
    actype = (live or {}).get("type") or airframe.get("icao_type")
    tags = flight_tags(cs or "", actype, bool((live or {}).get("military")), (live or {}).get("squawk"))
    return {"hex": h, "callsign": cs, "live": live, "notable": [r for _, _, r in tags],
            "load": load_estimate(cs or "", actype, airframe.get("type")),
            "phase": phase((live or {}).get("alt"), (live or {}).get("vrate"), bool((live or {}).get("on_ground"))) if live else None,
            "airframe": {"type": airframe.get("type"), "icao_type": airframe.get("icao_type"), "manufacturer": airframe.get("manufacturer"),
                         "registration": airframe.get("registration"), "owner": airframe.get("registered_owner"),
                         "owner_country": airframe.get("registered_owner_country_name"), "photo": airframe.get("url_photo"),
                         "photo_thumb": airframe.get("url_photo_thumbnail")} if airframe else None,
            "route": {"airline": al.get("name"), "airline_country": al.get("country"), "iata": route.get("callsign_iata"),
                      "origin": org, "destination": dst, "matches_position": on_route} if route else None,
            "progress": progress, "track": path, "track_basis": "Observed fixes; gaps are not flown paths", "route_basis": "Usual callsign schedule; not a confirmed flight plan",
            "source": "Live state: adsb.fi; route & airframe: adsbdb.com (route by callsign — usual schedule, may not match a diverted flight); track: OpenSky"}


def notable_flights(limit: int = 400) -> Dict[str, Any]:
    """Flights worth watching right now, with the reason: emergencies, VIP / government, military,
    unusual aircraft, cargo flights."""
    def build():
        w = world()
        ix = {c: i for i, c in enumerate(w["cols"])}
        names = {"e": "Emergencies", "v": "VIP / government", "m": "Military", "n": "Notable aircraft", "c": "Cargo flights"}
        counts = {k: 0 for k in names}
        out = []
        for r in w["rows"]:
            tg = r[ix["tag"]]
            if not tg or r[ix["ground"]]:
                continue
            reasons = flight_tags(r[ix["callsign"]], r[ix["type"]], bool(r[ix["mil"]]), r[ix["squawk"]])
            for t in set(tg):
                counts[t] = counts.get(t, 0) + 1
            out.append({"hex": r[ix["hex"]], "callsign": r[ix["callsign"]] or r[ix["hex"]], "type": r[ix["type"]], "lat": r[ix["lat"]], "lon": r[ix["lon"]],
                        "alt": r[ix["alt"]], "speed": r[ix["speed"]], "tags": tg, "priority": reasons[0][0] if reasons else 9,
                        "reasons": [x for _, _, x in reasons]})
        out.sort(key=lambda x: (x["priority"], x["callsign"]))
        return {"flights": out[:limit], "total": len(out), "counts": counts, "tag_names": names,
                "note": "VIP / government by callsign (e.g. SAM = US Special Air Mission); military from transponder registries; notable types "
                        "include A380s, heavy freighters, AWACS, tankers, reconnaissance and nuclear-command aircraft."}
    return _cached("fly:notable", 30, build)
