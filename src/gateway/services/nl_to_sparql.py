import logging
import re

import httpx

from src.gateway.config import settings
from src.gateway.services.cesdm_store import get_registry
from src.gateway.services.rdf_builder import (
    GRAPH_CATALOG,
    GRAPH_SCENARIO_BASE,
    PREFIXES,
)

logger = logging.getLogger(__name__)

# Ollama can take well over the client library's default read timeout to load a
# model into memory on a cold start (first query after container start, or after
# the model has been evicted from memory). A short connect timeout still fails
# fast on a genuinely unreachable host.
_LLM_TIMEOUT = httpx.Timeout(120.0, connect=10.0)

DANGEROUS_PATTERN = re.compile(
    r"\b(INSERT|DELETE|DROP|CLEAR|LOAD|CREATE|COPY|MOVE|ADD|SERVICE)\b",
    re.IGNORECASE,
)
LIMIT_PATTERN = re.compile(r"\bLIMIT\b", re.IGNORECASE)


def _build_system_prompt(entity_classes: list[str]) -> str:
    classes_str = ", ".join(entity_classes[:30]) if entity_classes else "(none loaded)"
    return f"""You convert natural language questions into SPARQL 1.1 SELECT queries for an Apache Jena Fuseki endpoint.

RDF Prefixes:
{PREFIXES}

Named graph boundaries — CRITICAL:
- <{GRAPH_CATALOG}> — catalog index ONLY. Stores dataset-level metadata: who uploaded what, when, on which branch, and which entity class names are present. It does NOT contain individual entity instances or their attributes.
- <{GRAPH_SCENARIO_BASE}{{scenario_id}}> — scenario metadata (target year, region, resolution).
- <http://energy.ethz.ch/graph/dataset/{{dataset_id}}> — per-dataset system graph. Contains the actual entity instances and their attributes (e.g. cesdm:nominal_voltage, cesdm:nominal_power_capacity). CESDM attribute names are snake_case, never camelCase. Use GRAPH ?g to match any system graph when the dataset_id is not known in advance.

Rule: queries that filter on entity attributes (capacity, voltage, carrier, etc.) MUST federate across both the catalog graph (to find matching datasets) and GRAPH ?g (to reach entity attributes). Never look for entity attributes inside the catalog graph.

Predicates on dcat:Dataset nodes (in catalog graph):
  dcat:title, dcterms:identifier, dcat:version, dcat:format, dcat:issued, dcat:modified
  dcat:mediaType, dcat:conformsTo, dcat:description
  energy:storedIn (anyURI), energy:lakefsCommitId, energy:lakefsBranch
  energy:fileSize (long), energy:checksum, energy:validationStatus
  energy:validationWarningCount (integer), energy:entityCount (integer)
  energy:containsEntityClass (string literal, e.g. "ElectricalBus")
  energy:fileName (string literal - the exact uploaded filename; dcat:title is an
                  enriched human-facing summary that contains it, so match
                  filenames on energy:fileName or use CONTAINS on dcat:title)
  dcat:keyword (string literal - per-dataset semantic tags such as entity class
                names, geographic regions and region tokens, target year, and
                format. Prefer these for free-text/topic questions: they are the
                only catalog-level signal for words like "hydro" or "switzerland")
  energy:belongsToScenario (IRI)

Domain metadata on raw energy datasets (catalog graph, all OPTIONAL — present
only when the uploader supplied them). Prefer these over description parsing:
  energy:energyCarrier (string, e.g. "solar", "wind", "electricity")
  qudt:hasUnit (string, e.g. "W/m2", "MW", "kW")
  dcat:temporalResolution (xsd:duration, e.g. "PT1H"^^xsd:duration)
  dcterms:spatial (string, e.g. "CH")
  dcterms:license (IRI or string)
  dcterms:publisher / dcterms:source (string or IRI)
  dcat:theme (string), energy:measurementType (string)
  dcterms:temporal -> a dcterms:PeriodOfTime node carrying
                      dcat:startDate / dcat:endDate (xsd:dateTime)
  prov:wasAttributedTo (IRI of form energy:agent_{{owner}})
  prov:generatedAtTime (dateTime)

Predicates on energy:Scenario nodes (in scenario named graphs):
  energy:scenarioId, energy:scenarioName, energy:author, energy:createdAt
  energy:targetYear (integer), energy:geographicRegion, energy:spatialResolution
  energy:temporalResolution, energy:weatherYear (integer)
  energy:baselineScenario (IRI), energy:referenceScenario (IRI)

Known CESDM entity class names (for containsEntityClass filters):
{classes_str}

Rules:
- Emit only a SELECT or ASK query - no INSERT, DELETE, or DROP.
- Wrap the query in a ```sparql code block.
- If no LIMIT is specified, add LIMIT 100.

Examples:
Q: Find all datasets uploaded by alice
```sparql
SELECT ?dataset ?title ?stored WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset prov:wasAttributedTo energy:agent_alice ;
             dcat:title ?title ;
             energy:storedIn ?stored .
  }}
}} LIMIT 100
```

Q: Datasets targeting Switzerland after 2030
```sparql
SELECT ?dataset ?title ?year ?region WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ; dcat:title ?title ;
             energy:belongsToScenario ?sc .
  }}
  GRAPH ?sg {{
    ?sc energy:geographicRegion ?region ;
        energy:targetYear ?year .
    FILTER(?year > 2030 && CONTAINS(?region, "Switzerland"))
  }}
}} LIMIT 100
```

Q: Find hydro datasets in Switzerland
IMPORTANT: each dcat:keyword is a separate literal, so one ?kw variable can never
satisfy two different words at once. Bind one variable PER search term and put
each CONTAINS in its own FILTER — never AND two CONTAINS over the same variable.
```sparql
SELECT DISTINCT ?dataset ?title WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             dcat:keyword ?kwTopic , ?kwPlace .
    FILTER(CONTAINS(LCASE(?kwTopic), "hydro"))
    FILTER(CONTAINS(LCASE(?kwPlace), "switzerland"))
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?any . }}
  }}
}} LIMIT 100
```

Q: Hourly Swiss solar datasets with their units and licence
```sparql
SELECT ?dataset_id ?title ?unit ?licence WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             dcterms:identifier ?dataset_id ;
             dcat:title ?title ;
             energy:energyCarrier "solar" ;
             dcterms:spatial "CH" ;
             dcat:temporalResolution "PT1H"^^xsd:duration .
    OPTIONAL {{ ?dataset qudt:hasUnit ?unit . }}
    OPTIONAL {{ ?dataset dcterms:license ?licence . }}
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?any . }}
  }}
}} LIMIT 100
```

Q: Which datasets cover the year 2020?
```sparql
SELECT ?dataset_id ?title ?start ?end WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             dcterms:identifier ?dataset_id ;
             dcat:title ?title ;
             dcterms:temporal ?period .
    ?period dcat:startDate ?start ;
            dcat:endDate ?end .
    FILTER(YEAR(?start) <= 2020 && YEAR(?end) >= 2020)
  }}
}} LIMIT 100
```

Q: Anything about reservoirs or storage
```sparql
SELECT DISTINCT ?dataset ?title WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             dcat:keyword ?kw .
    FILTER(CONTAINS(LCASE(?kw), "reservoir") || CONTAINS(LCASE(?kw), "storage"))
  }}
}} LIMIT 100
```

Q: What entity classes does dataset ds_abc123 contain?
```sparql
SELECT ?cls WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:ds_abc123 energy:containsEntityClass ?cls .
  }}
}}
```

Q: Electrical buses with nominal voltage above 300
```sparql
SELECT ?dataset_id ?bus ?voltage WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             dcterms:identifier ?dataset_id ;
             energy:containsEntityClass "ElectricalBus" .
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?any . }}
  }}
  GRAPH ?g {{
    ?bus a cesdm:ElectricalBus ;
         cesdm:nominal_voltage ?voltage .
    FILTER(?voltage > 300)
  }}
}}
```

Q: Wind generators with nominal power above 500 in the main branch
Operational attributes like nominal_power_capacity live on the generation unit's DispatchView representation entity, not on the asset itself — join back to the asset via representsAsset:
```sparql
SELECT ?dataset_id ?unit ?power WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             dcterms:identifier ?dataset_id ;
             energy:lakefsBranch "main" ;
             energy:containsEntityClass "WindGenerationUnit" .
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?any . }}
  }}
  GRAPH ?g {{
    ?view a cesdm:Wind.DispatchView ;
          cesdm:representsAsset ?unit ;
          cesdm:nominal_power_capacity ?power .
    FILTER(?power > 500)
  }}
}}
```
"""


def _extract_sparql(text: str) -> str:
    m = re.search(r"```sparql\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    m = re.search(
        r"```\s*(SELECT|ASK|CONSTRUCT|DESCRIBE).*?```", text, re.DOTALL | re.IGNORECASE
    )
    if m:
        return m.group(0).replace("```", "").strip()
    return text.strip()


def _ensure_prefixes(sparql: str) -> str:
    """Prepend standard prefixes if the LLM omitted them (small models often do)."""
    if not re.search(r"^\s*PREFIX\s", sparql, re.IGNORECASE | re.MULTILINE):
        return PREFIXES + "\n" + sparql
    return sparql


def _ensure_limit(sparql: str, limit: int = 100) -> str:
    if not LIMIT_PATTERN.search(sparql):
        return sparql.rstrip(";").rstrip() + f"\nLIMIT {limit}"
    return sparql


def is_safe_sparql(sparql: str) -> bool:
    return not DANGEROUS_PATTERN.search(sparql)


# --- Template fallback (no API key) ---

_TEMPLATES = [
    (
        re.compile(r"(?:uploaded by|by\s+user|owner|author)\s+(\w+)", re.I),
        lambda m: (
            f"SELECT ?dataset ?title ?stored WHERE {{\n"
            f"  GRAPH <{GRAPH_CATALOG}> {{\n"
            f"    ?dataset prov:wasAttributedTo energy:agent_{m.group(1)} ;\n"
            f"             dcat:title ?title ;\n"
            f"             energy:storedIn ?stored .\n"
            f"  }}\n}}"
        ),
    ),
    (
        re.compile(r"region|country|geographic|geography", re.I),
        lambda m: (
            f"SELECT ?dataset ?title ?region WHERE {{\n"
            f"  GRAPH <{GRAPH_CATALOG}> {{ ?dataset dcat:title ?title ; energy:belongsToScenario ?sc . }}\n"
            f"  GRAPH ?sg {{ ?sc energy:geographicRegion ?region . }}\n"
            f"}}"
        ),
    ),
    (
        re.compile(r"year\s+(\d{{4}})|(\d{{4}})\s+target", re.I),
        lambda m: (
            f"SELECT ?dataset ?title ?year WHERE {{\n"
            f"  GRAPH <{GRAPH_CATALOG}> {{ ?dataset dcat:title ?title ; energy:belongsToScenario ?sc . }}\n"
            f"  GRAPH ?sg {{ ?sc energy:targetYear ?year . }}\n"
            f"}}"
        ),
    ),
    (
        re.compile(r"class|entity type|contains", re.I),
        lambda m: (
            f"SELECT ?dataset ?cls WHERE {{\n"
            f"  GRAPH <{GRAPH_CATALOG}> {{ ?dataset energy:containsEntityClass ?cls . }}\n"
            f"}}"
        ),
    ),
]

_DEFAULT_TEMPLATE = (
    f"SELECT ?dataset ?title ?issued WHERE {{\n"
    f"  GRAPH <{GRAPH_CATALOG}> {{\n"
    f"    ?dataset a dcat:Dataset ; dcat:title ?title ; dcat:issued ?issued .\n"
    f"  }}\n}} ORDER BY DESC(?issued)"
)


def _template_sparql(query: str) -> str:
    for pattern, builder in _TEMPLATES:
        m = pattern.search(query)
        if m:
            return builder(m)
    return _DEFAULT_TEMPLATE


async def translate(query: str, limit: int = 100) -> tuple[str, str]:
    """Returns (sparql, method) where method is 'llm' or 'template'."""
    if not settings.openai_api_key:
        logger.debug("No OPENAI_API_KEY. Using template fallback")
        sparql = _ensure_prefixes(_template_sparql(query))
        return _ensure_limit(sparql, limit), "template"

    try:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(
            api_key=settings.openai_api_key or "ollama",
            base_url=settings.llm_base_url or None,
            timeout=_LLM_TIMEOUT,
        )
        classes = get_registry().known_classes()
        system_prompt = _build_system_prompt(classes)
        resp = await client.chat.completions.create(
            model=settings.llm_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": query},
            ],
            max_tokens=512,
            temperature=0,
        )
        raw = resp.choices[0].message.content or ""
        sparql = _ensure_prefixes(_extract_sparql(raw))
        if not is_safe_sparql(sparql):
            logger.warning("LLM generated unsafe SPARQL. Falling back to template")
            return _ensure_limit(
                _ensure_prefixes(_template_sparql(query)), limit
            ), "template"
        return _ensure_limit(sparql, limit), "llm"
    except Exception as exc:
        logger.warning("LLM call failed (%s). Using template fallback", exc)
        return _ensure_limit(
            _ensure_prefixes(_template_sparql(query)), limit
        ), "template"
