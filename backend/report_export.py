import os
import tempfile
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

INK = RGBColor(0x1B, 0x22, 0x30)
BRASS = RGBColor(0xA9, 0x7B, 0x3A)


def build_docx_report(analysis, docs):
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    title = doc.add_heading("PolicyInsight AI — Living Intelligence Report", level=0)
    doc.add_paragraph(f"Generated: {analysis['generated_at']}").italic = True

    doc.add_heading("Executive Summary", level=1)
    o = analysis["overall"]
    p = doc.add_paragraph()
    p.add_run(f"Overall Risk: {o['severity']} — {o['score']}/10").bold = True
    doc.add_paragraph(", ".join(o["why"]))
    q = analysis["quick_view"]
    doc.add_paragraph(f"Total Problems: {q['total_problems']}  |  Critical: {q['critical']}  |  High: {q['high']}  |  "
                       f"Medium: {q['medium']}  |  Low: {q['low']}")
    doc.add_paragraph(f"Biggest Problem: {q['biggest_problem']}")

    doc.add_heading("Key Findings & Gap Analysis", level=1)
    tbl = doc.add_table(rows=1, cols=5)
    tbl.style = "Light Grid Accent 1"
    hdr = tbl.rows[0].cells
    for i, h in enumerate(["Requirement", "Expected", "Actual", "Gap", "Status"]):
        hdr[i].text = h
    for g in analysis["gaps"]:
        row = tbl.add_row().cells
        row[0].text = g["requirement"]
        row[1].text = g["expected"]
        row[2].text = g["actual"]
        row[3].text = g["gap"]
        row[4].text = g["status"]

    doc.add_heading("Risk Assessment (Evidence-Backed)", level=1)
    for r in analysis["risks"]:
        doc.add_heading(f"{r['severity']} — {r['title']} ({r['score']}/10)", level=2)
        doc.add_paragraph(f"What is wrong: {r['what_is_wrong']}")
        doc.add_paragraph(f"Affected: {r['affected']}")
        doc.add_paragraph(f"Impact: {r['impact']}")
        doc.add_paragraph(f"Priority: {r['priority']}")
        doc.add_paragraph("Evidence:")
        for e in r["evidence"]:
            doc.add_paragraph(f"  • {e['source']} → {e['location']}: {e['detail']}", style=None)
        doc.add_paragraph("Recommended Action:")
        for a in r["recommended_action"]:
            doc.add_paragraph(f"  ✓ {a}")
        if r.get("exception_check"):
            ec = r["exception_check"]
            doc.add_paragraph("Exception Check:").bold = True
            doc.add_paragraph(f"  Applicable exception text: {ec['applicable_exception_text']}")
            doc.add_paragraph(f"  Evidence satisfies condition? {ec['evidence_satisfies_condition']}")
            doc.add_paragraph(f"  Final assessment: {ec['final_assessment']}")

    if analysis["contradictions"]:
        doc.add_heading("Contradiction & Conflict Detection", level=1)
        for c in analysis["contradictions"]:
            doc.add_heading(c["topic"], level=2)
            doc.add_paragraph(f"{c['doc_a']['source']} ({c['doc_a']['section']}): {c['doc_a']['requirement']}")
            doc.add_paragraph(f"{c['doc_b']['source']} ({c['doc_b']['section']}): {c['doc_b']['requirement']}")
            doc.add_paragraph(f"Conflict: {c['conflict']}")
            doc.add_paragraph(f"Potential Resolution: {c['potential_resolution']}")

    doc.add_heading("Predictive Risk Analysis (Estimate)", level=1)
    pred = analysis["prediction"]
    if pred.get("available"):
        doc.add_paragraph(f"Trend: {pred['trend']}  |  Next-period estimate: {pred['next_period_estimate']}/10")
        doc.add_paragraph(f"Supporting evidence: {pred['supporting_evidence']}")
        doc.add_paragraph(f"Assumptions: {pred['assumptions']}")
        doc.add_paragraph("Label: PREDICTION / ESTIMATE — not a guarantee.").italic = True
    else:
        doc.add_paragraph(pred.get("note", "Not enough evidence to determine this accurately."))

    if analysis.get("department_comparison"):
        doc.add_heading("Department Comparison", level=1)
        for dept, val in analysis["department_comparison"].items():
            doc.add_paragraph(f"{dept}: {val}% average compliance")

    doc.add_heading("Sources", level=1)
    for d in docs.values():
        doc.add_paragraph(f"• {d['name']} ({d['kind']})")

    out = os.path.join(tempfile.gettempdir(), "PolicyInsight_Living_Report.docx")
    doc.save(out)
    return out


def build_pptx_report(analysis, docs):
    from pptx import Presentation
    from pptx.util import Inches as PIn, Pt as PPt
    from pptx.dml.color import RGBColor as PRGB
    from pptx.enum.text import PP_ALIGN

    prs = Presentation()
    prs.slide_width = PIn(13.333)
    prs.slide_height = PIn(7.5)
    blank = prs.slide_layouts[6]

    INK_HEX = PRGB(0x1B, 0x22, 0x30)
    PAPER_HEX = PRGB(0xF4, 0xF1, 0xEA)
    BRASS_HEX = PRGB(0xA9, 0x7B, 0x3A)

    def add_bg(slide, color):
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = color

    def add_title(slide, text, color=INK_HEX, size=36, top=0.5):
        box = slide.shapes.add_textbox(PIn(0.6), PIn(top), PIn(12), PIn(1.2))
        tf = box.text_frame
        tf.text = text
        r = tf.paragraphs[0].runs[0]
        r.font.size = PPt(size)
        r.font.bold = True
        r.font.color.rgb = color
        return box

    # Slide 1 — Title
    s = prs.slides.add_slide(blank)
    add_bg(s, INK_HEX)
    add_title(s, "PolicyInsight AI", color=PRGB(0xFF, 0xFF, 0xFF), size=48, top=2.6)
    sub = s.shapes.add_textbox(PIn(0.6), PIn(3.6), PIn(12), PIn(1))
    sub.text_frame.text = "Executive Risk & Compliance Overview — Evidence-Backed Intelligence"
    sub.text_frame.paragraphs[0].runs[0].font.size = PPt(20)
    sub.text_frame.paragraphs[0].runs[0].font.color.rgb = BRASS_HEX

    # Slide 2 — Overall risk
    s = prs.slides.add_slide(blank)
    add_bg(s, PAPER_HEX)
    add_title(s, "Overall Risk")
    o = analysis["overall"]
    box = s.shapes.add_textbox(PIn(0.6), PIn(1.8), PIn(6), PIn(2))
    box.text_frame.text = f"{o['severity']} — {o['score']} / 10"
    box.text_frame.paragraphs[0].runs[0].font.size = PPt(40)
    box.text_frame.paragraphs[0].runs[0].font.bold = True
    box.text_frame.paragraphs[0].runs[0].font.color.rgb = BRASS_HEX
    q = analysis["quick_view"]
    stats = s.shapes.add_textbox(PIn(0.6), PIn(3.4), PIn(11), PIn(2))
    tf = stats.text_frame
    tf.text = f"Total Problems: {q['total_problems']}"
    for line in [f"Critical: {q['critical']}   High: {q['high']}   Medium: {q['medium']}   Low: {q['low']}",
                 f"Biggest Problem: {q['biggest_problem']}"]:
        p = tf.add_paragraph()
        p.text = line
        p.runs[0].font.size = PPt(18)
    tf.paragraphs[0].runs[0].font.size = PPt(22)
    tf.paragraphs[0].runs[0].font.bold = True

    # Slide 3 — Gap analysis table
    s = prs.slides.add_slide(blank)
    add_bg(s, PAPER_HEX)
    add_title(s, "Gap Analysis")
    gaps = analysis["gaps"][:6] or [{"requirement": "—", "expected": "—", "actual": "—", "gap": "—", "status": "No gaps"}]
    rows, cols = len(gaps) + 1, 5
    table_shape = s.shapes.add_table(rows, cols, PIn(0.6), PIn(1.7), PIn(12.1), PIn(0.5 * rows))
    table = table_shape.table
    for i, h in enumerate(["Requirement", "Expected", "Actual", "Gap", "Status"]):
        table.cell(0, i).text = h
    for r_i, g in enumerate(gaps, start=1):
        table.cell(r_i, 0).text = str(g["requirement"])
        table.cell(r_i, 1).text = str(g["expected"])
        table.cell(r_i, 2).text = str(g["actual"])
        table.cell(r_i, 3).text = str(g["gap"])
        table.cell(r_i, 4).text = str(g["status"])

    # Slide 4 — Top risks
    s = prs.slides.add_slide(blank)
    add_bg(s, PAPER_HEX)
    add_title(s, "Top Risks")
    top_risks = analysis["risks"][:4]
    y = 1.7
    for r in top_risks:
        box = s.shapes.add_textbox(PIn(0.6), PIn(y), PIn(12), PIn(1.1))
        tf = box.text_frame
        tf.text = f"{r['severity']} — {r['title']} ({r['score']}/10)"
        tf.paragraphs[0].runs[0].font.bold = True
        tf.paragraphs[0].runs[0].font.size = PPt(18)
        tf.paragraphs[0].runs[0].font.color.rgb = BRASS_HEX
        p2 = tf.add_paragraph()
        p2.text = r["impact"][:140]
        p2.runs[0].font.size = PPt(13)
        y += 1.35

    # Slide 5 — Recommendations / action plan
    s = prs.slides.add_slide(blank)
    add_bg(s, INK_HEX)
    add_title(s, "Recommended Action Plan", color=PRGB(0xFF, 0xFF, 0xFF))
    box = s.shapes.add_textbox(PIn(0.6), PIn(1.7), PIn(12), PIn(5))
    tf = box.text_frame
    if top_risks:
        actions = top_risks[0]["recommended_action"]
        tf.text = f"Priority 1: {top_risks[0]['title']}"
        tf.paragraphs[0].runs[0].font.size = PPt(22)
        tf.paragraphs[0].runs[0].font.bold = True
        tf.paragraphs[0].runs[0].font.color.rgb = BRASS_HEX
        for a in actions:
            p = tf.add_paragraph()
            p.text = f"• {a}"
            p.runs[0].font.size = PPt(16)
            p.runs[0].font.color.rgb = PRGB(0xFF, 0xFF, 0xFF)
    else:
        tf.text = "No major action items — continue monitoring."
        tf.paragraphs[0].runs[0].font.color.rgb = PRGB(0xFF, 0xFF, 0xFF)

    out = os.path.join(tempfile.gettempdir(), "PolicyInsight_Executive_Deck.pptx")
    prs.save(out)
    return out
