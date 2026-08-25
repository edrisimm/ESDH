import asyncio
import copy
import logging
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# Resolve CESDM toolbox. It lives outside the src package tree.
_TOOLBOX_CANDIDATES = [
    Path("/app/cesdm_toolbox.py"),
    Path(__file__).parents[3] / "cesdm" / "sweet-cosi-cesdm" / "cesdm_toolbox.py",
    Path(__file__).parents[3] / "cesdm" / "cesdm_toolbox.py",
]


def _import_toolbox():
    import importlib.util

    # If we've already imported and registered the toolbox, reuse it.
    existing = sys.modules.get("cesdm_toolbox")
    if existing is not None:
        return existing

    for candidate in _TOOLBOX_CANDIDATES:
        if candidate.exists():
            # cesdm_toolbox.py does `from ear_toolbox import ...` — its sibling
            # module — so its parent dir must be importable, not just the file.
            parent = str(candidate.parent)
            if parent not in sys.path:
                sys.path.insert(0, parent)
            spec = importlib.util.spec_from_file_location("cesdm_toolbox", candidate)
            mod = importlib.util.module_from_spec(spec)
            # Register BEFORE exec_module, required so that from __future__ import annotations
            # + dataclass field resolution can find the module in sys.modules (Python 3.9+).
            sys.modules["cesdm_toolbox"] = mod
            spec.loader.exec_module(mod)
            return mod
    raise ImportError(
        "cesdm_toolbox.py not found. Tried: "
        + ", ".join(str(p) for p in _TOOLBOX_CANDIDATES)
    )


cesdm_toolbox = _import_toolbox()
Model = cesdm_toolbox.Model


class ModelRegistry:
    """In-memory LRU cache of validated CESDM models.

    Keyed by ``(repository, dataset_id)`` — never by ``dataset_id`` alone — so a
    caller in one project can never read, lock, or evict another project's
    in-memory model, even if it knows or guesses that project's dataset_id.
    """

    def __init__(self, max_size: int = 200):
        self._schema_model: Optional[Model] = None
        self._datasets: OrderedDict[Tuple[str, str], Model] = OrderedDict()
        self._locks: Dict[Tuple[str, str], asyncio.Lock] = {}
        self._max_size = max_size

    def load_schema(self, schema_dir: str, library_yaml: Optional[str] = None) -> None:
        m = Model()
        m.load_classes_from_yaml(schema_dir)
        m.resolve_inheritance()
        m.build_class_indexes()
        if library_yaml and Path(library_yaml).exists():
            try:
                m.import_library(library_yaml)
                logger.info("Library loaded from %s", library_yaml)
            except Exception as exc:
                logger.warning("Library import skipped: %s", exc)
        self._schema_model = m
        logger.info("CESDM schema loaded: %d classes", len(m.classes))

    def new_model(self) -> Model:
        if self._schema_model is None:
            raise RuntimeError("Schema not loaded. Call load_schema() first")
        m = copy.deepcopy(self._schema_model)
        # Clear library entity instances so incoming uploads start with a blank slate.
        # Class definitions (schemas) are preserved for validation; pre-loaded library
        # entities must not block uploads that legitimately redefine standard types
        # with scenario-specific attribute values.
        for cls in m.entities:
            m.entities[cls] = {}
        return m

    def store(self, repository: str, dataset_id: str, model: Model) -> None:
        key = (repository, dataset_id)
        if key in self._datasets:
            self._datasets.move_to_end(key)
        else:
            if len(self._datasets) >= self._max_size:
                oldest = next(iter(self._datasets))
                del self._datasets[oldest]
                # Intentionally keep the lock alive after eviction: callers that
                # acquired the lock before eviction must still coordinate with any
                # concurrent waiter rather than silently diverging onto a fresh lock.
            self._datasets[key] = model
            self._locks.setdefault(key, asyncio.Lock())

    def get(self, repository: str, dataset_id: str) -> Optional[Model]:
        return self._datasets.get((repository, dataset_id))

    def lock(self, repository: str, dataset_id: str) -> asyncio.Lock:
        return self._locks.setdefault((repository, dataset_id), asyncio.Lock())

    def known_classes(self) -> list[str]:
        if self._schema_model is None:
            return []
        return list(self._schema_model.classes.keys())

    def find_entity(self, model: Model, entity_id: str) -> Optional[Tuple[str, object]]:
        for cls_name, entities in model.entities.items():
            if entity_id in entities:
                return cls_name, entities[entity_id]
        return None


_registry: Optional[ModelRegistry] = None


def get_registry() -> ModelRegistry:
    global _registry
    if _registry is None:
        from src.gateway.config import settings

        _registry = ModelRegistry(max_size=settings.max_registry_size)
    return _registry
