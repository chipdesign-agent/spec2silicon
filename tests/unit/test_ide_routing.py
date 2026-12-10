"""同路径媒体类型分派和 OpenAPI；不使用任何假 EDA 结果。"""

from fastapi import APIRouter, Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.v3.ide_contract import IDE_MEDIA_TYPE
from app.api.v3.ide_routing import install_ide_routes
from app.errors import ChipDesignError


class LegacyPayload(BaseModel):
    old_value: int


class ModernPayload(BaseModel):
    new_value: str


def subject() -> str:
    return "production"


def test_media_dispatch_preserves_old_dto_and_dependency_overrides() -> None:
    app = FastAPI()

    @app.post("/resource/{resource_id}", response_model=LegacyPayload)
    def old(resource_id: str, payload: LegacyPayload):
        return payload

    router = APIRouter()

    @router.post("/resource/{resource_id}", response_model=ModernPayload)
    def new(resource_id: str, payload: ModernPayload, actor: str = Depends(subject)):
        return ModernPayload(new_value=f"{resource_id}:{actor}:{payload.new_value}")

    @router.get("/only-ide", response_model=ModernPayload)
    def only_ide(actor: str = Depends(subject)):
        return ModernPayload(new_value=actor)

    @app.exception_handler(ChipDesignError)
    async def error(request, exc):
        return JSONResponse(exc.public_dict(), status_code=exc.http_status)

    install_ide_routes(app, router)
    app.dependency_overrides[subject] = lambda: "test"
    with TestClient(app) as client:
        legacy = client.post("/resource/a", json={"old_value": 3})
        assert legacy.status_code == 200 and legacy.json() == {"old_value": 3}
        modern = client.post("/resource/a", json={"new_value": "hello"}, headers={"Accept": IDE_MEDIA_TYPE})
        assert modern.status_code == 200 and modern.json() == {"new_value": "a:test:hello"}
        for result in (legacy, modern):
            assert result.headers["Vary"] == "Accept" and result.headers["Cache-Control"] == "no-store"
        assert client.post("/resource/a", json={"old_value": 3}, headers={"Accept": IDE_MEDIA_TYPE}).status_code == 422
        assert client.post("/resource/a", json={"new_value": "hello"}).status_code == 422
        assert client.get("/only-ide").status_code == 406
        assert client.get("/only-ide", headers={"Accept": IDE_MEDIA_TYPE}).json() == {"new_value": "test"}
        for accept in ("application/vnd.chipdesign.ide.v99+json", IDE_MEDIA_TYPE + ";q=0"):
            rejected = client.post("/resource/a", json={"old_value": 3}, headers={"Accept": accept})
            assert rejected.status_code == 406 and rejected.headers["Vary"] == "Accept"
        schema = client.get("/openapi.json").json()
        body = schema["paths"]["/resource/{resource_id}"]["post"]["requestBody"]["content"]
        assert body["application/json"]["schema"]["$ref"].endswith("LegacyPayload")
        assert body[IDE_MEDIA_TYPE]["schema"]["$ref"].endswith("ModernPayload")
        assert client.get("/openapi.json").json() == schema
