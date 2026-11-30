import httpx

from pv_agents.tools.rxnorm import normalize_drug


def rxnav(routes: dict[str, dict]):
    """Fake RxNav keyed by path plus the 'name'/'search' or 'term' parameters."""

    def handler(request):
        p = request.url.params
        key = request.url.path.removeprefix("/REST/")
        if "name" in p:
            key += f"?{p['name']}|{p['search']}"
        if "term" in p:
            key += f"?{p['term']}"
        return httpx.Response(200, json=routes.get(key, {}))

    return handler


IN_PROPS = {"properties": {"rxcui": "1488564", "name": "dapagliflozin", "tty": "IN"}}


def test_brand_name_maps_to_ingredient(make_client):
    handler = rxnav({
        "rxcui.json?Farxiga|0": {"idGroup": {"rxnormId": ["1486972"]}},
        "rxcui/1486972/properties.json": {"properties": {"rxcui": "1486972", "name": "Farxiga", "tty": "BN"}},
        "rxcui/1486972/related.json": {"relatedGroup": {"conceptGroup": [
            {"tty": "IN", "conceptProperties": [{"rxcui": "1488564", "name": "dapagliflozin", "tty": "IN"}]},
        ]}},
    })
    r = normalize_drug("Farxiga", client=make_client(handler))
    assert r.ingredients == ["dapagliflozin"]
    assert r.ingredient_rxcuis == ["1488564"]
    assert r.method == "exact"
    assert r.matched_name == "Farxiga"


def test_ingredient_name_returns_itself(make_client):
    handler = rxnav({
        "rxcui.json?dapagliflozin|0": {"idGroup": {"rxnormId": ["1488564"]}},
        "rxcui/1488564/properties.json": IN_PROPS,
    })
    r = normalize_drug("dapagliflozin", client=make_client(handler))
    assert r.ingredients == ["dapagliflozin"]


def test_misspelling_falls_back_to_approximate_match(make_client):
    handler = rxnav({
        "approximateTerm.json?dapagliflozen": {"approximateGroup": {"candidate": [{"rxcui": "1488564", "rank": "1"}]}},
        "rxcui/1488564/properties.json": IN_PROPS,
    })
    r = normalize_drug("dapagliflozen", client=make_client(handler))
    assert r.method == "approximate"
    assert r.ingredients == ["dapagliflozin"]


def test_combination_product_lists_every_ingredient(make_client):
    handler = rxnav({
        "rxcui.json?Xigduo|0": {"idGroup": {"rxnormId": ["1"]}},
        "rxcui/1/properties.json": {"properties": {"rxcui": "1", "name": "Xigduo", "tty": "BN"}},
        "rxcui/1/related.json": {"relatedGroup": {"conceptGroup": [
            {"tty": "IN", "conceptProperties": [
                {"rxcui": "1488564", "name": "dapagliflozin"},
                {"rxcui": "6809", "name": "Metformin"},
            ]},
        ]}},
    })
    r = normalize_drug("Xigduo", client=make_client(handler))
    assert r.ingredients == ["dapagliflozin", "metformin"]


def test_unknown_drug_is_not_found(make_client):
    r = normalize_drug("notadrug", client=make_client(rxnav({})))
    assert r.method == "not_found"
    assert r.ingredients == []
