import os
import io
import uuid
import json
from datetime import datetime

from flask import Flask, request, jsonify, send_file, send_from_directory

import rag
import engine

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(BASE_DIR, "..", "frontend")

app = Flask(__name__)


@app.after_request
def add_cors_headers(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "*"
    return resp

# ---------------------------------------------------------------------------
# In-memory state (single-session demo store; fine for a hackathon build)
# ---------------------------------------------------------------------------
STATE = {
    "docs": {},          # doc_id -> {name, type, kind(policy/data), text?}
    "datasets": {},      # name -> pandas.DataFrame
    "retriever": rag.Retriever(),
    "requirements": [],
    "analysis": None,
    "history_scores": [],   # for predictive trend demo
    "audit_log": [],
}


def log(event, detail=""):
    STATE["audit_log"].append({
        "time": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
        "event": event,
        "detail": detail,
    })


def reset_state():
    STATE["docs"] = {}
    STATE["datasets"] = {}
    STATE["retriever"] = rag.Retriever()
    STATE["requirements"] = []
    STATE["analysis"] = None
    STATE["history_scores"] = []
    STATE["audit_log"] = []


# ---------------------------------------------------------------------------
# Ingestion helpers
# ---------------------------------------------------------------------------

def ingest_text_doc(name: str, text: str, kind: str):
    doc_id = str(uuid.uuid4())[:8]
    STATE["docs"][doc_id] = {"name": name, "kind": kind, "text": text}
    chunks = rag.chunk_text(text, doc_id, name, "policy" if kind == "policy" else "data")
    STATE["retriever"].add_chunks(chunks)
    if kind == "policy":
        reqs = engine.extract_requirements(chunks)
        STATE["requirements"].extend(reqs)
    log("Document ingested", f"{name} ({kind}), {len(chunks)} chunks")
    return doc_id, len(chunks)


def ingest_dataset(name: str, df):
    STATE["datasets"][name] = df
    # also chunk a text summary of the dataset so it's retrievable in chat
    summary_lines = [f"Dataset: {name}", f"Columns: {', '.join(df.columns.astype(str))}", f"Rows: {len(df)}"]
    for col in df.columns:
        try:
            if df[col].dtype.kind in "if":
                summary_lines.append(f"{col}: mean={df[col].mean():.2f}, min={df[col].min():.2f}, max={df[col].max():.2f}")
        except Exception:
            pass
    text = "\n".join(summary_lines)
    doc_id = str(uuid.uuid4())[:8]
    STATE["docs"][doc_id] = {"name": name, "kind": "data", "text": text}
    chunks = rag.chunk_text(text, doc_id, name, "data")
    STATE["retriever"].add_chunks(chunks)
    log("Dataset ingested", f"{name}, {len(df)} rows x {len(df.columns)} cols")
    return doc_id


# ---------------------------------------------------------------------------
# Routes — static frontend
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:path>")
def static_files(path):
    full = os.path.join(FRONTEND_DIR, path)
    if os.path.exists(full):
        return send_from_directory(FRONTEND_DIR, path)
    return send_from_directory(FRONTEND_DIR, "index.html")


# ---------------------------------------------------------------------------
# Routes — API
# ---------------------------------------------------------------------------

@app.route("/api/status")
def status():
    return jsonify({
        "llm_enabled": rag.llm_available(),
        "docs": [{"id": k, **v, "text": None} for k, v in STATE["docs"].items()],
        "n_datasets": len(STATE["datasets"]),
        "n_requirements": len(STATE["requirements"]),
        "has_analysis": STATE["analysis"] is not None,
    })


@app.route("/api/reset", methods=["POST"])
def api_reset():
    reset_state()
    return jsonify({"ok": True})


@app.route("/api/load-demo", methods=["POST"])
def load_demo():
    reset_state()
    d = os.path.join(BASE_DIR, "demo_data")
    ingest_text_doc("vendor_policy.txt", open(os.path.join(d, "vendor_policy.txt")).read(), "policy")
    ingest_text_doc("master_services_agreement.txt", open(os.path.join(d, "master_services_agreement.txt")).read(), "policy")
    import pandas as pd
    ingest_dataset("vendor_compliance_q3.csv", pd.read_csv(os.path.join(d, "vendor_compliance_q3.csv")))
    ingest_dataset("incident_log_q3.csv", pd.read_csv(os.path.join(d, "incident_log_q3.csv")))
    STATE["history_scores"] = [4.1, 5.0, 5.6, 6.4]  # engineered upward trend for the predictive demo
    return jsonify({"ok": True, "status": status().json})


@app.route("/api/upload", methods=["POST"])
def upload():
    if "file" not in request.files:
        return jsonify({"error": "no file"}), 400
    f = request.files["file"]
    kind = request.form.get("kind", "policy")  # policy | data
    filename = f.filename
    data = f.read()
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    try:
        if ext == "pdf":
            text = rag.parse_pdf(data)
            ingest_text_doc(filename, text, kind)
        elif ext == "docx":
            text = rag.parse_docx(data)
            ingest_text_doc(filename, text, kind)
        elif ext == "txt":
            text = rag.parse_txt(data)
            ingest_text_doc(filename, text, kind)
        elif ext in ("csv", "xlsx", "xls"):
            df = rag.parse_tabular(data, filename)
            ingest_dataset(filename, df)
        else:
            return jsonify({"error": f"unsupported file type: .{ext}"}), 400
    except Exception as e:
        return jsonify({"error": f"failed to parse file: {e}"}), 500
    return jsonify({"ok": True, "status": status().json})


@app.route("/api/analyze", methods=["POST"])
def analyze():
    if not STATE["requirements"] and not STATE["datasets"]:
        return jsonify({"error": "Upload or load demo documents/data first."}), 400
    result = engine.run_gap_and_risk_analysis(STATE["requirements"], STATE["datasets"], STATE["retriever"])
    overall = engine.overall_risk_score(result["risks"])
    prediction = engine.predict_future_risk(STATE["history_scores"] + [overall["score"]])
    quick = {
        "total_problems": len(result["risks"]),
        "critical": overall["counts"]["CRITICAL"] if "counts" in overall else 0,
        "high": overall["counts"]["HIGH"] if "counts" in overall else 0,
        "medium": overall["counts"]["MEDIUM"] if "counts" in overall else 0,
        "low": overall["counts"]["LOW"] if "counts" in overall else 0,
        "biggest_problem": result["risks"][0]["title"] if result["risks"] else "No major issues detected",
        "affected": result["risks"][0]["affected"] if result["risks"] else "-",
        "impact": result["risks"][0]["impact"] if result["risks"] else "-",
        "action": result["risks"][0]["priority"] if result["risks"] else "Monitor",
    }
    heatmap = {}
    for r in result["risks"]:
        cat = r["category"]
        cur = heatmap.get(cat)
        if not cur or engine.SEVERITY_ORDER.index(r["severity"]) > engine.SEVERITY_ORDER.index(cur):
            heatmap[cat] = r["severity"]

    dept_scores = {}
    if "vendor_compliance_q3.csv" in STATE["datasets"]:
        df = STATE["datasets"]["vendor_compliance_q3.csv"]
        if "department" in df.columns and "compliance_pct" in df.columns:
            grp = df.groupby("department")["compliance_pct"].mean().round(1).to_dict()
            dept_scores = grp

    analysis = {
        "overall": overall,
        "quick_view": quick,
        "gaps": result["gaps"],
        "risks": result["risks"],
        "contradictions": result["contradictions"],
        "prediction": prediction,
        "heatmap": heatmap,
        "department_comparison": dept_scores,
        "generated_at": datetime.utcnow().isoformat() + "Z",
    }
    STATE["analysis"] = analysis
    STATE["history_scores"].append(overall["score"])
    log("Analysis run", f"{len(result['risks'])} risks, overall {overall['score']}")
    return jsonify(analysis)


@app.route("/api/simulate", methods=["POST"])
def simulate():
    body = request.get_json(force=True) or {}
    action = body.get("action", "")
    if not STATE["analysis"]:
        return jsonify({"error": "Run analysis first."}), 400
    result = engine.simulate_what_if(STATE["analysis"]["risks"], action)
    return jsonify(result)


@app.route("/api/chat", methods=["POST"])
def chat():
    body = request.get_json(force=True) or {}
    question = body.get("message", "").strip()
    if not question:
        return jsonify({"error": "empty message"}), 400

    retrieved = STATE["retriever"].search(question, k=5)

    answer_text = None
    if rag.llm_available():
        context = "\n\n".join(
            f"[Source {i+1}: {c['doc_name']} — {c['section']}]\n{c['text']}" for i, c in enumerate(retrieved)
        )
        risk_context = ""
        if STATE["analysis"]:
            top = STATE["analysis"]["risks"][:5]
            risk_context = "\n".join(f"- {r['title']} ({r['severity']}, score {r['score']}/10)" for r in top)
        system = (
            "You are PolicyInsight AI, an evidence-first compliance and risk assistant. "
            "Answer ONLY using the provided source excerpts and risk summary. "
            "Structure your answer as: Direct Answer, then Why, then Evidence (cite source names/sections), "
            "then Impact, then Recommended Action. Use simple, plain language. "
            "If the sources don't contain the answer, say: 'Not enough evidence to determine this accurately.' "
            "Never invent clauses, numbers, or sources."
        )
        user = f"Question: {question}\n\nRetrieved source excerpts:\n{context}\n\nCurrent top risks:\n{risk_context}"
        answer_text = rag.call_claude(system, user)

    if not answer_text:
        # offline extractive fallback
        if not retrieved:
            if STATE["analysis"] and STATE["analysis"]["risks"]:
                top = STATE["analysis"]["risks"][0]
                lines = [
                    f"**Direct Answer:** The highest-priority item on file is: *{top['title']}* "
                    f"({top['severity']}, {top['score']}/10).",
                    "",
                    f"**Why:** {top['what_is_wrong']}",
                    "",
                    "**Evidence:**",
                ]
                for e in top["evidence"]:
                    lines.append(f"- {e['source']} → {e['location']}: {e['detail']}")
                lines += ["", f"**Impact:** {top['impact']}", "", f"**Recommended Action:** {top['recommended_action'][0]}"]
                answer_text = "\n".join(lines)
            else:
                answer_text = ("**Direct Answer:** Not enough evidence to determine this accurately.\n\n"
                                "**Why:** No uploaded document or dataset matched this question, and no analysis has been run yet.\n\n"
                                "**Recommended Action:** Load the demo or upload sources, then run analysis.")
        else:
            top = retrieved[0]
            lines = [f"**Direct Answer:** Based on the closest matching source, here is the relevant passage from "
                     f"*{top['doc_name']}* ({top['section']}):",
                     f"> {top['text'][:400]}",
                     "",
                     "**Why:** This passage had the strongest keyword/semantic overlap with your question "
                     f"(similarity {top['score']}).",
                     "",
                     "**Evidence:**"]
            for c in retrieved[:3]:
                lines.append(f"- {c['doc_name']} — {c['section']} (score {c['score']})")
            if STATE["analysis"] and STATE["analysis"]["risks"]:
                lines.append("")
                lines.append(f"**Related risk on file:** {STATE['analysis']['risks'][0]['title']} "
                              f"({STATE['analysis']['risks'][0]['severity']})")
            lines.append("")
            lines.append("**Recommended Action:** Open 'Evidence' below to inspect the exact source, or refine your question.")
            answer_text = "\n".join(lines)

    log("Chat question", question)
    return jsonify({
        "answer": answer_text,
        "sources": retrieved,
        "llm_used": rag.llm_available(),
    })


@app.route("/api/export/report", methods=["GET"])
def export_report():
    if not STATE["analysis"]:
        return jsonify({"error": "Run analysis first."}), 400
    from report_export import build_docx_report
    path = build_docx_report(STATE["analysis"], STATE["docs"])
    return send_file(path, as_attachment=True, download_name="PolicyInsight_Living_Report.docx")


@app.route("/api/export/pptx", methods=["GET"])
def export_pptx():
    if not STATE["analysis"]:
        return jsonify({"error": "Run analysis first."}), 400
    from report_export import build_pptx_report
    path = build_pptx_report(STATE["analysis"], STATE["docs"])
    return send_file(path, as_attachment=True, download_name="PolicyInsight_Executive_Deck.pptx")


@app.route("/api/audit-log")
def audit_log():
    return jsonify(STATE["audit_log"][-200:])


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("DEBUG", "0") == "1"
    app.run(host="0.0.0.0", port=port, debug=debug)
