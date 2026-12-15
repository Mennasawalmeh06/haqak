"""TOOL B — Official CBJ guidance retrieval.

Genuine retrieval over the curated knowledge base (data/kb/chunks.json): TF-IDF vectors
(word 1-2 grams) + cosine similarity, computed at query time. Nothing is hard-coded:
results depend entirely on the query and the indexed official text.

The official sources are English. Arabic queries are expanded with a small, transparent
Arabic->English financial glossary (GLOSSARY below) so Arabic users still reach the right
passages. Each hit carries source title, URL, locator (page / FAQ number) and the passage.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from haqak.config import KB_CHUNKS_FILE

# Arabic term -> English expansion terms (used only for query expansion).
GLOSSARY: dict[str, str] = {
    "شكوى": "complaint", "شكاوى": "complaints", "اشتكي": "complaint", "أشتكي": "complaint",
    "البنك المركزي": "central bank CBJ", "بنك": "bank", "البنك": "bank", "مصرف": "bank",
    "رسوم": "fees commissions", "رسم": "fee", "عمولة": "commission", "عمولات": "commissions",
    "قرض": "loan credit facilities", "القرض": "loan", "تمويل": "finance loan microfinance",
    "قسط": "installment", "أقساط": "installments", "الأقساط": "installments",
    "فائدة": "interest rate", "الفائدة": "interest rate", "سعر الفائدة": "interest rate change",
    "بطاقة": "card credit card", "بطاقة ائتمان": "credit card", "ائتمان": "credit",
    "كشف حساب": "account statement", "كشوفات": "statements", "حساب": "account",
    "تأجيل": "defer deferral installment", "جدولة": "reschedule restructure",
    "عقد": "contract terms", "العقد": "contract", "شروط": "terms conditions",
    "احتيال": "fraud", "سرقة": "fraud unauthorized", "غير مصرح": "unauthorized transaction",
    "محفظة": "e-wallet", "محفظة إلكترونية": "e-wallet", "شيك": "cheque returned cheques",
    "شيكات": "cheques", "كفيل": "guarantor guarantee", "كفالة": "guarantee",
    "تعويض": "compensation compensated", "رد": "response", "الرد": "response",
    "تمويل أصغر": "microfinance", "شركة تمويل": "microfinance company",
    "إغلاق الحساب": "close account clearance certificate", "براءة ذمة": "clearance certificate",
    "تقرير ائتماني": "credit report CRIF", "حقوق": "rights", "مسؤوليات": "responsibilities",
    "شفافية": "transparency disclosure", "إفصاح": "disclosure", "تحويل": "transfer",
    "غرامة": "fines penalty late", "تأخير": "delay late", "مقدم الخدمة": "service provider",
}

_STOP = "english"


@dataclass
class Hit:
    chunk_id: str
    source_id: str
    title: str
    title_ar: str
    url: str
    locator: str
    text: str
    score: float

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class CBJRetriever:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loaded = False

    def _load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            self.chunks = json.loads(KB_CHUNKS_FILE.read_text(encoding="utf-8"))
            corpus = [f"{c['title']} {c['text']}" for c in self.chunks]
            self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words=_STOP, sublinear_tf=True,
                                              min_df=1, strip_accents="unicode")
            self.matrix = self.vectorizer.fit_transform(corpus)
            self._loaded = True

    @staticmethod
    def expand_query(query: str) -> str:
        extra = [en for ar, en in GLOSSARY.items() if ar in query]
        return f"{query} {' '.join(extra)}".strip()

    def search(self, query: str, k: int = 4, min_score: float = 0.04) -> dict:
        """Returns {query, expanded_query, hits:[...], elapsed_ms}."""
        self._load()
        t0 = time.perf_counter()
        expanded = self.expand_query(query)
        q_vec = self.vectorizer.transform([expanded])
        scores = linear_kernel(q_vec, self.matrix).ravel()
        order = scores.argsort()[::-1]
        hits: list[Hit] = []
        seen_text = set()
        for idx in order:
            s = float(scores[idx])
            if s < min_score or len(hits) >= k:
                break
            c = self.chunks[idx]
            key = c["text"][:120]
            if key in seen_text:
                continue
            seen_text.add(key)
            hits.append(Hit(c["chunk_id"], c["source_id"], c["title"], c.get("title_ar", ""), c["url"],
                            c["locator"], c["text"], round(s, 4)))
        return {"query": query, "expanded_query": expanded if expanded != query else None,
                "hits": [h.to_dict() for h in hits], "kb_size": len(self.chunks),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}


retriever = CBJRetriever()


def search_cbj_guidance(query: str, k: int = 4) -> dict:
    if not query or not re.search(r"\w", query):
        return {"query": query, "hits": [], "error": "empty query"}
    return retriever.search(query, k=k)
