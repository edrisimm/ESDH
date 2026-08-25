import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.gateway.config import settings
from src.gateway.services.cesdm_store import get_registry

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    registry = get_registry()

    logger.info("Loading CESDM schema from %s", settings.cesdm_schema_dir)
    try:
        registry.load_schema(settings.cesdm_schema_dir, settings.cesdm_library_yaml)
    except Exception as exc:
        logger.error("Failed to load CESDM schema: %s", exc)
        raise

    # No platform-wide default LakeFS repository — each project repository is
    # autoprovisioned on demand (MinIO bucket + LakeFS repo) on its first upload.
    # See services/lakefs_client.ensure_repository(), called from routers/ingress.py.

    yield

    logger.info("Shutting down Energy Systems Data Hub Gateway")


app = FastAPI(
    title="Energy Systems Data Hub Gateway",
    version="1.0",
    description=(
        "Semantic Lakehouse gateway for energy system data. "
        "Ingests CESDM model files, versions them in LakeFS, and catalogs them in Apache Jena Fuseki."
    ),
    lifespan=lifespan,
)

from src.gateway.routers import ingress, entities, schema, exports, search, catalog, repositories, versioning  # noqa: E402

app.include_router(ingress.router, tags=["ingress"])
app.include_router(entities.router, prefix="/models", tags=["entities"])
app.include_router(schema.router, prefix="/models", tags=["schema"])
app.include_router(exports.router, prefix="/models", tags=["exports"])
app.include_router(search.router, tags=["search"])
app.include_router(catalog.router, prefix="/catalog", tags=["catalog"])
app.include_router(repositories.router, tags=["repositories"])
app.include_router(versioning.router, prefix="/versioning", tags=["versioning"])


@app.get("/health", tags=["ops"])
async def health():
    registry = get_registry()
    classes = len(registry.known_classes())
    return {"status": "ok", "cesdm_classes_loaded": classes}
