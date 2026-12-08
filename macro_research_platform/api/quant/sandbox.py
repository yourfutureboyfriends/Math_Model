"""
Locked-down server execution of user strategy code — used only to paper-trade a deployed code
strategy (testing runs in the browser). Layers, each sufficient against common escapes on its own:

1. Static checks (AST): only `import numpy as np`, `import pandas as pd`, `import math`; no names or
   attributes starting with "_" (closes the __class__/__globals__ escape routes); no eval/exec/open/
   getattr…; no pandas/numpy file or network I/O (read_*, to_csv, np.load, …).
2. UNIVERSE / START / PARAMS / BENCHMARK must be literals — read without running the code.
3. A separate Python process (-I: no user site, no PYTHON* env vars) with a scrubbed environment (no
   API keys), CPU/file-size/open-file limits, a wall-clock timeout, restricted builtins and an audit
   hook that refuses sockets, subprocesses, ctypes and file writes once the strategy starts.
4. On macOS, sandbox-exec: no network, no writes outside a temp dir, no reading files under /Users
   except the Python environment and the engine.
Data goes in as an .npz (no pickle) and results come back as JSON — the parent never unpickles.
"""
from __future__ import annotations

import ast
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
CHILD = HERE / "sandbox_child.py"
ENGINE = HERE / "codelab.py"
QCALGO = HERE / "qcalgo.py"                      # the QuantConnect-style API, loaded beside the engine
FUTURES = HERE / "futures.py"                    # futures contracts, loaded by path beside qcalgo (the child cannot import api)
TIMEOUT_S = 1800                                 # wall / CPU seconds per server run (a background job)
MAX_CODE = 2_000_000
IMAGE = "macro-quant-sandbox:1"                  # built from api/quant/sandbox_image/Dockerfile (ensure_image)
IMAGE_DIR = HERE / "sandbox_image"
_DOCKER: Dict[str, Any] = {"ok": None, "at": 0.0, "why": None}

# Isolation lives at the process / container level (see run): a throwaway Docker container with no network, a
# read-only root filesystem, no capabilities and an unprivileged user; macOS sandbox-exec + an audit hook when Docker is
# not running. The code check is a short blocklist: any library installed in the sandbox (QuantConnect's own research
# environment when the LEAN image is present — torch, tensorflow, xgboost, lightgbm, TA-Lib, arch, cvxpy, hmmlearn,
# pykalman, PyPortfolioOpt, prophet, sktime …), any class, decorator, metaclass, special method, async code, private
# names, file-like objects in memory (io.StringIO), pickle. What stays out:
#   - system, process and network modules (there is no network; data comes in through the platform)
#   - the platform's own modules and the engine's reserved `_ql_*` names: the backtest context holds the whole price
#     history, future included — reaching it would be look-ahead (integrity, not security)
#   - eval / exec / compile / __import__ and frame / closure internals, which would bypass the rule above
NETWORK_ROOTS = {"socket", "requests", "urllib", "urllib3", "http", "httpx", "aiohttp", "ftplib", "smtplib", "websocket",
                 "websockets", "ssl", "telnetlib", "xmlrpc", "socketserver", "yfinance", "pandas_datareader"}
PLATFORM_ROOTS = {"api", "codelab", "qcalgo", "sandbox", "sandbox_child", "leanrun"}
BLOCKED_IMPORT_ROOTS = {"os", "sys", "subprocess", "ctypes", "cffi", "importlib", "builtins", "multiprocessing", "signal",
                        "pty", "resource", "mmap", "gc", "inspect", "marshal", "code", "codeop", "webbrowser", "shutil",
                        "tempfile", "pathlib", "glob", "fcntl", "posix", "nt", "sysconfig", "site", "faulthandler",
                        "tracemalloc", "_thread"} | NETWORK_ROOTS | PLATFORM_ROOTS
RESERVED_PREFIX = "_ql_"                                  # the engine's names on the algorithm (state, context, helpers)
ENGINE_INTERNALS = {"_ql_ctx"}
# reaching code objects, frames, closures and globals (and through them the engine context)
BANNED_DUNDERS = {"__globals__", "__code__", "__closure__", "__builtins__", "__subclasses__", "__getattribute__",
                  "__loader__", "__spec__", "__import__", "__traceback__", "__frame__", "__reduce__", "__reduce_ex__"}
BANNED_NAMES = {"eval", "exec", "compile", "__import__", "__builtins__", "breakpoint"}
BANNED_ATTRS = {"f_globals", "f_locals", "f_back", "f_code", "gi_frame", "cr_frame", "ag_frame", "tb_frame", "tb_next",
                "co_code", "subclasses", "import_module", "system", "popen", "environ", "putenv", "fork", "spawn",
                "ctypes", "ctypeslib", "CDLL", "cdll", "PyDLL", "pydll", "LoadLibrary", "dlopen"}


MAX_COMBOS = 500                                         # PARAMS grid size per run


class SandboxError(ValueError):
    """Strategy code broke a sandbox rule or failed to run."""
    pass


def vet(code: str) -> tuple:
    """The static safety rules every piece of user code passes (strategies, notebook cells): syntax, imports (no
    network, system or engine modules), no interpreter internals or engine-reserved names. Returns (tree,
    ext_roots) — the third-party modules it imports."""
    if not code or len(code) > MAX_CODE:
        raise SandboxError(f"Code must be 1–{MAX_CODE:,} characters.")
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        line = (code.splitlines()[e.lineno - 1].strip() if e.lineno and e.lineno <= len(code.splitlines()) else "")
        hint = ""
        first = line.split(" ", 1)[0] if line else ""
        for kw in ("import", "from", "def", "return", "if", "for"):
            if first != kw and first.endswith(kw) and len(first) <= len(kw) + 2:
                hint = f" — did you mean '{kw}'? ('{first[:len(first) - len(kw)]}' looks like a stray keystroke)"
                break
        raise SandboxError(f"Syntax error on line {e.lineno}: {e.msg}" + (f": `{line[:120]}`" if line else "") + hint)
    from api.quant.codelab import split_project
    project = {name.split(".")[0] for name in split_project(code)[1]}       # the project's own files (# file: alpha.py)
    ext_roots = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if isinstance(node, ast.ImportFrom) and node.level:              # relative import inside the project
                continue
            for m in mods:
                root = m.split(".")[0]
                if root in project and root not in BLOCKED_IMPORT_ROOTS:
                    continue
                if root in NETWORK_ROOTS:
                    raise SandboxError(f"Line {line}: '{m}' — backtests have no network. Bring outside data in as custom "
                                       "data (Quant Lab → Custom data), or with a PythonData get_source URL on real LEAN.")
                if root in BLOCKED_IMPORT_ROOTS:
                    raise SandboxError(f"Line {line}: '{m}' cannot be imported in strategy code (system / process access, "
                                       "or the platform's engine). Every other library in the sandbox can be.")
                if root not in ("AlgorithmImports", "QuantConnect", "System", "clr"):
                    ext_roots.append((root, line, m))
        elif isinstance(node, ast.Name):
            if node.id in BANNED_NAMES or node.id in BANNED_DUNDERS:
                raise SandboxError(f"Line {line}: '{node.id}' is not available in strategy code (it would bypass the "
                                   "look-ahead guard).")
        elif isinstance(node, ast.Attribute):
            a = node.attr
            if a in BANNED_DUNDERS or a in BANNED_ATTRS:
                raise SandboxError(f"Line {line}: '.{a}' reaches interpreter internals (frames, code objects, globals) — "
                                   "not available in strategy code.")
            if a.startswith(RESERVED_PREFIX):
                raise SandboxError(f"Line {line}: '.{a}' is reserved for the backtest engine (its state holds future "
                                   f"prices) — any other name is yours; names starting with {RESERVED_PREFIX} are not.")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and (
                re.search(r"\{[^{}]*\.(" + "|".join(sorted(BANNED_DUNDERS)) + r")", node.value)
                or RESERVED_PREFIX + "ctx" in node.value):
            raise SandboxError(f"Line {line}: this string reaches interpreter or engine internals — not allowed.")
        elif isinstance(node, ast.ClassDef):
            for f in node.body:
                if isinstance(f, ast.FunctionDef) and f.name in BANNED_DUNDERS:
                    raise SandboxError(f"Line {f.lineno}: special method {f.name} is not supported.")
    return tree, ext_roots


def check(code: str, uploads_required: bool = True) -> Dict[str, Any]:
    """Static checks; returns the literal header (UNIVERSE, START, PARAMS, BENCHMARK, HOLDOUT, TRADABLE_UNIVERSE,
    ACCOUNT_CALENDAR, ACCOUNT_CURRENCY)."""
    tree, ext_roots = vet(code)
    runtime = runtime_for(ext_roots)
    header: Dict[str, Any] = {}
    qc = None
    from api.quant import qcalgo
    if qcalgo.find_class(tree) is not None:
        try:
            qc = qcalgo.static_header(code)
        except ValueError as e:
            raise SandboxError(str(e))
        if qcalgo.needs_discovery(qc):                     # tickers built at run time: run initialize() in the sandbox
            found = discover(code)
            if found.get("universe") or found.get("dynamic_universe") or found.get("custom"):
                qc = qcalgo.resolve(qc, found)
            elif found.get("error"):
                raise SandboxError(f"initialize() could not be run to find its tickers: {found['error']}")
            else:
                raise SandboxError("initialize() adds no securities (add_equity('SPY') …) and no universe.")
        blocking = [r for r in qc["report"] if r["level"] == "unsupported"]   # (no free data: options / futures chains)
        header.update({"UNIVERSE": qc["universe"] or [qc.get("benchmark") or "SPY"], "START": qc.get("start") or "2015-01-01",
                       "BENCHMARK": qc.get("benchmark") or "SPY"})
        if blocking:
            raise SandboxError("Not supported here: " + "; ".join(f"line {r['line']}: {r['feature']} — {r['message']}"
                                                                    for r in blocking[:4]))
        if qc["dynamic_universe"]:
            header["TRADABLE_UNIVERSE"] = "SP500_PIT"
        if qc.get("fundamentals"):
            header["FUNDAMENTALS"] = qc["fundamentals"]
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if qc is not None and name != "PARAMS":
                continue                  # a QuantConnect file: module variables are the user's, the header is the algorithm's
            if name in ("UNIVERSE", "START", "PARAMS", "BENCHMARK", "HOLDOUT", "TRADABLE_UNIVERSE", "ACCOUNT_CALENDAR",
                        "ACCOUNT_CURRENCY", "FX_HEDGE", "OPTIONS", "FUNDAMENTALS", "CUSTOM_DATA", "RESOLUTION"):
                if qc is not None and name == "PARAMS":
                    try:
                        v = ast.literal_eval(node.value)
                    except Exception:
                        continue
                    if not (isinstance(v, dict) and all(isinstance(x, (list, tuple)) and x for x in v.values())):
                        continue
                try:
                    header[name] = ast.literal_eval(node.value)
                except Exception:                    # computed (a comprehension, constants, a function): evaluate the
                    found = discover(code)           # module's top level in the sandbox
                    if found.get("error") or name not in (found.get("header") or {}):
                        raise SandboxError(f"{name} could not be computed: {found.get('error') or 'not defined'}")
                    header[name] = found["header"][name]
    uni = header.get("UNIVERSE")
    from api.quant.codelab import LARGE_UNIVERSE_LIMIT, tradable_spec, universe_error
    if isinstance(uni, str):
        uni = [uni]
    if not uni and isinstance(header.get("OPTIONS"), (list, tuple)):     # options-only: trade the underlyings
        uni = list(dict.fromkeys(str(o.get("underlying", "")).upper() for o in header["OPTIONS"] if isinstance(o, dict)))
    if not uni:
        raise SandboxError(universe_error(code))
    if not isinstance(uni, (list, tuple)) or not 1 <= len(uni) <= LARGE_UNIVERSE_LIMIT or not all(isinstance(u, str) and u for u in uni):
        raise SandboxError(f"UNIVERSE must be a literal list of 1–{LARGE_UNIVERSE_LIMIT} ticker strings.")
    tradable = header.get("TRADABLE_UNIVERSE")
    if tradable is not None and not (isinstance(tradable, str) or (isinstance(tradable, (list, tuple))
                                                                   and all(isinstance(t, str) for t in tradable))):
        raise SandboxError('TRADABLE_UNIVERSE must be a string ("GLOBAL", "JP+HK") or a list of strings.')
    acc = header.get("ACCOUNT_CURRENCY")
    if acc is not None and not isinstance(acc, str):
        raise SandboxError('ACCOUNT_CURRENCY must be a currency code string, e.g. "EUR".')
    from api.quant import options as opt_mod
    try:
        opts = opt_mod.parse(header.get("OPTIONS"))
    except ValueError as e:
        raise SandboxError(str(e))
    from api.quant.codelab import FUNDAMENTAL_NAMES, fundamentals_spec
    fh = header.get("FUNDAMENTALS")
    if fh is not None and not (isinstance(fh, (bool, str)) or (isinstance(fh, (list, tuple)) and all(isinstance(x, str) for x in fh))):
        raise SandboxError("FUNDAMENTALS must be True or a list of names.")
    funds = fundamentals_spec(fh)
    if any(n not in FUNDAMENTAL_NAMES for n in funds):
        raise SandboxError(f"Unknown FUNDAMENTALS. Available: {', '.join(FUNDAMENTAL_NAMES)}.")
    hedge = header.get("FX_HEDGE")
    if hedge is not None and (isinstance(hedge, bool) or not isinstance(hedge, (int, float)) or not 0 <= hedge <= 1):
        raise SandboxError("FX_HEDGE must be a number from 0 (unhedged) to 1 (fully hedged).")
    from api.quant import instruments
    try:
        account = instruments.account_currency(acc)
    except ValueError as e:
        raise SandboxError(str(e))
    if qc is None and not any(isinstance(n, ast.FunctionDef) and n.name in ("strategy", "on_bar") for n in tree.body):
        raise SandboxError("Define a top-level function strategy(data, **params) — or on_bar(ctx, **params) for an "
                           "event-driven strategy.")
    from api.quant import customdata
    try:
        custom = list(dict.fromkeys(customdata.spec(header.get("CUSTOM_DATA")) + list((qc or {}).get("custom") or [])))
    except ValueError as e:
        raise SandboxError(str(e))
    known = {m["name"] for m in customdata.catalog()}
    missing = [n for n in custom if n not in known]
    if missing and uploads_required:          # real LEAN reads the algorithm's own get_source instead of an upload
        raise SandboxError(f"Custom data '{missing[0]}' has not been uploaded — Quant Lab → Custom data.")
    calendar = header.get("ACCOUNT_CALENDAR")
    if calendar is not None and (not isinstance(calendar, str) or calendar.upper() not in [u.upper() for u in uni]
                                 or not header.get("TRADABLE_UNIVERSE")):
        raise SandboxError("ACCOUNT_CALENDAR must be a ticker in UNIVERSE and requires a named server universe")
    params = header.get("PARAMS") or {}
    if not isinstance(params, dict) or not all(isinstance(v, (list, tuple)) and v for v in params.values()):
        raise SandboxError("PARAMS must be a dict of non-empty lists.")
    n = 1
    for v in params.values():
        n *= len(v)
    if n > MAX_COMBOS:
        raise SandboxError(f"PARAMS has {n} combinations — keep it to {MAX_COMBOS} or fewer.")
    resolution = str((qc or {}).get("resolution") or header.get("RESOLUTION") or "daily").lower()
    if resolution not in ("daily", "hour"):
        raise SandboxError('RESOLUTION must be "daily" or "hour".')
    if resolution == "hour" and (header.get("TRADABLE_UNIVERSE") or opts or funds or header.get("FX_HEDGE")):
        raise SandboxError("Hourly mode takes an explicit UNIVERSE (no server universes, options, fundamentals or FX "
                           "hedge yet).")
    return {"universe": [str(u).upper() for u in uni], "start": str(header.get("START") or "2005-01-01")[:10],
            "resolution": resolution, "params": params, "benchmark": str(header.get("BENCHMARK") or "SPY").upper(),
            "holdout": str(header["HOLDOUT"])[:10] if header.get("HOLDOUT") else None,
            "tradable": tradable_spec(tradable), "account": account, "runtime": runtime,
            "fx_hedge": float(hedge) if hedge is not None else None, "options": opts, "fundamentals": funds,
            "mode": "event" if qc is not None or any(isinstance(n, ast.FunctionDef) and n.name == "on_bar" for n in tree.body) else "weights",
            "calendar": calendar.upper() if calendar else None, "qc": qc, "custom": custom}


STORE_DIR = HERE.parents[1] / "data" / "processed" / "quant_object_store"     # gitignored


def _store_path(cls_name: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_]", "_", cls_name)[:80] or "algorithm"
    return STORE_DIR / f"{safe}.json"


def load_object_store(cls_name: str) -> Dict[str, str]:
    """An algorithm's saved object store (empty if none)."""
    try:
        return json.loads(_store_path(cls_name).read_text())
    except Exception:                                                        # noqa: BLE001 — none saved yet
        return {}


def save_object_store(cls_name: str, data: Dict[str, str]) -> None:
    """Save an algorithm's object store (ignored above 10 MB)."""
    if not isinstance(data, dict) or sum(len(str(k)) + len(str(v)) for k, v in data.items()) > 10_000_000:
        return
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    _store_path(cls_name).write_text(json.dumps({str(k): str(v) for k, v in data.items()}))


def docker_status(refresh: bool = False) -> Dict[str, Any]:
    """Whether runs go to a container: the docker CLI, a running daemon and the sandbox image. Cached for a minute."""
    now = time.time()
    if not refresh and _DOCKER["ok"] is not None and now - _DOCKER["at"] < 60:
        return {"docker": _DOCKER["ok"], "reason": _DOCKER["why"], "image": IMAGE}
    ok, why = False, None
    if os.getenv("MACRO_SANDBOX_DOCKER", "1") == "0":
        why = "disabled (MACRO_SANDBOX_DOCKER=0)"
    elif not shutil.which("docker"):
        why = "docker is not installed"
    else:
        try:
            r = subprocess.run(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"], capture_output=True,
                               text=True, timeout=8)
            if r.returncode == 0:
                ok = True
            elif "Cannot connect" in (r.stderr or "") or "daemon" in (r.stderr or ""):
                why = "Docker is not running"
            else:
                why = f"the sandbox image {IMAGE} is not built (python -m api.quant.sandbox --build)"
        except Exception as e:                                              # noqa: BLE001
            why = f"docker check failed ({type(e).__name__})"
    _DOCKER.update(ok=ok, at=now, why=why)
    return {"docker": ok, "reason": why, "image": IMAGE}


def ensure_image() -> None:
    """Build the sandbox image (python:3.12-slim + the platform's numpy / pandas / scipy / scikit-learn / statsmodels).
    """
    import numpy as _np, pandas as _pd
    args = ["--build-arg", f"NUMPY={_np.__version__}", "--build-arg", f"PANDAS={_pd.__version__}"]
    for mod, arg in (("scipy", "SCIPY"), ("sklearn", "SKLEARN"), ("statsmodels", "STATSMODELS")):
        try:
            args += ["--build-arg", f"{arg}={__import__(mod).__version__}"]
        except ImportError:
            pass
    subprocess.run(["docker", "build", "-t", IMAGE, *args, str(IMAGE_DIR)], check=True)
    _DOCKER.update(ok=None)


LABEL = "macro.quant.sandbox"


def deadline_for(cpu: int) -> int:
    """Wall-clock seconds a run may take: the CPU budget + 90 s, capped by QUANT_SANDBOX_DEADLINE_S when set."""
    cap = os.environ.get("QUANT_SANDBOX_DEADLINE_S")
    d = int(cpu) + 90
    return max(5, min(d, int(cap))) if cap and cap.isdigit() else d


def _labels(job_id: Optional[str], deadline_s: int) -> list:
    from api.quant import jobs as _jobs
    now = int(time.time())
    return ["--label", f"{LABEL}=1", "--label", f"{LABEL}.job={job_id or 'none'}", "--label", f"{LABEL}.worker={_jobs.WORKER_ID}",
            "--label", f"{LABEL}.started={now}", "--label", f"{LABEL}.deadline={now + deadline_s}"]


def reconcile_containers(now: Optional[float] = None, job_state=None) -> List[Dict[str, Any]]:
    """Kill OWNED sandbox containers (label macro.quant.sandbox=1, name qsbx-*) that are past their wall-clock
    deadline, belong to a job that is no longer running, or whose job is unknown and older than its deadline.
    Containers without the label are never touched. Returns what was found and done."""
    from api.quant import jobs as _jobs
    now = time.time() if now is None else now
    try:
        out = subprocess.run(["docker", "ps", "--filter", f"label={LABEL}=1", "--format",
                              '{{.Names}}\t{{.Label "' + LABEL + '.job"}}\t{{.Label "' + LABEL + '.deadline"}}\t{{.Label "'
                              + LABEL + '.worker"}}'], capture_output=True, text=True, timeout=20)
    except Exception as e:                                       # noqa: BLE001 — no Docker: nothing to reconcile
        return [{"error": str(e)[:200]}]
    found = []
    state_of = job_state or (lambda jid: _jobs.job_state(jid))
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or not parts[0].startswith("qsbx-"):
            continue
        name, jid, dl, worker = parts[0], parts[1], parts[2], parts[3]
        try:
            deadline = float(dl)
        except ValueError:
            deadline = 0.0
        st = state_of(jid) if jid and jid != "none" else None
        why = ("past its wall-clock deadline" if now >= deadline else
               f"its job is {st}" if st in ("done", "failed", "cancelled", "interrupted") else None)
        if why:
            subprocess.run(["docker", "kill", name], capture_output=True, timeout=20)
        found.append({"container": name, "job": jid, "worker": worker, "deadline": deadline, "killed": bool(why), "reason": why})
    return found


def _execution_backend():
    status = docker_status()
    if (not status["docker"] and sys.platform.startswith("linux")
            and os.environ.get("ALLOW_UNSAFE_LOCAL_SANDBOX") != "1"):
        raise RuntimeError("Docker sandbox unavailable on Linux")
    return status


def _work_user(tmp):
    uid, gid = os.getuid(), os.getgid()
    if uid == 0:
        uid = gid = 65534
        if tmp.exists():
            os.chown(tmp, uid, gid)
    if tmp.exists():
        os.chmod(tmp, 0o700)
    return f"{uid}:{gid}"


def _docker_cmd(tmp: Path, name: str, cpu: int, extra: Optional[list] = None, runtime: str = "default",
                job_id: Optional[str] = None, deadline_s: Optional[int] = None) -> list:
    """A throwaway container: no network, read-only root, no capabilities, no privilege escalation, an unprivileged
    user, memory / CPU / process caps; only the run's temp folder (data in, result out) and the engine are mounted.
    runtime="full": the same container on QuantConnect's research environment (the LEAN image's Python, ~800 packages)
    for strategies that import libraries the platform image does not carry."""
    full = runtime == "full"
    image, python = (LEAN_IMAGE, "/opt/miniconda3/bin/python") if full else (IMAGE, "python")
    deadline_s = deadline_s or deadline_for(cpu)
    # the wall-clock deadline is enforced INSIDE the container (coreutils `timeout` sends SIGKILL to the strategy at the
    # deadline, and the container then exits and is removed), so it holds even if the API process dies
    return ["docker", "run", "--rm", "--name", name, *_labels(job_id, deadline_s), "--network", "none", "--read-only",
            "--tmpfs", "/tmp:rw,size=1g" if full else "/tmp:rw,size=256m",
            "--memory", "6g" if full else "4g", "--memory-swap", "6g" if full else "4g", "--cpus", "2",
            "--pids-limit", "256", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--ulimit", f"cpu={cpu}:{cpu}", "--ulimit", "nofile=1024:1024",
            "--user", _work_user(tmp), "--entrypoint", "timeout",
            "-v", f"{tmp}:/work:rw", "-v", f"{CHILD}:/engine/sandbox_child.py:ro",
            "-v", f"{ENGINE}:/engine/codelab.py:ro", "-v", f"{QCALGO}:/engine/qcalgo.py:ro",
            "-v", f"{FUTURES}:/engine/futures.py:ro",
            "-e", "HOME=/tmp", "-e", "QL_SCRATCH=/tmp", "-e", "QL_CONTAINER=1", "-e", "MPLCONFIGDIR=/tmp",
            "-e", "NUMBA_CACHE_DIR=/tmp", image,
            "-s", "KILL", str(int(deadline_s)), python,
            "-I", "/engine/sandbox_child.py", "/work", "/engine/codelab.py", "/engine/qcalgo.py", *(extra or [])]


# ── which libraries exist: the platform's own Python (the default sandbox image carries the same scientific stack) and
# QuantConnect's research environment in the LEAN image ─────────────────────────────────────────────────────────────
LEAN_IMAGE = os.getenv("MACRO_LEAN_IMAGE", "quantconnect/lean:latest")
_MODS: Dict[str, Any] = {}


# the default sandbox image (api/quant/sandbox_image) and the browser (Pyodide) carry the scientific stack
DEFAULT_RUNTIME = {"numpy", "pandas", "scipy", "sklearn", "statsmodels", "patsy", "dateutil", "pytz", "tzdata", "joblib",
                   "threadpoolctl", "six"}


def runtime_for(roots) -> str:
    """'default' (the platform image / the browser) or 'full' (QuantConnect's research environment in the LEAN image)
    for the libraries a strategy imports; a module found nowhere is reported with how to add a project file."""
    runtime = "default"
    for root, line, m in roots:
        if root in DEFAULT_RUNTIME or root in sys.stdlib_module_names:
            continue
        if root in lean_modules():
            runtime = "full"
            continue
        if not docker_status()["docker"] and local_module(root):        # the process sandbox runs the platform's Python
            continue
        raise SandboxError(f"Line {line}: there is no module '{m}'. If it is a file of your QuantConnect project, paste "
                           f"it below a line '# file: {m.replace('.', '/')}.py'. Installed: QuantConnect's research "
                           "environment — numpy, pandas, scipy, scikit-learn, statsmodels, torch, tensorflow, keras, "
                           "xgboost, lightgbm, catboost, TA-Lib, ta, arch, cvxpy, hmmlearn, pykalman, PyPortfolioOpt, "
                           "prophet, sktime, statsforecast, numba … (about 800 packages)"
                           + ("" if lean_modules() else "; start Docker (with the LEAN image) to use it"))
    return runtime


def lean_modules() -> set:
    """Top-level modules importable in the LEAN image's Python (cached per image)."""
    if "lean" in _MODS:
        return _MODS["lean"]
    mods: set = set()
    try:
        img = subprocess.run(["docker", "image", "inspect", LEAN_IMAGE, "--format", "{{.Id}}"], capture_output=True,
                             text=True, timeout=10).stdout.strip()
        if img:
            cache = HERE.parents[1] / "data" / "processed" / "lean_plugin" / f"modules-{img.split(':')[-1][:16]}.json"
            if cache.exists():
                mods = set(json.loads(cache.read_text()))
            else:
                r = subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "/opt/miniconda3/bin/python",
                                    LEAN_IMAGE, "-c", "import pkgutil, json, sys; print(json.dumps(sorted({m.name for m in "
                                    "pkgutil.iter_modules()} | set(sys.builtin_module_names) | set(sys.stdlib_module_names))))"],
                                   capture_output=True, text=True, timeout=120)
                if r.returncode == 0:
                    mods = set(json.loads(r.stdout.strip().splitlines()[-1]))
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_text(json.dumps(sorted(mods)))
    except Exception:                                                        # noqa: BLE001 — Docker off: none known
        mods = set()
    _MODS["lean"] = mods
    return mods


def local_module(root: str) -> bool:
    """Whether an import resolves locally (standard library or installed) — for the import allow-list check."""
    import importlib.util
    if root in sys.stdlib_module_names or root in sys.builtin_module_names:
        return True
    try:
        return importlib.util.find_spec(root) is not None
    except (ImportError, ValueError):
        return False


_DISCOVERED: Dict[str, Dict[str, Any]] = {}


def discover(code: str, timeout: int = 60) -> Dict[str, Any]:
    """Run a QuantConnect algorithm's initialize() in the sandbox (container, else the process sandbox) without data, to
    learn the tickers it adds when the static reader cannot follow them. Cached by the code's hash."""
    import hashlib
    import uuid
    key = hashlib.sha256(code.encode()).hexdigest()
    if key in _DISCOVERED:
        return _DISCOVERED[key]
    tmp = Path(tempfile.mkdtemp(prefix="qdisc_")).resolve()
    try:
        (tmp / "strategy.py").write_text(code)
        dk = _execution_backend()
        name = None
        if dk["docker"]:
            name = f"qdisc-{uuid.uuid4().hex[:12]}"
            cmd, env = _docker_cmd(tmp, name, timeout, ["--discover"]), {**os.environ}
        else:
            cmd = [sys.executable, "-I", str(CHILD), str(tmp), str(ENGINE), str(QCALGO), "--discover"]
            if sys.platform == "darwin" and shutil.which("sandbox-exec"):
                (tmp / "profile.sb").write_text(_profile(tmp))
                cmd = ["sandbox-exec", "-f", str(tmp / "profile.sb")] + cmd
            env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp), "TMPDIR": str(tmp), "LANG": "C.UTF-8"}
        try:
            subprocess.run(cmd, cwd=tmp, env=env, capture_output=True, text=True, timeout=timeout + 30,
                           preexec_fn=(lambda: _limits(timeout)) if os.name == "posix" and name is None else None)
        except subprocess.TimeoutExpired:
            if name:
                subprocess.run(["docker", "kill", name], capture_output=True, timeout=20)
            return {"universe": [], "error": "initialize() took too long to discover the universe"}
        try:
            out = json.loads((tmp / "result.json").read_text())
        except Exception:                                                    # noqa: BLE001
            out = {"universe": [], "error": "discovery produced no result"}
        if len(_DISCOVERED) > 200:
            _DISCOVERED.clear()
        _DISCOVERED[key] = out
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _profile(tmp: Path) -> str:
    py_prefix = Path(sys.prefix).resolve()
    base = Path(sys.base_prefix).resolve()
    allow_read = [str(py_prefix), str(base), str(tmp), str(ENGINE), str(CHILD), str(QCALGO), str(FUTURES)]
    reads = " ".join(f'(subpath "{p}")' if not p.endswith(".py") else f'(literal "{p}")' for p in allow_read)
    return f"""(version 1)
(allow default)
(deny network*)
(deny file-write*)
(allow file-write* (subpath "{tmp}") (literal "/dev/null"))
(deny file-read-data (subpath "/Users") (subpath "/private/etc") (subpath "/etc") (subpath "/Volumes"))
(allow file-read-data {reads})
"""


def _limits(cpu: int = TIMEOUT_S):              # runs in the child before exec
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_FSIZE, (50_000_000, 50_000_000))
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
    except (ValueError, OSError):
        pass
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (4_000_000_000, 4_000_000_000))
    os.setsid()


def _limits_with_deadline(cpu: int, deadline_s: int):
    """Process sandbox: the resource limits plus a wall-clock SIGALRM armed before exec (pending alarms survive exec
    and the default action terminates the process), so the deadline holds without the API process."""
    def f():
        _limits(cpu)
        import signal
        signal.alarm(int(deadline_s))
    return f


def _prepare(code: str, head: Dict[str, Any], costs: Optional[Dict[str, float]], light: bool, tmp: Path,
             say, cancelled=lambda: False) -> Dict[str, Any]:
    """Load and validate the data for a run and write it into `tmp` for the sandbox child (data.npz, meta.json,
    strategy.py). Returns the CPU allowance and the size. Runs in a helper process for large universes, so the web
    server stays responsive while thousands of price histories are prepared."""
    from api.quant import codelab, codeserver
    members = None
    if head.get("tradable") == "SP500_PIT":
        from api.quant import membership
        names, minfo = membership.universe_since(head["start"])
        universe = list(dict.fromkeys(head["universe"] + names))
        say(f"Loading prices for {len(universe)} past and present S&P 500 members (first run downloads them)…")
        data = codeserver.load_data(universe, head["start"], limit=codelab.LARGE_UNIVERSE_LIMIT, allow_missing=True,
                                    account=head["account"], options=head["options"], fundamentals=head["fundamentals"])
        members = membership.members_frame(data.close.index, data.tickers)
        # Explicit delisting events (the engine settles only these): a former member whose trading stopped more
        # than 10 sessions before the data ends AND that had already left the index by then — two independent
        # records of a real exit, not a feed gap. Effective (and known) on the session after its last bar.
        events = {}
        idx = data.close.index
        for c in data.tickers:
            if c in head["universe"]:
                continue
            obs = data.observed[c]
            if not obs.any():
                continue
            last = obs[obs].index[-1]
            k = idx.get_loc(last)
            if len(idx) - 1 - k > 10 and not bool(members[c].iloc[k + 1:].any()):
                when = str(idx[k + 1].date())
                events[c] = {"effective_date": when, "known_at": when, "reason": "left the S&P 500 and stopped trading"}
        data.provenance["delisting_events"] = events
        dropped = data.provenance.get("dropped_no_data") or []
        data.provenance["universe_selection"] = (
            f"TRADABLE_UNIVERSE 'SP500_PIT': point-in-time S&P 500 membership ({len(names)} names that were members "
            f"since {head['start']}); data.members says who was a member each day. {len(dropped)} former members have "
            "no free price history and are absent — a smaller, reported survivorship effect.")
        data.provenance["membership"] = minfo
        data.provenance.setdefault("data_inputs", {})["membership"] = codeserver.hash_frame(members.astype(float))
        cpu = TIMEOUT_S * 4
    elif head.get("tradable"):
        names = codeserver.tradable_universe(head["tradable"])
        universe = list(dict.fromkeys(head["universe"] + names))
        say(f"Loading prices for {len(universe)} tickers (first run downloads them; later runs use the cache)…")
        data = codeserver.load_data(universe, head["start"], limit=codelab.LARGE_UNIVERSE_LIMIT, allow_missing=True,
                                    account=head["account"], options=head["options"], fundamentals=head["fundamentals"])
        data.provenance["universe_selection"] = (f"TRADABLE_UNIVERSE '{head['tradable']}': today's list of "
                                                 f"{len(names)} names — retrospective / survivor-selected (names that failed "
                                                 "or were delisted earlier are absent)")
        cpu = TIMEOUT_S * (4 if len(universe) <= 1000 else 12)        # a 3,000-name global cross-section takes longer
    elif head.get("resolution") == "hour":
        say(f"Loading hourly bars for {len(head['universe'])} tickers (Yahoo 60-minute, cached a day)…")
        data = codeserver.load_hourly(head["universe"], head["start"], (head.get("qc") or {}).get("end"), head["account"])
        cpu = TIMEOUT_S * 4
    else:
        big = len(head["universe"]) > codelab.UNIVERSE_LIMIT
        if big:
            say(f"Loading prices for {len(head['universe'])} tickers (first run downloads them; later runs use the cache)…")
        data = codeserver.load_data(head["universe"], head["start"], limit=codelab.LARGE_UNIVERSE_LIMIT,
                                    account=head["account"], options=head["options"], fundamentals=head["fundamentals"])
        cpu = TIMEOUT_S * (4 if big else 1)
    codeserver.attach_custom(data, head.get("custom"))
    if head.get("calendar"):
        data = codeserver.account_session_data(data, head["calendar"])
        if members is not None:
            members = members.reindex(index=data.close.index, columns=data.tickers).fillna(False)
    if cancelled():
        raise SandboxError("Cancelled.")
    bm = codeserver.benchmark_series(head["benchmark"], data.close.index[0].strftime("%Y-%m-%d"), data.account_currency)
    arrays = {f: getattr(data, f).to_numpy(np.float64) for f in ("close", "open", "high", "low", "volume")}
    arrays["rf"] = data.rf.to_numpy(np.float64)
    arrays["vix"] = data.vix.to_numpy(np.float64)
    arrays["observed"] = data.observed.to_numpy(bool)
    arrays["usd_per_unit"] = data.usd_per_unit.to_numpy(np.float64)
    micro_cols = {}
    frames = {k: getattr(data, k, None) for k in ("tick_bps", "lot_value", "div_yield", "fx", "rf_ccy", "settle", "share_px")}
    frames.update({f"opt_{k}": v for k, v in data.opt.items()})          # synthetic options' analytics
    frames.update({f"fund_{k}": v for k, v in data.fund.items()})        # point-in-time fundamentals
    frames.update({f"cust_{k}": v for k, v in data.custom.items()})       # uploaded custom data
    for k, fr in frames.items():                                           # market rules (float32 keeps it small)
        if fr is not None:
            arrays[f"m_{k}"] = fr.to_numpy(np.float32)
            micro_cols[k] = [str(c) for c in fr.columns]
    if members is not None:
        arrays["members"] = members.to_numpy(bool)
    cv = getattr(data, "contract_value", None)                            # futures: one contract's value (§116)
    if cv is not None:
        arrays["contract_value"] = cv.to_numpy(np.float64)
        micro_cols["_contract_value"] = [str(c) for c in cv.columns]
    arrays["dates"] = data.close.index.values.astype("datetime64[ns]").astype(np.int64)
    if bm is not None:
        arrays["benchmark"] = bm.reindex(data.close.index).to_numpy(np.float64)
    np.savez(tmp / "data.npz", **arrays)
    (tmp / "meta.json").write_text(json.dumps({"tickers": data.tickers, "start": head["start"],
                                               "params": head["params"], "costs": costs or {},
                                               "rf_known": data.rf_known, "provenance": data.provenance,
                                               "instruments": data.instruments, "account_currency": data.account_currency,
                                               "micro_cols": micro_cols, "light": light}))
    (tmp / "strategy.py").write_text(code)
    return {"cpu": cpu, "tickers": len(data.tickers), "days": len(data.close)}


def _prepare_proc(code: str, costs: Optional[Dict[str, float]], light: bool, tmp: str, q) -> None:
    """Helper-process entry point: prepare the data, sending progress and the outcome through `q`."""
    try:
        out = _prepare(code, check(code), costs, light, Path(tmp), lambda m: q.put(("progress", m)))
        q.put(("done", out))
    except Exception as e:                                      # noqa: BLE001 — reported to the parent
        q.put(("error", f"{type(e).__name__}: {e}"))


def run(code: str, costs: Optional[Dict[str, float]] = None, job: Optional[Any] = None, light: bool = False) -> Dict[str, Any]:
    """Evaluate user code in the sandbox; returns codelab.evaluate()'s JSON-able output. `job` (api/quant/jobs.py)
    receives progress and can cancel the run (the child process is killed)."""
    from api.quant import codelab
    head = check(code)
    say = (lambda m: job.progress(m)) if job is not None else (lambda m: None)
    cancelled = (lambda: job.cancelled) if job is not None else (lambda: False)
    tmp = Path(tempfile.mkdtemp(prefix="qsbx_")).resolve()
    try:
        if head.get("tradable") or len(head["universe"]) > codelab.UNIVERSE_LIMIT:
            prep = _prepare_elsewhere(code, costs, light, tmp, say, cancelled)
        else:
            prep = _prepare(code, head, costs, light, tmp, say, cancelled)
        cpu = prep["cpu"]
        deadline = deadline_for(cpu)
        qc_class = (head.get("qc") or {}).get("class")
        if qc_class:                                       # the algorithm's object store from earlier runs
            (tmp / "object_store.json").write_text(json.dumps({qc_class: load_object_store(qc_class)}))
        dk = _execution_backend()
        container = None
        if dk["docker"]:
            import uuid
            container = f"qsbx-{uuid.uuid4().hex[:12]}"
            cmd = _docker_cmd(tmp, container, cpu, runtime=head.get("runtime", "default"),
                              job_id=getattr(job, "id", None), deadline_s=deadline)
            env = {**os.environ}
            where = "an isolated container (no network, read-only, unprivileged)"
        else:
            cmd = [sys.executable, "-I", str(CHILD), str(tmp), str(ENGINE), str(QCALGO)]
            if sys.platform == "darwin" and shutil.which("sandbox-exec"):
                (tmp / "profile.sb").write_text(_profile(tmp))
                cmd = ["sandbox-exec", "-f", str(tmp / "profile.sb")] + cmd
            env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp), "TMPDIR": str(tmp), "LANG": "C.UTF-8",
                   "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
            where = f"the process sandbox ({dk['reason']})"
        say(f"Running your strategy in {where} — {prep['tickers']} tickers × {prep['days']} days…")
        out_f, err_f = open(tmp / "stdout.txt", "w"), open(tmp / "stderr.txt", "w")   # files: no pipe-buffer deadlock
        p = subprocess.Popen(cmd, cwd=tmp, env=env, stdout=out_f, stderr=err_f, text=True,
                             preexec_fn=_limits_with_deadline(cpu, deadline) if os.name == "posix" and container is None else None)

        def _stop():
            if container:
                subprocess.run(["docker", "kill", container], capture_output=True, timeout=20)
            p.kill()
            p.wait()
        t0 = time.time()
        while p.poll() is None:
            if job is not None and job.cancelled:
                _stop()
                raise SandboxError("Cancelled.")
            if time.time() - t0 > deadline + 15:             # backstop only: the deadline is enforced in the child
                _stop()
                raise SandboxError(f"Timed out: the strategy exceeded its wall-clock deadline of {deadline} s and was stopped.")
            time.sleep(0.25)
        out_f.close()
        err_f.close()
        stderr_text = (tmp / "stderr.txt").read_text(errors="replace")[-20000:]
        out_file = tmp / "result.json"
        if p.returncode in (-14, 142, 137, -9) and time.time() - t0 >= deadline - 2:   # the wall-clock deadline fired
            raise SandboxError(f"Timed out: the strategy exceeded its wall-clock deadline of {deadline} s and was stopped.")
        if p.returncode in (-24, -9, 152, 137):                     # SIGXCPU / SIGKILL from the CPU or memory limit
            raise SandboxError(f"The strategy used more than {cpu} s of CPU{' or 4 GB of memory' if container else ''} "
                               "and was stopped.")
        if p.returncode != 0 or not out_file.exists():
            err = stderr_text.strip().splitlines()
            msg = next((l for l in reversed(err) if l.strip()), f"exit code {p.returncode}")
            raise SandboxError(f"Strategy failed: {msg[-400:]}")
        res = json.loads(out_file.read_text())
        if res.get("error"):
            err = res["error"]
            if "blocked: ctypes" in err:
                err += (" — this library calls C code through ctypes (xgboost, lightgbm, TA-Lib …), which only the "
                        "Docker sandbox allows; start Docker, or run QuantConnect algorithms on real LEAN (Run).")
            raise SandboxError(err)
        store = (((res.get("execution") or {}).get("algorithm") or {}).get("object_store") or {})
        if qc_class and store.get("class") == qc_class:
            save_object_store(qc_class, store.get("data") or {})
        res.setdefault("provenance", {})["isolation"] = ("docker container (no network, read-only filesystem, no "
                                                         "capabilities, unprivileged user)" if container else
                                                         f"process sandbox ({dk['reason']})")
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _prepare_elsewhere(code: str, costs: Optional[Dict[str, float]], light: bool, tmp: Path, say, cancelled) -> Dict[str, Any]:
    """_prepare in a separate process (spawned), relaying progress; killed on cancel."""
    import multiprocessing as mp
    import queue as _queue
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    proc = ctx.Process(target=_prepare_proc, args=(code, costs, light, str(tmp), q), daemon=True)
    proc.start()
    try:
        while True:
            if cancelled():
                proc.kill()
                raise SandboxError("Cancelled.")
            try:
                kind, val = q.get(timeout=0.5)
            except _queue.Empty:
                if not proc.is_alive():
                    raise SandboxError(f"Data preparation stopped unexpectedly (exit code {proc.exitcode}).")
                continue
            if kind == "progress":
                say(val)
            elif kind == "done":
                return val
            else:
                raise SandboxError(val)
    finally:
        proc.join(timeout=5)
        if proc.is_alive():
            proc.kill()


if __name__ == "__main__":                       # python -m api.quant.sandbox --build
    if "--build" in sys.argv:
        ensure_image()
        print(docker_status(refresh=True))


# ── research notebook (QuantConnect's QuantBook) ─────────────────────────────
NOTEBOOK_MAX_CELLS = 60
NOTEBOOK_MAX_CELL = 20_000
NOTEBOOK_TIMEOUT_S = 120
NOTEBOOK_START = "2010-01-04"


def notebook_tickers(cells) -> Dict[str, Any]:
    """The securities the cells add with a literal ticker (qb.add_equity("SPY"), add_crypto, add_forex, add_future),
    mapped to the platform's symbols, and whether any asks for Resolution.HOUR (or finer) — read without running."""
    from api.quant import qcalgo
    adds, hourly = [], False
    for c in cells:
        for n in ast.walk(ast.parse(c)):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)):
                continue
            m = qcalgo._snake(n.func.attr)
            if m not in ("add_equity", "add_crypto", "add_forex", "add_future"):
                continue
            if not n.args or not isinstance(n.args[0], ast.Constant) or not isinstance(n.args[0].value, str):
                lit = qcalgo._lit(n.args[0]) if n.args else None
                if not isinstance(lit, str):
                    raise SandboxError(f"{n.func.attr}(...) on line {n.lineno}: the notebook needs a literal ticker to load "
                                       "its data before running.")
                t = lit
            else:
                t = n.args[0].value
            if m == "add_forex":
                t = t.upper() if t.upper().endswith("=X") else f"{t.upper()}=X"
            elif m == "add_crypto":
                t = qcalgo.crypto_yahoo(t.upper())[0]
            elif m == "add_future":
                t = qcalgo._fut().yahoo(t)
            else:
                t = t.upper()
            adds.append(t)
            res = [qcalgo._lit(a) for a in n.args[1:2]] + [qcalgo._lit(k.value) for k in n.keywords if k.arg == "resolution"]
            hourly |= any(r in (qcalgo.Resolution.HOUR, qcalgo.Resolution.MINUTE, qcalgo.Resolution.SECOND,
                                qcalgo.Resolution.TICK) for r in res)
    return {"tickers": list(dict.fromkeys(adds)), "resolution": "hour" if hourly else "daily"}


def notebook_run(cells: List[str], upto: Optional[int] = None) -> Dict[str, Any]:
    """Run notebook cells 0..upto in one sandboxed child (the strategy sandbox's rules and lockdown): each cell's
    printed output, the value of its last expression and its charts. Cells replay from the top on every run, so a
    result never depends on the order cells were run in."""
    import uuid
    from api.quant import codeserver
    if not cells or len(cells) > NOTEBOOK_MAX_CELLS or any(len(c) > NOTEBOOK_MAX_CELL for c in cells):
        raise SandboxError(f"A notebook has 1–{NOTEBOOK_MAX_CELLS} cells of up to {NOTEBOOK_MAX_CELL:,} characters.")
    n = len(cells) if upto is None else max(0, min(int(upto), len(cells) - 1)) + 1
    cells = [c or "" for c in cells[:n]]
    for i, c in enumerate(cells):
        try:
            vet(c or "pass")
        except SandboxError as e:
            raise SandboxError(f"Cell {i + 1}: {e}")
    need = notebook_tickers(cells)
    if not need["tickers"]:
        raise SandboxError('Add a security first, e.g.  qb = QuantBook(); spy = qb.add_equity("SPY").symbol')
    if len(need["tickers"]) > 50:
        raise SandboxError("A notebook loads up to 50 securities.")
    if need["resolution"] == "hour":
        from api.quant.leanrun import HOUR_WINDOW_DAYS
        start = (pd.Timestamp.today().normalize() - pd.Timedelta(days=HOUR_WINDOW_DAYS - 50)).strftime("%Y-%m-%d")
        data = codeserver.load_hourly(need["tickers"], start)
    else:
        data = codeserver.load_data(need["tickers"], NOTEBOOK_START, allow_missing=True)
    tmp = Path(tempfile.mkdtemp(prefix="qnb_")).resolve()
    try:
        arrays = {f: getattr(data, f).to_numpy(np.float64) for f in ("close", "open", "high", "low", "volume")}
        arrays["observed"] = data.observed.to_numpy(bool)
        arrays["rf"] = data.rf.to_numpy(np.float64)
        arrays["dates"] = data.close.index.values.astype("datetime64[ns]").astype(np.int64)
        np.savez(tmp / "data.npz", **arrays)
        (tmp / "meta.json").write_text(json.dumps({"tickers": data.tickers, "instruments": data.instruments}))
        (tmp / "cells.json").write_text(json.dumps(cells))
        dk = _execution_backend()
        name = None
        if dk["docker"]:
            name = f"qnb-{uuid.uuid4().hex[:12]}"
            cmd, env = _docker_cmd(tmp, name, NOTEBOOK_TIMEOUT_S, ["--notebook"]), {**os.environ}
        else:
            cmd = [sys.executable, "-I", str(CHILD), str(tmp), str(ENGINE), str(QCALGO), "--notebook"]
            if sys.platform == "darwin" and shutil.which("sandbox-exec"):
                (tmp / "profile.sb").write_text(_profile(tmp))
                cmd = ["sandbox-exec", "-f", str(tmp / "profile.sb")] + cmd
            scratch = tmp / "scratch"                     # matplotlib's cache and temp files (writable; §124)
            scratch.mkdir()
            env = {"PATH": "/usr/bin:/bin", "HOME": str(scratch), "TMPDIR": str(scratch), "LANG": "C.UTF-8",
                   "QL_SCRATCH": str(scratch), "MPLCONFIGDIR": str(scratch),
                   "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        try:
            p = subprocess.run(cmd, cwd=tmp, env=env, capture_output=True, text=True, timeout=NOTEBOOK_TIMEOUT_S + 30,
                               preexec_fn=(lambda: _limits(NOTEBOOK_TIMEOUT_S)) if os.name == "posix" and name is None else None)
        except subprocess.TimeoutExpired:
            if name:
                subprocess.run(["docker", "kill", name], capture_output=True, timeout=20)
            raise SandboxError(f"The notebook took longer than {NOTEBOOK_TIMEOUT_S} s.")
        try:
            out = json.loads((tmp / "result.json").read_text())
        except Exception:                                                    # noqa: BLE001
            raise SandboxError("The notebook produced no result: " + (p.stderr or "")[-400:])
        out["data"] = {"tickers": data.tickers, "resolution": need["resolution"],
                       "from": str(data.close.index[0])[:16], "to": str(data.close.index[-1])[:16],
                       "where": "an isolated container" if name else f"the process sandbox ({dk['reason']})"}
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
