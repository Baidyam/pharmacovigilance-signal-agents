"""PubMed search and abstract retrieval through NCBI E-utilities."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from pv_agents import config
from pv_agents.http import HttpClient, default_client
from pv_agents.schemas import Paper, PubMedSearch

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
TOOL_NAME = "pv-signal-agents"


def _min_interval() -> float:
    # NCBI allows 3 requests per second without a key, 10 with one
    return 0.11 if config.ncbi_api_key() else 0.35


def _identity() -> dict:
    params = {"tool": TOOL_NAME}
    if config.ncbi_email():
        params["email"] = config.ncbi_email()
    return params


def build_query(drug: str, event: str) -> str:
    """A PubMed query for a drug-event pair, matching titles and abstracts."""
    clean = lambda s: re.sub(r'["\[\]()]', "", s).replace("^", "'").strip()
    return f'"{clean(drug)}"[Title/Abstract] AND "{clean(event)}"[Title/Abstract]'


def search_pubmed(query: str, max_results: int = 20, client: HttpClient | None = None) -> PubMedSearch:
    """Search PubMed and return matching PMIDs, most relevant first."""
    client = client or default_client()
    data = client.get_json(
        "pubmed",
        f"{EUTILS}/esearch.fcgi",
        {"db": "pubmed", "term": query, "retmax": max_results, "sort": "relevance", "retmode": "json", **_identity()},
        secret_params={"api_key": config.ncbi_api_key()},
        min_interval=_min_interval(),
    )
    result = data["esearchresult"]
    return PubMedSearch(query=query, total_count=int(result["count"]), pmids=result.get("idlist", []))


def _text(element: ET.Element | None) -> str:
    # itertext keeps text inside inline tags such as <i> and <sup>
    return re.sub(r"\s+", " ", "".join(element.itertext())).strip() if element is not None else ""


def _year(article: ET.Element) -> int | None:
    pub_date = article.find(".//Journal/JournalIssue/PubDate")
    if pub_date is None:
        return None
    raw = pub_date.findtext("Year") or pub_date.findtext("MedlineDate") or ""
    found = re.search(r"\d{4}", raw)
    return int(found.group()) if found else None


def parse_pubmed_xml(xml_text: str) -> list[Paper]:
    papers = []
    root = ET.fromstring(xml_text)
    for record in root.findall("PubmedArticle"):
        citation = record.find("MedlineCitation")
        article = citation.find("Article")
        parts = []
        for block in article.findall("Abstract/AbstractText"):
            label = block.get("Label")
            body = _text(block)
            parts.append(f"{label}: {body}" if label else body)
        doi = next(
            (a.text for a in record.findall("PubmedData/ArticleIdList/ArticleId") if a.get("IdType") == "doi"),
            None,
        )
        papers.append(
            Paper(
                pmid=citation.findtext("PMID"),
                title=_text(article.find("ArticleTitle")),
                abstract="\n".join(parts),
                journal=article.findtext("Journal/Title"),
                year=_year(article),
                publication_types=[_text(p) for p in article.findall("PublicationTypeList/PublicationType")],
                doi=doi,
            )
        )
    return papers


def fetch_abstracts(pmids: list[str], client: HttpClient | None = None) -> list[Paper]:
    """Fetch titles, abstracts and metadata for PMIDs, in the order given."""
    if not pmids:
        return []
    client = client or default_client()
    xml_text = client.get_text(
        "pubmed",
        f"{EUTILS}/efetch.fcgi",
        {"db": "pubmed", "id": ",".join(pmids), "rettype": "abstract", "retmode": "xml", **_identity()},
        secret_params={"api_key": config.ncbi_api_key()},
        min_interval=_min_interval(),
    )
    by_pmid = {p.pmid: p for p in parse_pubmed_xml(xml_text)}
    return [by_pmid[p] for p in pmids if p in by_pmid]
