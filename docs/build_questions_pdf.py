"""Builds the clarification questionnaire PDF for the SP Traveler Tracker rebuild."""
import sys
from datetime import date

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)
from reportlab.graphics import renderPDF
from svglib.svglib import svg2rlg

OUT = sys.argv[1]
LOGO = sys.argv[2]
BRAND = colors.HexColor("#0072B2")  # STERIS accent Blue
SOFT = colors.HexColor("#e6f0fa")
LINE = colors.HexColor("#d5dde8")
MUTED = colors.HexColor("#5d6877")
INK = colors.HexColor("#16202c")

# (section title, intro, [questions]) -- short, business-only list shared by the PDF and the Word version.
SECTIONS = [
 ("Who can see what",
  "Access for the people who will use the app.",
  [
   "Are these the right user types: Admin, Recruiter, Director, Viewer (read only) and Finance? Is anyone missing?",
   "Should a director see only their own placements, or everyone's?",
   "Who may see pay rates, bill rates, stipends and termination reasons?",
   "Who may approve or decline a contract renewal: directors only, or recruiters too?",
  ]),
 ("Technicians and placements",
  "The people we place and their assignments at hospitals.",
  [
   "A technician can work at only one hospital at a time. Are there any exceptions (for example, split weeks at two hospitals)?",
   "Which employment types do you use: Travel and Local only, or also Per diem, Contract-to-hire or Permanent?",
   "What is the usual contract length, and how long is a usual extension?",
   "What are your standard reasons for ending a placement early?",
  ]),
 ("Renewals",
  "Keeping good technicians on site.",
  [
   "Do these renewal steps match how the team works: Due, Asked the hospital, Hospital approved, Technician signed (or Hospital declined)?",
   "How early should a contract be flagged before it ends? We suggest: Critical within 21 days, Urgent within 40, Heads up within 50.",
   "Who at the hospital receives the renewal request, and should the director be copied?",
   "Should the technician be asked whether they want to extend? Before or after the hospital?",
  ]),
 ("Onboarding",
  "Clearing a new hire before their first day.",
  [
   "Please walk us through onboarding today, from accepted offer to the first day on site. Who does each step, and how long does it usually take?",
   "Besides background check, medical clearance and competency, what else must be done before day one (for example drug screen, orientation, badge)?",
   "Should reminders to new hires go out automatically while something is pending, or only when a recruiter sends them?",
  ]),
 ("Credentials and documents",
  "Certifications and the files that prove them.",
  [
   "What credentials do technicians need, how long is each valid, and which are required for everyone? (For example CRCST, BLS/CPR, TB test, flu shot.)",
   "May we keep medical documents (TB results, vaccination records), or should we only record that they are complete?",
   "How long must documents be kept after a technician leaves?",
  ]),
 ("Days off",
  "Days a technician takes off during an assignment.",
  [
   "Do days off need approval (by the hospital or the director), or are they just recorded? Should the hospital be told?",
  ]),
 ("Emails",
  "The summary report and emails to technicians and hospitals.",
  [
   "Who should receive the summary report, how often (daily or weekly) and at what time? Should each director get a report with only their own people?",
   "Which address should emails come from (for example sptracker@steris.com), and do they need STERIS branding or a legal footer?",
   "When may the app start sending emails to technicians and hospitals: from day one, or after a trial period?",
  ]),
]

ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=15, textColor=BRAND, spaceBefore=6, spaceAfter=2)
INTRO = ParagraphStyle("intro", parent=ss["Normal"], fontName="Helvetica", fontSize=9.5, textColor=MUTED, spaceAfter=8)
BODY = ParagraphStyle("body", parent=ss["Normal"], fontName="Helvetica", fontSize=10, leading=14, textColor=INK)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=9, leading=11.5)
CELLM = ParagraphStyle("cellm", parent=CELL, textColor=MUTED, fontSize=8.5, leading=11)
HEAD = ParagraphStyle("head", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white, fontSize=8.5)
TITLE = ParagraphStyle("title", parent=BODY, fontName="Helvetica-Bold", fontSize=26, leading=31, textColor=INK, alignment=TA_LEFT)


def page_deco(canvas, doc):
    canvas.saveState()
    w, h = letter
    canvas.setFillColor(BRAND)
    canvas.rect(0, h - 6, w, 6, stroke=0, fill=1)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(0.6 * inch, 0.45 * inch, "SP Traveler Tracker · Questions to clarify")
    canvas.drawRightString(w - 0.6 * inch, 0.45 * inch, f"Page {doc.page}")
    canvas.restoreState()


def cover(canvas, doc):
    page_deco(canvas, doc)
    d = svg2rlg(LOGO)
    scale = 1.9 * inch / d.width
    d.width, d.height = d.width * scale, d.height * scale
    d.scale(scale, scale)
    renderPDF.draw(d, canvas, 0.75 * inch, letter[1] - 1.35 * inch)


story = [Spacer(1, 1.3 * inch),
         Paragraph("SP Traveler Tracker", ParagraphStyle("k", parent=BODY, fontSize=12, textColor=BRAND, fontName="Helvetica-Bold")),
         Spacer(1, 6),
         Paragraph("Questions we need answered", TITLE),
         Spacer(1, 10),
         Paragraph("A short list of business decisions for the new SP Traveler Tracker. Everything else is already built; "
                   "these are the points where we need your rules rather than our assumptions. "
                   "No technical knowledge is needed to answer.", BODY),
         Spacer(1, 18)]

total = sum(len(q) for _, _, q in SECTIONS)
how = [
    ["How to use this document"],
    [Paragraph("1. Answer each question in the <b>Answer</b> column. Short answers are fine.", CELL)],
    [Paragraph("2. If a question does not apply, write \"N/A\". If you are not sure, write who could answer it.", CELL)],
    [Paragraph("3. Return the completed PDF, or reply with question numbers (for example \"B3: 13 weeks\").", CELL)],
    [Paragraph("4. Add anything we missed on the last page.", CELL)],
]
t = Table(how, colWidths=[6.9 * inch])
t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BRAND), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                       ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, 0), 10),
                       ("BACKGROUND", (0, 1), (-1, -1), SOFT), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                       ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
story += [t, Spacer(1, 16)]

letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
items = [(f"{letters[i]}. {title}", str(len(qs))) for i, (title, _, qs) in enumerate(SECTIONS)]
items.append(("<b>Total</b>", f"<b>{total}</b>"))
half = (len(items) + 1) // 2
toc = [[Paragraph("<b>Section</b>", HEAD), Paragraph("<b>Qs</b>", HEAD)] * 2]
for r in range(half):
    row = []
    for col in (items[r], items[r + half] if r + half < len(items) else ("", "")):
        row += [Paragraph(col[0], CELL), Paragraph(col[1], CELL)]
    toc.append(row)
tt = Table(toc, colWidths=[2.95 * inch, 0.5 * inch] * 2)
tt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BRAND), ("GRID", (0, 0), (-1, -1), 0.5, LINE),
                        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("BACKGROUND", (2, half), (3, half), SOFT)]))
story += [tt, Spacer(1, 10),
          Paragraph(f"Prepared {date.today().strftime('%m/%d/%Y')}.", CELLM),
          PageBreak()]

COLS = [0.45 * inch, 3.5 * inch, 3.25 * inch]
for i, (title, intro, qs) in enumerate(SECTIONS):
    L = letters[i]
    rows = [[Paragraph("#", HEAD), Paragraph("Question", HEAD), Paragraph("Answer", HEAD)]]
    for n, q in enumerate(qs, 1):
        rows.append([Paragraph(f"<b>{L}{n}</b>", CELL), Paragraph(q, CELL), ""])
    tbl = Table(rows, colWidths=COLS, repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), BRAND), ("GRID", (0, 0), (-1, -1), 0.5, LINE),
             ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 12), ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]
    for r in range(2, len(rows), 2):
        style.append(("BACKGROUND", (0, r), (1, r), colors.HexColor("#f8fafc")))
    tbl.setStyle(TableStyle(style))
    story += [KeepTogether([Paragraph(f"{L}. {title}", H1), Paragraph(intro, INTRO), tbl]) if len(qs) <= 4
              else Paragraph(f"{L}. {title}", H1)]
    if len(qs) > 4:
        story += [Paragraph(intro, INTRO), tbl]
    story.append(Spacer(1, 14))

story += [PageBreak(), Paragraph("Anything we missed?", H1),
          Paragraph("Use this space for anything not covered above: rules the team follows that aren't written down, "
                    "exceptions, reports you need, or anything else the new system should handle.", INTRO)]
lines = Table([[""] for _ in range(16)], colWidths=[6.9 * inch], rowHeights=[0.38 * inch] * 16)
lines.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE)]))
story.append(lines)

doc = SimpleDocTemplate(OUT, pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                        topMargin=0.6 * inch, bottomMargin=0.75 * inch,
                        title="SP Traveler Tracker – Questions to clarify", author="SP Tracker project",
                        subject="Clarification questionnaire")
doc.build(story, onFirstPage=cover, onLaterPages=page_deco)
print("questions:", total)
