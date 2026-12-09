"""The frontend's copy of the API spec must match the API itself."""

import json

import export_openapi


def test_frontend_spec_is_up_to_date():
    saved = json.loads(export_openapi.OUT.read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(export_openapi.spec())), (
        "frontend/src/api/openapi.json is out of date: run `npm run gen:api` in frontend/")


def test_every_v1_route_is_in_the_spec():
    paths = export_openapi.spec()["paths"]
    assert "/api/v1/cars" in paths and "/api/v1/admin/jobs" in paths
    assert all(path.startswith("/api/v1/") for path in paths)
