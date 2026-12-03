import httpx

from pv_agents.tools.pubmed import build_query, fetch_abstracts, parse_pubmed_xml, search_pubmed

XML = """<?xml version="1.0" ?>
<PubmedArticleSet>
 <PubmedArticle>
  <MedlineCitation>
   <PMID>111</PMID>
   <Article>
    <Journal><Title>Drug Safety</Title><JournalIssue><PubDate><Year>2020</Year></PubDate></JournalIssue></Journal>
    <ArticleTitle>SGLT2 inhibitors and <i>Fournier's</i> gangrene</ArticleTitle>
    <Abstract>
     <AbstractText Label="BACKGROUND">Cases were reported.</AbstractText>
     <AbstractText Label="RESULTS">An association was found.</AbstractText>
    </Abstract>
    <PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>
   </Article>
  </MedlineCitation>
  <PubmedData><ArticleIdList>
   <ArticleId IdType="pubmed">111</ArticleId><ArticleId IdType="doi">10.1/abc</ArticleId>
  </ArticleIdList></PubmedData>
 </PubmedArticle>
 <PubmedArticle>
  <MedlineCitation>
   <PMID>222</PMID>
   <Article>
    <Journal><Title>Some Journal</Title><JournalIssue><PubDate><MedlineDate>2019 Nov-Dec</MedlineDate></PubDate></JournalIssue></Journal>
    <ArticleTitle>A letter</ArticleTitle>
    <PublicationTypeList><PublicationType>Letter</PublicationType></PublicationTypeList>
   </Article>
  </MedlineCitation>
 </PubmedArticle>
</PubmedArticleSet>"""


def test_parse_structured_abstract_and_inline_tags():
    first, second = parse_pubmed_xml(XML)
    assert first.pmid == "111"
    assert first.title == "SGLT2 inhibitors and Fournier's gangrene"
    assert first.abstract == "BACKGROUND: Cases were reported.\nRESULTS: An association was found."
    assert first.year == 2020 and first.doi == "10.1/abc"
    assert first.evidence_id == "pmid-111"
    assert second.abstract == "" and second.year == 2019 and second.doi is None
    assert second.publication_types == ["Letter"]


def test_evidence_id_always_follows_pmid():
    paper = parse_pubmed_xml(XML)[0]
    assert paper.model_dump()["evidence_id"] == "pmid-111"
    # A wrong ID passed in is overwritten, so a citation can never point elsewhere
    forged = paper.model_copy(update={"evidence_id": "pmid-999"})
    assert type(paper).model_validate(forged.model_dump()).evidence_id == "pmid-111"


def test_build_query_uses_faers_term_safely():
    q = build_query("dapagliflozin", "FOURNIER^S GANGRENE")
    assert q == "\"dapagliflozin\"[Title/Abstract] AND \"FOURNIER'S GANGRENE\"[Title/Abstract]"


def test_search_returns_pmids(make_client):
    def handler(request):
        assert request.url.params["db"] == "pubmed"
        return httpx.Response(200, json={"esearchresult": {"count": "26", "idlist": ["111", "222"]}})

    r = search_pubmed("q", client=make_client(handler))
    assert r.total_count == 26 and r.pmids == ["111", "222"]


def test_fetch_keeps_requested_order(make_client):
    client = make_client(lambda r: httpx.Response(200, text=XML))
    papers = fetch_abstracts(["222", "111", "999"], client=client)
    assert [p.pmid for p in papers] == ["222", "111"]


def test_fetch_with_no_pmids_makes_no_request(make_client):
    def handler(request):
        raise AssertionError("should not be called")

    assert fetch_abstracts([], client=make_client(handler)) == []
