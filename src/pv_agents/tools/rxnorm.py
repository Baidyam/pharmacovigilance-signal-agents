"""Drug name normalization through the NLM RxNorm API (RxNav).

Maps brand names, generic names and close misspellings to active ingredients,
so every agent searches for the same substance.
"""

from __future__ import annotations

from pv_agents.http import HttpClient, default_client
from pv_agents.schemas import DrugNormalization

RXNAV = "https://rxnav.nlm.nih.gov/REST"
MIN_INTERVAL = 0.06  # RxNav allows 20 requests per second


def _get(client: HttpClient, path: str, params: dict) -> dict:
    return client.get_json("rxnorm", f"{RXNAV}/{path}", params, min_interval=MIN_INTERVAL)


def _find_rxcui(client: HttpClient, name: str) -> tuple[str | None, str]:
    for search, method in ((0, "exact"), (1, "normalized")):
        ids = _get(client, "rxcui.json", {"name": name, "search": search}).get("idGroup", {}).get("rxnormId")
        if ids:
            return ids[0], method
    candidates = (
        _get(client, "approximateTerm.json", {"term": name, "maxEntries": 1})
        .get("approximateGroup", {})
        .get("candidate")
        or []
    )
    if candidates:
        return candidates[0]["rxcui"], "approximate"
    return None, "not_found"


def normalize_drug(name: str, client: HttpClient | None = None) -> DrugNormalization:
    """Resolve a drug name to its RxNorm ingredient(s).

    ``method`` says how the name matched. Treat "approximate" as a guess to confirm.
    """
    client = client or default_client()
    query = name.strip()
    rxcui, method = _find_rxcui(client, query)
    if rxcui is None:
        return DrugNormalization(
            query=query, rxcui=None, matched_name=None, ingredients=[], ingredient_rxcuis=[], method="not_found"
        )

    props = _get(client, f"rxcui/{rxcui}/properties.json", {}).get("properties") or {}
    if props.get("tty") == "IN":
        ingredients = [(rxcui, props["name"])]
    else:
        groups = _get(client, f"rxcui/{rxcui}/related.json", {"tty": "IN"}).get("relatedGroup", {}).get(
            "conceptGroup"
        ) or []
        ingredients = [
            (c["rxcui"], c["name"])
            for g in groups
            if g.get("tty") == "IN"
            for c in g.get("conceptProperties", [])
        ]

    return DrugNormalization(
        query=query,
        rxcui=rxcui,
        matched_name=props.get("name"),
        ingredients=[n.lower() for _, n in ingredients],
        ingredient_rxcuis=[i for i, _ in ingredients],
        method=method,
    )
