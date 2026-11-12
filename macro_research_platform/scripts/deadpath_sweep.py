#!/usr/bin/env python3
"""Dead-path sweep for macro_research_platform.

Pass A: functions/methods defined but never referenced anywhere.
Pass B: dict keys produced in a `return {...}` under api/ but never read by any consumer.

Design notes (deliberately conservative -> candidate lists, not verdicts):
  * Python references are collected from the AST: Name, Attribute, ImportFrom/Import
    aliases, keyword-arg names, and *every string constant*. String constants matter
    because this repo dispatches on them: @sio.on(SUBSCRIBE_EVENT), getattr(obj, "name"),
    and f-string route decorators are all invisible to a naive call scan.
  * Frontend references are collected as bare identifier tokens AND as quoted strings,
    so both `payload.reference_price` and `row["reference_price"]` count as a read.
  * A name used by ANY class counts as a use of that method name (global namespace).
    This under-reports dead code rather than over-reporting it.
"""
import ast
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
BACKEND_DIRS = ["api", "src", "scripts"]
EXCLUDE_PARTS = {
    "node_modules", ".venv", "__pycache__", "site-packages", ".git",
    "dist", "build", ".next", "coverage", "model_archive",
}
FRONTEND_DIR = ROOT / "frontend" / "src"

TOKEN_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
QUOTED_RE = re.compile(r"""['"`]([A-Za-z_$][A-Za-z0-9_$]*)['"`]""")
FRONTEND_EXT = {".ts", ".tsx", ".js", ".jsx"}


def excluded(path: Path) -> bool:
    return any(part in EXCLUDE_PARTS for part in path.parts)


def backend_py_files():
    for d in BACKEND_DIRS:
        base = ROOT / d
        if not base.exists():
            continue
        for p in sorted(base.rglob("*.py")):
            if not excluded(p):
                yield p
    tests = ROOT / "tests"
    if tests.exists():
        for p in sorted(tests.rglob("*.py")):
            if not excluded(p):
                yield p


def frontend_files():
    if not FRONTEND_DIR.exists():
        return
    for p in sorted(FRONTEND_DIR.rglob("*")):
        if p.suffix in FRONTEND_EXT and not excluded(p):
            yield p


# name -> list of "file:lineno:kind"
refs = defaultdict(list)
# (name) -> definition record
defs = {}
# returned dict keys: key -> {"producers": [...]}
produced_keys = defaultdict(list)


class Visitor(ast.NodeVisitor):
    def __init__(self, path: Path, src: str):
        self.path = path
        self.rel = str(path.relative_to(ROOT))
        self.src = src
        # stack of (funcname, is_return_dict_context)
        self.func_stack = []

    def note_ref(self, name, node, kind):
        if name:
            refs[name].append(f"{self.rel}:{node.lineno}:{kind}")

    # ---- references ----
    def visit_Name(self, node):
        self.note_ref(node.id, node, "name")
        self.generic_visit(node)

    def visit_Attribute(self, node):
        self.note_ref(node.attr, node, "attr")
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            for tok in TOKEN_RE.findall(node.value):
                self.note_ref(tok, node, "str")
        self.generic_visit(node)

    def visit_keyword(self, node):
        if node.arg:
            self.note_ref(node.arg, node, "kwarg")
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        for a in node.names:
            self.note_ref(a.name, node, "impfrom")
            # `from pkg import sub` -> also count the dotted module path as a ref,
            # otherwise every submodule of an imported package looks orphaned.
            if node.module:
                self.note_ref(f"{node.module}.{a.name}", node, "impfrom-dotted")
        self.generic_visit(node)

    def visit_Import(self, node):
        for a in node.names:
            self.note_ref(a.name, node, "import")
            self.note_ref(a.name.split(".")[-1], node, "import-tail")
        self.generic_visit(node)

    # ---- definitions ----
    def visit_FunctionDef(self, node):
        self._handle_func(node)

    def visit_AsyncFunctionDef(self, node):
        self._handle_func(node)

    def _decorator_reprs(self, node):
        out = []
        for d in node.decorator_list:
            try:
                out.append(ast.unparse(d))
            except Exception:
                out.append("<unparsable>")
        return out

    def _handle_func(self, node):
        decs = self._decorator_reprs(node)
        qual = f"{self.rel}:{node.lineno}"
        # Determine enclosing class for readability only.
        defs.setdefault(node.name, []).append({
            "site": qual,
            "decorators": decs,
            "lineno": node.lineno,
            "file": self.rel,
            "is_async": isinstance(node, ast.AsyncFunctionDef),
            "nbody": len(node.body),
        })
        self.func_stack.append(node.name)
        self.generic_visit(node)
        self.func_stack.pop()

    # ---- pass B: returned dict literal string keys ----
    def visit_Return(self, node):
        if node.value is not None and self.func_stack:
            self._collect_dict_keys(node.value, node)
        self.generic_visit(node)

    def _collect_dict_keys(self, value, node):
        targets = []
        if isinstance(value, ast.Dict):
            targets.append(value)
        elif isinstance(value, (ast.Await,)):
            pass
        # `return {**a, "k": v}` and nested one-level dicts are both caught here.
        for d in targets:
            for k in d.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    produced_keys[k.value].append({
                        "site": f"{self.rel}:{node.lineno}",
                        "func": self.func_stack[-1] if self.func_stack else "?",
                        "file": self.rel,
                    })

    def visit_ClassDef(self, node):
        self.note_ref(node.name, node, "classref")
        self.generic_visit(node)


parsed = 0
failed = []
for p in backend_py_files():
    try:
        src = p.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(src, filename=str(p))
    except SyntaxError as e:
        failed.append(f"{p.relative_to(ROOT)}: {e}")
        continue
    Visitor(p, src).visit(tree)
    parsed += 1

front_files = 0
for p in frontend_files():
    txt = p.read_text(encoding="utf-8", errors="replace")
    rel = str(p.relative_to(ROOT))
    front_files += 1
    for m in TOKEN_RE.finditer(txt):
        refs[m.group(0)].append(f"{rel}:{txt.count(chr(10), 0, m.start()) + 1}:fe-token")
    for m in QUOTED_RE.finditer(txt):
        refs[m.group(1)].append(f"{rel}:{txt.count(chr(10), 0, m.start()) + 1}:fe-str")

# ---------------- Pass A ----------------
def _registers(decorator_reprs):
    """True if any decorator plausibly registers the function somewhere."""
    for d in decorator_reprs:
        head = d.split("(")[0].strip().lstrip("@").strip()
        if "(" in d and head not in PURE_WRAPPER_DECORATORS:
            return True          # @something(...) -> presume a registry
        if head not in PURE_WRAPPER_DECORATORS and head:
            return True          # bare unknown decorator -> presume a registry
    return False


def _surface(rel_file):
    """api/ is the live product surface; src/ and scripts/ are the research library."""
    top = rel_file.split("/")[0]
    if top == "api":
        return "api"
    return top


# Decorators that wrap a function without registering it anywhere. Anything else
# that is *called* as a decorator is presumed to register the function into a
# registry the sweep cannot see -- e.g. @check(area, name) in
# scripts/audit_accuracy.py:102 appends to CHECKS, iterated at line 569.
PURE_WRAPPER_DECORATORS = {
    "property", "staticmethod", "classmethod", "lru_cache", "cache", "wraps",
    "cached_property", "overload", "final", "deprecated", "abstractmethod",
    "functools.lru_cache", "functools.cache", "functools.wraps",
    "torch.no_grad", "no_grad", "inference_mode",
    # NOTE: pydantic's @field_validator / @model_validator are NOT pure wrappers.
    # Pydantic discovers and dispatches them at class-construction time, so they
    # have no call site in the source. They must be treated as registering.
}

# Overrides a framework dispatches *by name*, so they carry no decorator and have no
# call site anywhere in this repo. Dunders are skipped separately; these are the rest.
FRAMEWORK_HOOKS = {
    "handle_starttag", "handle_endtag", "handle_data",       # html.parser.HTMLParser
    "handle_entityref", "handle_charref", "handle_comment",
    "model_post_init",                                       # pydantic
    "redirect_request",                                      # urllib.request.OpenerDirector
    "seekable", "readinto", "readable", "writable",          # io protocol
}

# Files reimplementing an external SDK. Their callers are user-authored scripts that
# live outside this repo, so an in-repo scan cannot see them and must not report them.
EXTERNAL_SDK_FILES = {
    "api/quant/qcalgo.py",       # QuantConnect Lean algorithm API
}

pass_a = []
for name, sites in sorted(defs.items()):
    if name.startswith("__") and name.endswith("__"):
        continue
    allrefs = refs.get(name, [])
    # Exclude self-references at the definition line itself.
    defsites = {s["site"] for s in sites}
    external = [r for r in allrefs if f"{r.rsplit(':', 2)[0]}:{r.rsplit(':', 2)[1]}" not in defsites]
    if external:
        continue
    decs = [d for s in sites for d in s["decorators"]]
    if _registers(decs):
        continue
    if name.startswith("test_"):
        continue
    if name.startswith("pytest_"):      # pytest hooks, dispatched by the runner
        continue
    if name in FRAMEWORK_HOOKS:
        continue
    if all(s["file"] in EXTERNAL_SDK_FILES for s in sites):
        continue
    pass_a.append({
        "name": name,
        "sites": [s["site"] for s in sites],
        "decorators": decs,
        "nbody": sum(s["nbody"] for s in sites),
        "files": sorted({s["file"] for s in sites}),
        "surface": _surface(sites[0]["file"]),
    })

# ---------------- Pass B ----------------
# A key is "read" if it shows up as a frontend token/string, or as a Python string
# constant in a file that does NOT produce it.
producer_files = {k: {p["file"] for p in v} for k, v in produced_keys.items()}
pass_b = []
for key, producers in sorted(produced_keys.items()):
    # Only the api/ surface is a product contract; src/ return shapes are
    # consumed by other research code and by notebooks we cannot see.
    api_producers = [p for p in producers if p["file"].startswith("api/")]
    if not api_producers:
        continue
    # Short or non-distinctive keys are usually generic table columns rendered
    # by Object.entries() / a column config, so they never appear literally.
    if len(key) < 6 and "_" not in key:
        continue
    pfiles = {p["file"] for p in api_producers}
    allrefs = refs.get(key, [])
    fe = [r for r in allrefs if ":fe-token" in r or ":fe-str" in r]
    if fe:
        continue
    be_str = [
        r for r in allrefs
        if r.endswith(":str") and r.split(":")[0] not in pfiles
    ]
    if be_str:
        continue
    pass_b.append({
        "key": key,
        "producers": [p["site"] for p in api_producers],
        "funcs": sorted({p["func"] for p in api_producers}),
        "files": sorted(pfiles),
        "local_str_refs": len([r for r in allrefs if r.endswith(":str")]),
    })

report = {
    "meta": {
        "root": str(ROOT),
        "backend_files_parsed": parsed,
        "backend_syntax_errors": failed,
        "frontend_files_scanned": front_files,
        "distinct_defined_names": len(defs),
        "distinct_produced_keys": len(produced_keys),
    },
    "pass_a_defined_never_called": pass_a,
    "pass_b_returned_never_read": pass_b,
}
out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/tmp/deadpath_report.json")
out.write_text(json.dumps(report, indent=1))
print(json.dumps(report["meta"], indent=1))
print(f"PASS A candidates: {len(pass_a)}")
print(f"PASS B candidates: {len(pass_b)}")
print(f"wrote {out}")
