"""Export the API's OpenAPI schema from the code, without a running server.

    python3 scripts/export_openapi.py [OUTPUT]          (default: openapi.json beside this repo's api/)

The frontend's pre-build step generates src/types/api-generated.ts from this file, so the build depends on the
checked-out code, not on whatever server happens to be listening on :8000. The app is imported but never started
(no lifespan, so no background loops, schedulers or broker connections), against a throw-away sqlite database and
ML research root, so importing it cannot touch the platform's real data. Paths keep route-registration order, which is fixed by the code, so the output is stable for a given checkout.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "openapi.json"
    scratch = Path(tempfile.mkdtemp(prefix="openapi-export-"))
    os.environ["DATABASE_URL"] = f"sqlite:///{scratch / 'export.db'}"
    os.environ["ML_RESEARCH_ROOT"] = str(scratch / "ml")
    os.environ["MACRO_NO_BACKGROUND"] = "1"
    # The app is imported, never served: it signs nothing, so it needs no real secret (api/config.py refuses to
    # import without one, and a fresh checkout has no .env).
    os.environ["JWT_SECRET"] = "schema-export-only-not-a-serving-secret"
    os.environ.pop("OMS_FIXTURE_BROKER", None)
    os.environ.pop("OMS_RECONCILER", None)
    sys.path.insert(0, str(ROOT))
    from api.main import app  # noqa: E402 — after the environment is isolated

    schema = app.openapi()
    out.write_text(json.dumps(schema, indent=2, default=str) + "\n")
    print(f"wrote {out} ({len(schema.get('paths', {}))} paths, scratch {scratch})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
