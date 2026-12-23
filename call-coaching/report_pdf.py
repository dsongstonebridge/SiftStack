"""Turn one graded call report (.md) into a readable PDF, CRM Dispo table included.

Usage: python report_pdf.py <report.md> <out.pdf> "<title>"
The PDF holds seller details: write it under output/ (gitignored), never in the repo.
"""
import json
import re
import sys
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

src, out, title = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(src, encoding="utf-8").read()
js = json.loads(re.search(r"```json\s*(\{.*?\})\s*```", text, re.S).group(1))
body = text.split("```json")[0]

ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=17, spaceAfter=4)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, spaceBefore=10, spaceAfter=4,
                    textColor=colors.HexColor("#1f3b57"))
P = ParagraphStyle("p", parent=ss["BodyText"], fontSize=9.5, leading=12.5)
SMALL = ParagraphStyle("s", parent=P, fontSize=8.3, leading=10.5)
NAVY = colors.HexColor("#1f3b57")


def para(t, st=P):
    return Paragraph(escape(t).replace("\n", "<br/>"), st)


def section(name, nxt):
    m = re.search(re.escape(name) + r".*?\n(.*?)(?=\n" + nxt + r"|\Z)", body, re.S)
    return m.group(1).strip() if m else ""


def table_rows(block):
    rows = []
    for ln in block.splitlines():
        if ln.startswith("|") and not re.match(r"^\|[-\s|]+\|$", ln):
            rows.append([c.strip() for c in ln.strip().strip("|").split("|")])
    return rows


story = [Paragraph(escape(title), H1)]
head = body.split("SCORES")[0].splitlines()[1:]
story.append(para("\n".join(h for h in head if h.strip()), SMALL))
story.append(Spacer(1, 8))

band_color = {"Elite": "#1b7f3b", "Strong": "#2e7d32", "Developing": "#b26a00",
              "Needs Work": "#c62828", "Retrain": "#8e0000"}.get(js["band"], "#333333")
story.append(Paragraph(
    f'<font size="22" color="{band_color}"><b>{js["total"]}</b></font>'
    f'<font size="13"> / 100   </font><font size="13" color="{band_color}"><b>{js["band"]}</b></font>'
    f'<font size="10">    Auto-fail check: {js["auto_fail"]}</font>', ParagraphStyle("big", parent=P, leading=28)))
story.append(Spacer(1, 8))

cats = table_rows(section("SCORES", "Grade band"))
t = Table(cats, colWidths=[3.6 * inch, 0.8 * inch, 1.0 * inch, 1.0 * inch])
t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                       ("FONTSIZE", (0, 0), (-1, -1), 9), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                       ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                       ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f2f5f8")])]))
story.append(t)
na = re.search(r"N/A criteria and weight redistribution: (.*)", body)
if na:
    story.append(Spacer(1, 4))
    story.append(para("N/A: " + na.group(1), SMALL))

crm = table_rows(section("CRM DISPO", "TOP 3 STRENGTHS"))
if crm:
    story.append(Paragraph("CRM Dispo (what the caller set in DataSift after the call)", H2))
    data = [[para(c, SMALL) for c in r] for r in crm]
    data[0] = [Paragraph(f'<font color="white"><b>{escape(c)}</b></font>', SMALL) for c in crm[0]]
    cst = [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
           ("VALIGN", (0, 0), (-1, -1), "TOP")]
    for i, r in enumerate(crm[1:], start=1):
        res = r[-1].lower()
        col = "#e3f2e5" if res.startswith(("right", "no big")) else "#f2f2f2" if res.startswith("n/a") else "#fde4e4"
        cst.append(("BACKGROUND", (2, i), (2, i), colors.HexColor(col)))
    t = Table(data, colWidths=[1.2 * inch, 4.0 * inch, 1.8 * inch])
    t.setStyle(TableStyle(cst))
    story.append(t)

story.append(Paragraph("Every criterion", H2))
crit = table_rows(section("CRITERION SCORES", "UMBC CAPTURED"))
data = [[para(c, SMALL) for c in r] for r in crit]
t = Table(data, colWidths=[1.75 * inch, 0.5 * inch, 4.75 * inch], repeatRows=1)
style = [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
         ("VALIGN", (0, 0), (-1, -1), "TOP")]
for i, r in enumerate(crit[1:], start=1):
    s = r[1]
    col = {"5": "#e3f2e5", "4": "#eef6e6", "3": "#fff6dd"}.get(s, "#fde4e4" if s in ("0", "1", "2") else "#f2f2f2")
    style.append(("BACKGROUND", (1, i), (1, i), colors.HexColor(col)))
t.setStyle(TableStyle(style))
data[0] = [Paragraph(f'<font color="white"><b>{escape(c)}</b></font>', SMALL) for c in crit[0]]
t = Table(data, colWidths=[1.75 * inch, 0.5 * inch, 4.75 * inch], repeatRows=1)
t.setStyle(TableStyle(style))
story.append(t)

for name, nxt in (("UMBC CAPTURED", "CRM DISPO" if crm else "TOP 3 STRENGTHS"), ("TOP 3 STRENGTHS", "TOP 3 IMPROVEMENT"),
                  ("TOP 3 IMPROVEMENT AREAS", "ONE DRILL"), ("ONE DRILL FOR THIS WEEK", r"\Z")):
    story.append(Paragraph(name.title().replace("Umbc", "UMBC"), H2))
    blk = re.search(re.escape(name) + r"[^\n]*?(?::)?(.*?)(?=\n" + nxt + r"|\Z)", body, re.S).group(1)
    if name == "UMBC CAPTURED":
        blk = blk.strip().replace("] [", "]\n[")
    blk = re.sub(r"^\s*\(.*?\)\s*", "", blk.strip())
    for item in re.split(r"\n(?=\d\. )", blk):
        story.append(para(item.replace("\n", " ") if name != "UMBC CAPTURED" else item))
        story.append(Spacer(1, 3))

story.append(Spacer(1, 6))
story.append(para("Recording: " + js["recording_url"], SMALL))
SimpleDocTemplate(out, pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                  topMargin=0.55 * inch, bottomMargin=0.55 * inch, title=title).build(story)
print("ok", out)
