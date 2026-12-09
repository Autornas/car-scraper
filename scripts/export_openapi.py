"""
export_openapi.py — write the REST API's OpenAPI spec for the frontend.

    python scripts/export_openapi.py            writes frontend/src/api/openapi.json

The frontend turns it into TypeScript types (`npm run gen:api` in frontend/,
which runs this first), so a field renamed or added in web/api.py shows up
as a type error in the React code instead of a blank on the page. The live
site does not serve the spec; only /api/v1 routes are in it.
"""

import json
import sys
from pathlib import Path

from fastapi.openapi.utils import get_openapi

from web import api

OUT = Path(__file__).resolve().parents[1] / "frontend" / "src" / "api" / "openapi.json"


def spec():
    return get_openapi(title="Car deals API", version="1",
                       description="The website's REST API (scripts/web/api.py).",
                       routes=api.router.routes)


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"OpenAPI spec written to {out} ({len(api.router.routes)} routes)")


if __name__ == "__main__":
    main()
