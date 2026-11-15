"""
Isolated Quant acceptance environment: a throwaway app database with two test accounts and, optionally, clearly
labelled paper-evidence fixtures (rendering / classification only — NOT real performance).

    python scripts/quant_iso_env.py /tmp/quant-iso [--evidence-fixtures]
    DATABASE_URL=sqlite:////tmp/quant-iso/app.db MACRO_NO_BACKGROUND=1 python -m uvicorn api.main:socket_app --port 8030
    (frontend: cd frontend && VITE_API_PORT=8030 npx vite --port 5190 --strictPort)

Passwords are generated at random and written to <dir>/credentials.txt (outside the repository); nothing secret is
stored in the repository. The live app database is never touched: DATABASE_URL must point inside <dir>.
"""
import os
import secrets
import sys
from pathlib import Path


def main() -> None:
    target = Path(sys.argv[1]).resolve()
    target.mkdir(parents=True, exist_ok=True)
    os.environ["DATABASE_URL"] = f"sqlite:///{target / 'app.db'}"
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from api.core import accounts
    accounts.invalidate_cache()
    accounts.migrate()
    pw = {u: "Iso-" + secrets.token_urlsafe(12) for u in ("quant", "analyst")}
    for u, p in pw.items():
        accounts.set_password(u, p)
    (target / "credentials.txt").write_text("\n".join(f"{u}:{p}" for u, p in pw.items()) + "\n")
    if "--evidence-fixtures" in sys.argv:
        from api.quant import store
        name = "TEST FIXTURE — evidence rendering (not real performance)"
        spec = {"kind": "code", "name": name, "code": "UNIVERSE=['SPY']"}
        d = store.deploy("quant", name, spec, "2026-11-02", 1e6, None, {"pending": True, "currency": "USD"}, "macro",
                         engine_version="fixture")
        c = store._conn()
        c.execute("UPDATE quant_deployments SET created_at='2026-11-02T20:00:00+00:00' WHERE id=?", (d["id"],))
        c.commit()
        d = store.get_deployment(d["id"])
        meta = {"spec_hash": d["spec_hash"], "engine_version": "fixture", "deployed_created_at": d["created_at"], "execution": "fixture"}
        for asof, at in (("2026-11-02", "2026-11-02T21:30:00+00:00"), ("2026-11-03", "2026-11-03T21:30:00+00:00"),
                         ("2026-11-04", "2026-11-05T15:00:00+00:00")):
            store.log_decision(d["id"], asof, {"SPY": 1.0}, d["spec_hash"], "fixture", at)
        for day, ret, prior, now in (("2026-11-03", 0.004, "2026-11-02", "2026-11-03T22:00:00+00:00"),   # prospective
                                     ("2026-11-04", -0.002, "2026-11-03", "2026-11-12T09:00:00+00:00"),  # late result
                                     ("2026-11-05", 0.001, "2026-11-04", "2026-11-05T22:00:00+00:00"),   # late decision
                                     ("2026-11-06", 0.003, "2026-11-05", "2026-11-12T09:00:00+00:00")):  # catch-up
            store.append_live(d["id"], [(day, ret, ret)], meta, {day: prior}, now=now)
        c.execute("INSERT INTO paper_daily (deployment_id, date, ret, ret_usd, recorded_at) VALUES (?,?,?,?,?)",
                  (d["id"], "2026-11-09", 0.0, 0.0, "2026-11-10T00:00:00+00:00"))                       # legacy
        c.commit()
        store.record_correction(d["id"], "2026-11-03", 0.004, 0.0052, meta)
    print(f"Isolated database: {target / 'app.db'}; credentials in {target / 'credentials.txt'}")


if __name__ == "__main__":
    main()
