"""Tool B — CBJ guidance retrieval over the official-source knowledge base."""
from haqak.tools.retrieval import search_cbj_guidance


def test_escalation_query_returns_faq_q8_with_url():
    res = search_cbj_guidance("customer not convinced with provider response escalate complaint to CBJ", k=3)
    assert res["hits"], res
    top = res["hits"][0]
    assert top["locator"] == "FAQ Q8"
    assert top["url"].startswith("https://www.cbj.gov.jo/")
    assert "30 days" in top["text"]


def test_arabic_query_is_expanded():
    res = search_cbj_guidance("شكوى البنك المركزي رد مقدم الخدمة", k=3)
    assert res["hits"]


def test_every_hit_is_traceable():
    res = search_cbj_guidance("fees and commissions", k=5)
    for h in res["hits"]:
        assert h["title"] and h["url"] and h["locator"] and h["text"]


def test_irrelevant_query_returns_nothing_rather_than_noise():
    res = search_cbj_guidance("zebra volcano spaceship", k=3)
    assert res["hits"] == []


def test_every_official_basis_pointer_resolves():
    """If the knowledge base is rebuilt and a locator (e.g. 'FAQ Q8') moves, a requirement would
    silently lose its official citation. This test makes that loud."""
    from haqak.agent.requirements import REQUIREMENTS, requirement_basis
    for req_id, r in REQUIREMENTS.items():
        if r["basis"]:
            b = requirement_basis(req_id)
            assert b is not None, f"{req_id}: basis {r['basis']} not found in data/kb/chunks.json"
            assert b["url"].startswith("https://www.cbj.gov.jo/")


def test_knowledge_base_chunks_are_traceable():
    import json
    from haqak.config import KB_CHUNKS_FILE, KB_MANIFEST_FILE
    chunks = json.loads(KB_CHUNKS_FILE.read_text(encoding="utf-8"))
    manifest_ids = {s["id"] for s in json.loads(KB_MANIFEST_FILE.read_text(encoding="utf-8"))["sources"]}
    ids = [c["chunk_id"] for c in chunks]
    assert len(ids) == len(set(ids))
    for c in chunks:
        assert c["source_id"] in manifest_ids and c["url"].startswith("https://www.cbj.gov.jo/")
        assert c["locator"] and c["text"].strip()


def test_arabic_query_is_expanded_with_the_glossary():
    r = search_cbj_guidance("رسوم البطاقة", k=3)
    assert r["expanded_query"] and "fees" in r["expanded_query"] and r["hits"]


def test_empty_query_returns_no_hits():
    assert search_cbj_guidance("   ")["hits"] == []
