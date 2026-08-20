"""
PolicyInsight AI — Risk Understanding & Action Engine.

Implements the Policy -> Data -> Gap -> Risk -> Evidence -> Cause -> Prediction
-> Simulation -> Recommendation cycle as explicit, explainable, rule-based
logic (a real, auditable engine — not a black-box score). Every risk carries
its contributing factors so the score is always explainable, per the
evidence-first design principle of this product.
"""
import re
import uuid
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Any

SEVERITY_ORDER = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
SEVERITY_EMOJI = {"LOW": "🟢", "MEDIUM": "🟡", "HIGH": "🟠", "CRITICAL": "🔴"}
PRIORITY_BY_SEVERITY = {
    "LOW": "Monitor",
    "MEDIUM": "Review when possible",
    "HIGH": "Review soon",
    "CRITICAL": "Immediate action required",
}


def severity_from_score(score: float) -> str:
    if score >= 8.5:
        return "CRITICAL"
    if score >= 6.5:
        return "HIGH"
    if score >= 4.0:
        return "MEDIUM"
    return "LOW"


@dataclass
class Requirement:
    id: str
    source_doc: str
    section: str
    text: str
    metric: Optional[str] = None          # e.g. "compliance_pct"
    operator: Optional[str] = None        # ">=", "<=", "=="
    threshold: Optional[float] = None
    deadline: Optional[str] = None
    penalty: Optional[str] = None
    mandatory: bool = True
    exception_text: Optional[str] = None


@dataclass
class Risk:
    id: str
    title: str
    category: str
    severity: str
    score: float                 # 0-10, explainable
    factors: Dict[str, Any]      # the components that produced the score
    what_is_wrong: str
    affected: str
    affected_count: int
    evidence: List[Dict]         # list of {source, location, detail}
    impact: str
    priority: str
    recommended_action: List[str]
    why_serious: str
    status: str = "Detected"


def _mk_score(rule_importance: int, affected_count: int, deadline_urgency: int,
              evidence_strength: int, potential_impact: int, repetition: int = 1) -> Dict[str, Any]:
    """
    Explainable weighted risk score, 0-10.
    All factors are 0-3 scale except affected_count/repetition which are raw counts
    normalized internally. This mirrors TASK 8 / TASK 9 of the spec: every score
    must be decomposable into the factors that produced it.
    """
    affected_factor = min(3, 1 + (affected_count // 10))  # more affected -> higher, capped
    repetition_factor = min(3, repetition)
    raw = (
        rule_importance * 2.2 +
        affected_factor * 1.6 +
        deadline_urgency * 1.4 +
        evidence_strength * 1.6 +
        potential_impact * 2.0 +
        repetition_factor * 1.2
    )
    max_raw = 3 * 2.2 + 3 * 1.6 + 3 * 1.4 + 3 * 1.6 + 3 * 2.0 + 3 * 1.2
    score = round((raw / max_raw) * 10, 1)
    return {
        "score": score,
        "rule_importance": rule_importance,
        "affected_factor": affected_factor,
        "deadline_urgency": deadline_urgency,
        "evidence_strength": evidence_strength,
        "potential_impact": potential_impact,
        "repetition_factor": repetition_factor,
    }


def _bar(pct: float) -> str:
    filled = round(pct / 10)
    return "█" * filled + "░" * (10 - filled)


def factor_label(v: int) -> str:
    return ["🟢 Low", "🟡 Moderate", "🟠 Significant", "🔴 Very High"][max(0, min(3, v))]


def build_why_serious(f: Dict[str, Any], affected_count: int) -> str:
    lines = [
        f"| Factor | Finding |",
        f"|---|---|",
        f"| Rule importance | {factor_label(f['rule_importance'])} |",
        f"| Affected records/people | 🔴 {affected_count} |" if affected_count >= 15 else f"| Affected records/people | 🟠 {affected_count} |",
        f"| Deadline proximity | {factor_label(f['deadline_urgency'])} |",
        f"| Evidence strength | {factor_label(f['evidence_strength'])} |",
        f"| Potential impact | {factor_label(f['potential_impact'])} |",
        f"| Repetition/frequency | {factor_label(f['repetition_factor'])} |",
    ]
    plain = (f"This is rated {severity_from_score(f['score'])} because the underlying rule is "
             f"{'very important' if f['rule_importance'] >= 2 else 'moderately important'}, "
             f"{affected_count} records/people are affected, evidence is "
             f"{'strong' if f['evidence_strength'] >= 2 else 'moderate'}, and the potential impact is "
             f"{'high' if f['potential_impact'] >= 2 else 'moderate'}.")
    return "\n".join(lines) + "\n\n" + plain


# ---------------------------------------------------------------------------
# Requirement extraction (rule-based, LLM-enhanced when key present)
# ---------------------------------------------------------------------------

THRESH_RE = re.compile(
    r"(?P<label>[A-Za-z][A-Za-z \-/]{2,40}?)\s*(?:must|shall|should)?\s*"
    r"(?P<op>be at least|be no more than|must not exceed|at least|no more than|exceed|not exceed|>=|<=|=)\s*"
    r"(?P<val>\d{1,3}(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
DEADLINE_RE = re.compile(
    r"within\s+(?P<n>\d+)\s+(?P<unit>day|days|hour|hours|business day|business days)", re.IGNORECASE
)
EXCEPTION_RE = re.compile(r"(except|unless|exception|does not apply if|not required when)", re.IGNORECASE)
PENALTY_RE = re.compile(r"(penalt(y|ies)|fine|termination|suspen(sion|d)|liquidated damages)", re.IGNORECASE)


CANONICAL_METRICS = {
    "compliance": ["compliance"],
    "on-time delivery": ["on-time delivery", "on time delivery", "delivery"],
    "approval rate": ["approval"],
    "safety score": ["safety"],
    "response time": ["response time", "response"],
    "data accuracy": ["accuracy"],
    "uptime": ["uptime", "availability"],
}


def canonicalize_metric(raw_label: str) -> str:
    """Map a free-text extracted label (e.g. 'intain a data handling compliance
    rate of') to a stable canonical metric name so the same underlying rule
    is recognized across differently-worded documents."""
    low = raw_label.lower()
    for canon, hints in CANONICAL_METRICS.items():
        if any(h in low for h in hints):
            return canon
    return re.sub(r"^[a-z]*\b(?:tain|ntain)\b", "", low).strip() or low


def extract_requirements(chunks) -> List[Requirement]:
    reqs = []
    for c in chunks:
        if c.doc_type != "policy":
            continue
        for m in THRESH_RE.finditer(c.text):
            op_raw = m.group("op").lower()
            op = ">=" if "at least" in op_raw or ">=" in op_raw else "<="
            val = float(m.group("val"))
            has_exception = bool(EXCEPTION_RE.search(c.text))
            has_penalty = bool(PENALTY_RE.search(c.text))
            reqs.append(Requirement(
                id=str(uuid.uuid4())[:8],
                source_doc=c.doc_name,
                section=c.section,
                text=c.text[:400],
                metric=canonicalize_metric(m.group("label")),
                operator=op,
                threshold=val,
                mandatory=True,
                exception_text=(c.text if has_exception else None),
                penalty=("Penalty/consequence clause present" if has_penalty else None),
            ))
        dm = DEADLINE_RE.search(c.text)
        if dm and not THRESH_RE.search(c.text):
            reqs.append(Requirement(
                id=str(uuid.uuid4())[:8],
                source_doc=c.doc_name,
                section=c.section,
                text=c.text[:400],
                deadline=f"{dm.group('n')} {dm.group('unit')}",
                mandatory=True,
                exception_text=(c.text if EXCEPTION_RE.search(c.text) else None),
                penalty=("Penalty/consequence clause present" if PENALTY_RE.search(c.text) else None),
            ))
    return reqs


NUMERIC_COLUMN_HINTS = {
    "compliance": ["compliance", "compliant"],
    "on-time delivery": ["on_time", "ontime", "on-time", "delivery"],
    "response time": ["response_time", "response"],
    "approval rate": ["approval"],
    "safety score": ["safety"],
    "data accuracy": ["accuracy"],
    "uptime": ["uptime", "availability"],
    "attendance": ["attendance"],
}


def find_matching_column(df, metric_label: str) -> Optional[str]:
    metric_label = metric_label.lower()
    cols = {c.lower(): c for c in df.columns}
    # direct token overlap
    tokens = set(re.findall(r"[a-z]+", metric_label))
    best, best_overlap = None, 0
    for lc, orig in cols.items():
        col_tokens = set(re.findall(r"[a-z]+", lc))
        overlap = len(tokens & col_tokens)
        if overlap > best_overlap:
            best, best_overlap = orig, overlap
    if best_overlap > 0:
        return best
    for key, hints in NUMERIC_COLUMN_HINTS.items():
        if key in metric_label:
            for lc, orig in cols.items():
                if any(h in lc for h in hints):
                    return orig
    return None


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------

def run_gap_and_risk_analysis(requirements: List[Requirement], datasets: Dict[str, "pd.DataFrame"],
                               retriever) -> Dict[str, Any]:
    import pandas as pd
    gaps = []
    risks = []

    for req in requirements:
        if not req.metric or req.threshold is None:
            continue
        matched_df_name, col = None, None
        for name, df in datasets.items():
            c = find_matching_column(df, req.metric)
            if c is not None:
                matched_df_name, col = name, c
                break
        if not col:
            continue
        df = datasets[matched_df_name]
        series = pd.to_numeric(df[col], errors="coerce").dropna()
        if series.empty:
            continue
        actual = float(series.mean())
        # normalize to percentage-like scale if values look like fractions
        if actual <= 1.0 and req.threshold > 1.0:
            actual *= 100
        expected = req.threshold
        gap_val = round(expected - actual, 1) if req.operator == ">=" else round(actual - expected, 1)
        violated = gap_val > 0.05

        # affected records = rows below/above threshold
        if req.operator == ">=":
            bad_mask = series < (expected / 100 if expected <= 1 or series.max() <= 1 else expected)
        else:
            bad_mask = series > (expected / 100 if expected <= 1 or series.max() <= 1 else expected)
        affected_count = int(bad_mask.sum())

        status = "🔴 Gap" if violated else "🟢 Met"
        gaps.append({
            "requirement": req.metric.title(),
            "expected": f"{expected:g}%",
            "actual": f"{actual:.1f}%",
            "gap": f"{abs(gap_val):.1f}%",
            "status": status,
            "source_doc": req.source_doc,
            "section": req.section,
            "dataset": matched_df_name,
            "column": col,
        })

        if violated:
            # exception check
            exception_applies = False
            exception_note = None
            if req.exception_text:
                exception_note = req.exception_text[:300]
                exception_applies = "not enough evidence" not in exception_note.lower()

            rule_importance = 3 if req.penalty else 2
            deadline_urgency = 2 if req.deadline else 1
            evidence_strength = 3 if affected_count >= 10 else 2
            potential_impact = 3 if gap_val >= 10 else (2 if gap_val >= 5 else 1)
            factors = _mk_score(rule_importance, affected_count, deadline_urgency, evidence_strength, potential_impact)
            severity = severity_from_score(factors["score"])

            evidence = [
                {"source": req.source_doc, "location": req.section, "detail": f"Requirement: {req.metric} {req.operator} {expected:g}%"},
                {"source": matched_df_name, "location": f"column '{col}'", "detail": f"Observed average: {actual:.1f}% across {len(series)} records; {affected_count} below threshold"},
            ]
            risks.append(asdict(Risk(
                id=str(uuid.uuid4())[:8],
                title=f"{req.metric.title()} below required threshold" if req.operator == ">=" else f"{req.metric.title()} exceeds allowed threshold",
                category="Compliance Gap",
                severity=severity,
                score=factors["score"],
                factors=factors,
                what_is_wrong=f"Required {req.metric} is {expected:g}%, but actual measured value is {actual:.1f}% "
                               f"({'below' if req.operator=='>=' else 'above'} requirement by {abs(gap_val):.1f} points).",
                affected=f"{affected_count} record(s) in {matched_df_name}",
                affected_count=affected_count,
                evidence=evidence,
                impact="Continued non-compliance may trigger contractual penalties, audit findings, or regulatory exposure." if req.penalty else
                       "Continued gap increases audit and operational risk if unaddressed.",
                priority=PRIORITY_BY_SEVERITY[severity],
                recommended_action=[
                    f"Pull the {affected_count} affected record(s) in {matched_df_name} for review.",
                    f"Verify whether the exception clause in {req.section} applies to each case." if exception_note else f"Confirm root cause with the process owner for {req.metric}.",
                    "Remediate non-compliant records and re-measure.",
                    "Mark resolved once actual value meets or exceeds the requirement.",
                ],
                why_serious=build_why_serious(factors, affected_count),
            )))
            if exception_note:
                risks[-1]["exception_check"] = {
                    "potential_violation": risks[-1]["title"],
                    "applicable_exception_text": exception_note,
                    "evidence_satisfies_condition": "Not enough evidence to determine this accurately.",
                    "final_assessment": "Flagged as a violation pending exception review — do not treat as confirmed non-compliance until the exception condition is checked against case-level evidence.",
                }

    # -------------------- deadline / missing-doc style risks from requirements without matched data --------------------
    for req in requirements:
        if req.deadline and not req.metric:
            evidence = [{"source": req.source_doc, "location": req.section, "detail": f"Deadline requirement: {req.deadline}"}]
            factors = _mk_score(rule_importance=2 if req.penalty else 1, affected_count=1, deadline_urgency=3,
                                 evidence_strength=1, potential_impact=2)
            severity = severity_from_score(factors["score"])
            risks.append(asdict(Risk(
                id=str(uuid.uuid4())[:8],
                title=f"Deadline requirement ({req.deadline}) needs verification against operational data",
                category="Deadline / Process",
                severity=severity,
                score=factors["score"],
                factors=factors,
                what_is_wrong=f"Policy requires action within {req.deadline}, but no matching timestamped dataset was found to verify compliance.",
                affected="Unverified — no matching dataset column",
                affected_count=0,
                evidence=evidence,
                impact="Not enough evidence to determine this accurately.",
                priority=PRIORITY_BY_SEVERITY[severity],
                recommended_action=[
                    "Upload the operational dataset that timestamps this process (e.g. ticket open/close times).",
                    "Re-run analysis once the dataset is available.",
                ],
                why_serious=build_why_serious(factors, 1),
            )))

    # -------------------- contradiction detection between policy docs --------------------
    contradictions = detect_contradictions(requirements)

    # sort risks by score desc
    risks.sort(key=lambda r: -r["score"])
    return {"gaps": gaps, "risks": risks, "contradictions": contradictions}


def detect_contradictions(requirements: List[Requirement]) -> List[Dict]:
    out = []
    by_metric: Dict[str, List[Requirement]] = {}
    for r in requirements:
        if r.metric:
            by_metric.setdefault(r.metric, []).append(r)
    for metric, reqs in by_metric.items():
        docs = {r.source_doc for r in reqs}
        thresholds = {r.threshold for r in reqs}
        if len(docs) > 1 and len(thresholds) > 1:
            a, b = reqs[0], reqs[1]
            out.append({
                "id": str(uuid.uuid4())[:8],
                "topic": metric.title(),
                "doc_a": {"source": a.source_doc, "section": a.section, "requirement": f"{a.operator} {a.threshold:g}%"},
                "doc_b": {"source": b.source_doc, "section": b.section, "requirement": f"{b.operator} {b.threshold:g}%"},
                "conflict": f"'{a.source_doc}' requires {metric} {a.operator} {a.threshold:g}%, while '{b.source_doc}' requires {metric} {b.operator} {b.threshold:g}%. These thresholds conflict.",
                "potential_resolution": "Not a legal determination — typically the more recent or more specific document governs, but confirm with policy owner/legal counsel.",
            })
    return out


def predict_future_risk(history_scores: List[float]) -> Dict:
    """Simple, transparent linear-trend estimate — explicitly labeled as an estimate,
    never presented as certainty (per TASK 22 / constraint 6)."""
    if len(history_scores) < 2:
        return {"available": False, "note": "Not enough evidence to determine this accurately."}
    diffs = [history_scores[i + 1] - history_scores[i] for i in range(len(history_scores) - 1)]
    avg_delta = sum(diffs) / len(diffs)
    next_est = round(max(0, min(10, history_scores[-1] + avg_delta)), 1)
    trend = "Increasing" if avg_delta > 0.2 else ("Decreasing" if avg_delta < -0.2 else "Stable")
    return {
        "available": True,
        "current": history_scores[-1],
        "trend": trend,
        "next_period_estimate": next_est,
        "supporting_evidence": f"Average change of {avg_delta:+.2f}/period across {len(diffs)} observed period(s).",
        "assumptions": "Assumes the recent trend continues unchanged; does not account for planned interventions.",
        "label": "PREDICTION / ESTIMATE",
    }


def simulate_what_if(current_risks: List[Dict], action: str) -> Dict:
    """Rule-based scenario simulation: recomputes an aggregate score if a
    percentage of currently-flagged risks were resolved or a compliance
    delta were applied. Transparent, not ML — clearly labeled as an estimate."""
    if not current_risks:
        return {"label": "SCENARIO ESTIMATE", "note": "No active risks to simulate against."}
    current_total = sum(r["score"] for r in current_risks)
    current_avg = round(current_total / len(current_risks), 1)

    action_l = action.lower()
    reduction_pct = 0.0
    m = re.search(r"(\d+)\s*%", action_l)
    delta = int(m.group(1)) if m else 10
    if "increase" in action_l or "improve" in action_l or "fix" in action_l or "resolve" in action_l:
        reduction_pct = min(0.9, delta / 100 * 1.4)
    elif "delay" in action_l or "decrease" in action_l or "ignore" in action_l:
        reduction_pct = -min(0.9, delta / 100 * 1.4)
    else:
        reduction_pct = 0.15

    scenario_avg = round(max(0, min(10, current_avg * (1 - reduction_pct))), 1)
    return {
        "label": "SCENARIO ESTIMATE",
        "current_state": current_avg,
        "scenario": action,
        "estimated_state": scenario_avg,
        "why": f"Applying '{action}' is estimated to change {'down' if reduction_pct>0 else 'up'} the average risk score by "
               f"{abs(round(current_avg-scenario_avg,1))} points, based on a transparent heuristic (not a trained ML model) "
               f"that scales severity by the stated percentage/action type.",
    }


def overall_risk_score(risks: List[Dict]) -> Dict:
    if not risks:
        return {"score": 0.0, "severity": "LOW", "bar": _bar(0), "why": ["No risks detected."]}
    counts = {s: 0 for s in SEVERITY_ORDER}
    for r in risks:
        counts[r["severity"]] += 1
    weight = {"LOW": 1, "MEDIUM": 2.2, "HIGH": 3.6, "CRITICAL": 5.2}
    raw = sum(weight[r["severity"]] for r in risks)
    max_possible = weight["CRITICAL"] * max(len(risks), 1)
    score = round(min(10, (raw / max_possible) * 10 * (1 + 0.05 * min(len(risks), 10))), 1)
    score = min(score, 10.0)
    severity = severity_from_score(score)
    why = [f"{counts['CRITICAL']} Critical risk(s)", f"{counts['HIGH']} High risk(s)",
           f"{counts['MEDIUM']} Medium risk(s)", f"{counts['LOW']} Low risk(s)"]
    return {
        "score": score,
        "severity": severity,
        "bar": _bar(score * 10),
        "counts": counts,
        "why": why,
    }
