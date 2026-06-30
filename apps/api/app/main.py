from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.availability import router as availability_router
from app.api.data_health import router as data_health_router
from app.api.jobs import router as jobs_router
from app.api.matches import router as matches_router
from app.api.model import router as model_router
from app.api.model_promotion import router as model_promotion_router
from app.api.ops import router as ops_router
from app.api.predictions import router as predictions_router
from app.api.publication_evidence import router as publication_evidence_router
from app.api.players import router as players_router
from app.api.reports import router as reports_router
from app.api.teams import router as teams_router
from app.api.tournaments import router as tournaments_router

app = FastAPI(title="WC26 Prediction Cockpit API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3010",
        "http://127.0.0.1:3010",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(matches_router, prefix="/api")
app.include_router(availability_router, prefix="/api")
app.include_router(model_router, prefix="/api")
app.include_router(model_promotion_router, prefix="/api")
app.include_router(ops_router, prefix="/api")
app.include_router(predictions_router, prefix="/api")
app.include_router(publication_evidence_router, prefix="/api")
app.include_router(jobs_router, prefix="/api")
app.include_router(teams_router, prefix="/api")
app.include_router(players_router, prefix="/api")
app.include_router(reports_router, prefix="/api")
app.include_router(tournaments_router, prefix="/api")
app.include_router(data_health_router, prefix="/api")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
