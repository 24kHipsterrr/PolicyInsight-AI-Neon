"""
PolicyInsight AI — RAG + Document Understanding layer.

Zero-setup mode: TF-IDF vector retrieval (scikit-learn) over chunked documents.
Upgraded mode: if ANTHROPIC_API_KEY is set, chat answers and clause extraction
are additionally synthesized by Claude, still grounded in the same retrieved,
citable chunks (retrieval never depends on the API key — only synthesis does).
"""
import os
import re
import io
import json
import uuid
import requests
from dataclasses import dataclass, field
from typing import List, Dict, Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import numpy as np

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
LLM_ENABLED = bool(ANTHROPIC_API_KEY)


def llm_available() -> bool:
    return LLM_ENABLED


def call_claude(system: str, user: str, max_tokens: int = 1200) -> Optional[str]:
    """Thin wrapper around the Anthropic Messages API. Returns None on any failure
    so callers can gracefully fall back to the offline heuristics."""
    if not LLM_ENABLED:
        return None
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": ANTHROPIC_MODEL,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        parts = [b["text"] for b in data.get("content", []) if b.get("type") == "text"]
        return "\n".join(parts).strip() or None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------

@dataclass
class Chunk:
    id: str
    doc_id: str
    doc_name: str
    doc_type: str  # "policy" | "data"
    section: str
    page: Optional[int]
    text: str


def chunk_text(text: str, doc_id: str, doc_name: str, doc_type: str, max_len: int = 700) -> List[Chunk]:
    """Split on clause/paragraph boundaries, tagging each chunk with an
    approximate section label so every citation can point somewhere real."""
    text = text.replace("\r\n", "\n")
    # Try to split on numbered clauses (e.g. "4.2", "Section 3", "Clause 5")
    clause_pattern = re.compile(r"(?=^\s*(?:Section|Clause|Article)?\s*\d+(?:\.\d+)*[\.\)]\s+)", re.MULTILINE)
    raw_parts = [p for p in clause_pattern.split(text) if p.strip()]
    if len(raw_parts) < 2:
        raw_parts = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(raw_parts) < 2:
        raw_parts = [text]

    chunks = []
    page = 1
    for i, part in enumerate(raw_parts):
        part = part.strip()
        if not part:
            continue
        # further split overly long parts
        sub_parts = [part[j:j + max_len] for j in range(0, len(part), max_len)] if len(part) > max_len else [part]
        for sp in sub_parts:
            m = re.match(r"\s*(?:Section|Clause|Article)?\s*(\d+(?:\.\d+)*)[\.\)]", sp)
            section = f"Clause {m.group(1)}" if m else f"Paragraph {i + 1}"
            chunks.append(Chunk(
                id=str(uuid.uuid4())[:8],
                doc_id=doc_id,
                doc_name=doc_name,
                doc_type=doc_type,
                section=section,
                page=page,
                text=sp.strip(),
            ))
        page += 1
    return chunks


# ---------------------------------------------------------------------------
# Document parsing
# ---------------------------------------------------------------------------

def parse_pdf(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join((p.extract_text() or "") for p in reader.pages)


def parse_docx(data: bytes) -> str:
    import docx
    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n\n".join(parts)


def parse_txt(data: bytes) -> str:
    return data.decode("utf-8", errors="ignore")


def parse_tabular(data: bytes, filename: str):
    """Returns a pandas DataFrame for csv/xlsx."""
    import pandas as pd
    if filename.lower().endswith(".csv"):
        return pd.read_csv(io.BytesIO(data))
    return pd.read_excel(io.BytesIO(data))


# ---------------------------------------------------------------------------
# Retriever
# ---------------------------------------------------------------------------

class Retriever:
    def __init__(self):
        self.chunks: List[Chunk] = []
        self._vectorizer: Optional[TfidfVectorizer] = None
        self._matrix = None

    def add_chunks(self, chunks: List[Chunk]):
        self.chunks.extend(chunks)
        self._rebuild()

    def _rebuild(self):
        if not self.chunks:
            self._vectorizer = None
            self._matrix = None
            return
        texts = [c.text for c in self.chunks]
        self._vectorizer = TfidfVectorizer(stop_words="english", max_features=5000, ngram_range=(1, 2))
        self._matrix = self._vectorizer.fit_transform(texts)

    def search(self, query: str, k: int = 5, doc_type: Optional[str] = None) -> List[Dict]:
        if not self.chunks or self._vectorizer is None:
            return []
        q_vec = self._vectorizer.transform([query])
        sims = cosine_similarity(q_vec, self._matrix)[0]
        order = np.argsort(-sims)
        results = []
        for idx in order:
            c = self.chunks[idx]
            if doc_type and c.doc_type != doc_type:
                continue
            if sims[idx] <= 0:
                continue
            results.append({
                "chunk_id": c.id,
                "doc_id": c.doc_id,
                "doc_name": c.doc_name,
                "doc_type": c.doc_type,
                "section": c.section,
                "page": c.page,
                "text": c.text,
                "score": round(float(sims[idx]), 4),
            })
            if len(results) >= k:
                break
        return results

    def clear(self):
        self.chunks = []
        self._vectorizer = None
        self._matrix = None
