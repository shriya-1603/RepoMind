from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from app.api.routes import router
from app.api.auth_routes import router as auth_router
from app.core.config import settings
from app.graph.neo4j_client import Neo4jClient


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    # Release the process-wide Neo4j connection pool on shutdown.
    Neo4jClient.shutdown()


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

# Compress large JSON responses (graph payloads for big repositories shrink ~10x)
app.add_middleware(GZipMiddleware, minimum_size=2048)

app.include_router(router)
app.include_router(auth_router)


@app.get('/')
def root() -> dict[str, str]:
    return {'message': 'RepoMind backend is running.'}
