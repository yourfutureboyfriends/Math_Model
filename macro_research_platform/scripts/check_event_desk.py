"""Exercise the event API in-process and render its responses in the desk integration suite."""
import asyncio
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from fastapi import FastAPI


async def capture():
    from api.routers.events import router

    app = FastAPI()
    app.include_router(router)
    responses = {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desk") as client:
        for event in ("us_cpi", "fomc"):
            for endpoint in (f"?event={event}&limit=24", f"/summary?event={event}&horizon=h0"):
                path = "/api/v1/research/events" + endpoint
                response = await client.get(path)
                response.raise_for_status()
                responses[path] = response.json()
    return responses


def main():
    from api import event_dataset

    root = Path(__file__).resolve().parents[1]
    vintage = root / "data" / "processed" / f"event_dataset_{event_dataset.VERSION}.json"
    event_dataset._MEM.update(d=json.loads(vintage.read_text()), t=datetime.now())
    with TemporaryDirectory() as work:
        os.environ["ML_RESEARCH_ROOT"] = work
        responses = Path(work) / "responses.json"
        responses.write_text(json.dumps(asyncio.run(capture())))
        subprocess.run(["node_modules/.bin/vitest", "run",
                        "src/components/sections/macro/EventDatasetSection.integration.test.tsx"],
                       cwd=root / "frontend", env={**os.environ, "MACRO_EVENT_RESPONSES": str(responses)},
                       timeout=120, check=True)


if __name__ == "__main__":
    main()
