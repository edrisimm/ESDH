import httpx
from src.gateway.config import settings


class FusekiError(Exception):
    pass


class FusekiClient:
    def __init__(self):
        self._update_url = f"{settings.fuseki_url}/update"
        self._query_url = f"{settings.fuseki_url}/sparql"
        self._auth = (settings.fuseki_user, settings.fuseki_password)

    async def execute_update(self, sparql: str) -> None:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    self._update_url,
                    data={"update": sparql},
                    auth=self._auth,
                    timeout=30.0,
                )
        except httpx.HTTPError as exc:
            # Network-level failure (timeout, connection reset, etc.) — surface as a
            # FusekiError like a bad status code, so callers always get a clean 503
            # instead of an unhandled exception turning into a 500.
            raise FusekiError(f"Fuseki update request failed: {exc}") from exc
        if resp.status_code not in (200, 204):
            raise FusekiError(
                f"Fuseki update failed [{resp.status_code}]: {resp.text[:400]}"
            )

    async def execute_query(self, sparql: str) -> dict:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    self._query_url,
                    data={"query": sparql},
                    headers={"Accept": "application/sparql-results+json"},
                    auth=self._auth,
                    timeout=30.0,
                )
        except httpx.HTTPError as exc:
            raise FusekiError(f"Fuseki query request failed: {exc}") from exc
        if resp.status_code != 200:
            raise FusekiError(
                f"Fuseki query failed [{resp.status_code}]: {resp.text[:400]}"
            )
        return resp.json()


_fuseki_client: FusekiClient | None = None


def get_fuseki_client() -> FusekiClient:
    global _fuseki_client
    if _fuseki_client is None:
        _fuseki_client = FusekiClient()
    return _fuseki_client
