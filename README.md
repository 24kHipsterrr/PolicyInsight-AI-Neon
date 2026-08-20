# PolicyInsight AI — Evidence-Backed Risk Intelligence Engine

An AI system that reasons across **policies/contracts + real-world data** to find
gaps, score risk explainably, and recommend action — with every claim traceable
to a source. Built for a hackathon; fully runnable locally, zero API key required.

## Run it (2 commands)

```bash
cd backend
pip install -r requirements.txt
python app.py
```

Open **http://localhost:5000** — the Flask app serves both the API and the frontend.

Click **"⚡ Load Demo Dataset"** then **"🧠 Run Full Analysis"** for the full experience
in under 5 seconds — no upload needed.

### Optional: LLM-enhanced mode

```bash
export ANTHROPIC_API_KEY=sk-ant-...
python app.py
```

With a key set, chat answers and are additionally synthesized by Claude
(`claude-sonnet-4-6`), still grounded only in the same retrieved, citable chunks.
Without a key, the app runs a fully offline extractive/rule-based fallback —
**the live demo never depends on internet access.**

## What's actually real here (not a mockup)

| Capability | Implementation |
|---|---|
| Multi-format ingestion | Real parsers: `pypdf`, `python-docx`, `pandas`/`openpyxl` for PDF/DOCX/CSV/XLSX/TXT |
| RAG retrieval | Real TF-IDF vectorization + cosine similarity over clause-level chunks (`scikit-learn`) — works fully offline |
| Requirement extraction | Regex/pattern-based clause parser pulling thresholds, deadlines, penalties, exception language from policy text |
| Policy → Data cross-analysis | Actually joins extracted requirements to matching dataset columns and computes real gaps from the uploaded numbers |
| Risk scoring | A transparent, weighted formula (rule importance, affected count, deadline proximity, evidence strength, potential impact, repetition) — every score ships with its factor breakdown, never a bare number |
| Contradiction detection | Compares thresholds for the same canonicalized metric across multiple policy sources |
| Exception detection | Flags exception language in the source clause and asks a genuinely unresolved question rather than guessing |
| Prediction | Simple linear-trend estimate over score history, explicitly labeled `PREDICTION / ESTIMATE` |
| What-if simulation | Deterministic scenario heuristic, explicitly labeled `SCENARIO ESTIMATE` — not a trained ML model |
| Reports | Real `.docx` (python-docx) and `.pptx` (python-pptx) generation from the live analysis, downloadable |
| Voice | Browser `speechSynthesis` — real text-to-speech, no extra service |

## What's simplified (and labeled as such in the UI)

- **Prediction and what-if simulation are transparent heuristics, not trained ML models.** They're clearly labeled as estimates everywhere they appear, per the product's own evidence-first principle — a compliance tool that fakes confidence would undercut its own premise.
- **Contradiction detection** currently compares *numeric threshold* clauses on the same topic; it doesn't yet do full semantic clause-conflict reasoning across arbitrary prose (that's the natural place to plug in an LLM-based clause comparator next).
- **Requirement extraction** is regex-based for the offline path; it's tuned to common phrasings ("must maintain X of at least Y%", "within N days") and will miss more creatively-worded clauses. This is exactly what upgrades most with an API key.

## Project structure

```
backend/
  app.py              Flask app + all API routes
  rag.py               parsing, chunking, TF-IDF retriever, optional Claude call
  engine.py            requirement extraction, gap/risk/contradiction/prediction/simulation engine
  report_export.py     docx + pptx generation
  demo_data/           engineered demo: 2 policies (with a real threshold conflict + an
                        exception clause), 2 datasets (24 vendors, deliberately failing
                        several thresholds; an incident log for deadline checks)
frontend/
  index.html           single-file app — "evidence ledger" design system
                        (Space Grotesk / IBM Plex Sans / IBM Plex Mono, brass evidence tags)
```

## Demo script (60 seconds)

1. **Load Demo Dataset** → 2 policies + 2 datasets ingest instantly.
2. **Run Full Analysis** → dashboard shows overall risk, 7 risks, 5 gaps, 1 real contradiction
   (the vendor policy requires ≥90% compliance, the MSA requires ≥96% — genuinely conflicting).
3. **Risk Cards** → expand the top card: what's wrong, who's affected (with real row counts from
   the CSV), evidence tags pointing at the exact clause and column, an exception check flagging
   the DPA-exemption clause as unresolved rather than guessed.
4. **Contradictions tab** → the 90%-vs-96% conflict, sourced to both documents.
5. **Predict & Simulate** → trend estimate, then type "resolve all critical risks" into the
   what-if box.
6. **Ask AI** → "What is the biggest risk?" — evidence-grounded, cites the exact source.
7. **Reports** → download the real `.docx` living report and `.pptx` executive deck.
