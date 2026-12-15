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
BRAND = colors.HexColor("#016ac9")
SOFT = colors.HexColor("#e6f0fa")
LINE = colors.HexColor("#d5dde8")
MUTED = colors.HexColor("#5d6877")
INK = colors.HexColor("#16202c")

OWNERS = {
    "BUS": "Business owner / leadership",
    "OPS": "Recruiting & operations team",
    "DIR": "Regional directors",
    "FIN": "Finance",
    "IT": "IT / Azure platform team",
    "SEC": "Security, compliance & legal",
}

# (section title, intro, [(question, current assumption in the build, owners)])
SECTIONS = [
 ("Users, roles & access",
  "Who can see and change what.",
  [
   ("Are these five roles right: Admin, Recruiter, Director, Viewer, Finance? Are any missing (for example Credentialing specialist, Account manager)?", "Five roles as listed.", "BUS"),
   ("Will directors sign in themselves, or only receive emails?", "Directors sign in and can move renewals.", "BUS, DIR"),
   ("Should a director see only their own region/placements, or everything?", "Directors see everything (read) and can decide renewals for any placement.", "BUS, DIR"),
   ("Should recruiters see all accounts and technicians, or only the ones assigned to them?", "Recruiters see everything.", "OPS"),
   ("Who may see pay rates, bill rates, stipends and termination reasons?", "Admin and Finance only. Recruiters and directors do not see them.", "BUS, FIN"),
   ("Who may approve or decline a renewal: directors only, or recruiters too?", "Admin, Recruiter and Director.", "BUS, DIR"),
   ("Who may send emails to technicians and hospital contacts (nudges, renewal requests)?", "Admin and Recruiter.", "OPS"),
   ("Will anyone outside the company (hospital contacts, technicians) ever sign in?", "No external users.", "BUS"),
   ("How should a leaver's access be removed: by an admin in the app, or automatically when they leave the Microsoft directory?", "Admin disables them in the app; the Microsoft sign-in also stops working once the account is removed.", "IT"),
   ("Are periodic access reviews required (for example quarterly)?", "Not built; the user list can be exported on request.", "SEC"),
  ]),
 ("Technicians",
  "The people we place.",
  [
   ("Which technician fields are mandatory? (name, email, phone, home city/state, preferred shift, travel radius…)", "Only the name is required; the rest is optional.", "OPS"),
   ("Must we store anything more sensitive (date of birth, SSN, home address, emergency contact)? We recommend not.", "None of these are stored.", "OPS, SEC"),
   ("Are the workforce statuses Active, Prospect and Terminated enough? Do you need others (Inactive, Do not rehire, On leave)?", "Three statuses.", "OPS"),
   ("Confirm: a technician can only be at ONE account at a time. Are there any exceptions (per-diem shifts, split weeks at two hospitals)?", "Strictly one active placement per technician, enforced by the app and the database.", "OPS, BUS"),
   ("How should duplicates be detected (same email, same phone, same name and city)? Should the app block or just warn?", "No duplicate check yet.", "OPS"),
   ("What is the standard list of termination reasons?", "Free text.", "OPS"),
   ("Can a terminated technician be rehired, and should their history carry over?", "Yes: set the status back to Active; history stays.", "OPS"),
   ("Are pay and bill rates kept per technician, per placement, or both?", "Both; placement rates take priority.", "FIN"),
   ("What do annual competency and new-hire competency dates mean exactly, and who records them?", "Annual competency due date triggers alerts at 60 and 30 days.", "OPS"),
  ]),
 ("Placements & statuses",
  "A technician working at an account for a period.",
  [
   ("Do the five statuses match how the team talks: Inbound (not started yet), On Site, Outgoing (ending, not renewing), Completed, Terminated?", "Five statuses plus a separate renewal stage.", "OPS, DIR"),
   ("Is there a difference between an \"Active\" placement and an \"On Site\" placement, or are they the same thing?", "We treat them as the same and flag past-end placements for review.", "OPS"),
   ("Should Inbound switch to On Site automatically on the start date?", "Yes, nightly.", "OPS"),
   ("When the end date passes with no decision, how many grace days before the placement is auto-completed?", "Flagged \"Past end – review\" immediately; auto-completed after 7 days.", "OPS, DIR"),
   ("Is an end date always required? What is the standard contract length (13 weeks)?", "End date optional; the form suggests 13 weeks.", "OPS"),
   ("Which employment types exist? Travel and Local only, or also Per diem, Contract-to-hire, Permanent?", "Travel and Local.", "OPS"),
   ("Must every termination have a reason? Who may terminate a placement?", "Reason required; Admin and Recruiter.", "OPS"),
   ("When a placement ends or is terminated, should a replacement requisition open automatically?", "Not automatic; one click opens it.", "OPS"),
   ("Do we need to track the working days of the week, shift times and on-call/weekend rotation per placement?", "Days of week and shift are tracked.", "OPS"),
   ("Can the start date of an On Site placement be edited, or only the end date?", "Both can be edited and are logged.", "OPS"),
  ]),
 ("Renewals & extensions",
  "Keeping good technicians on site.",
  [
   ("Are these renewal stages right: Due → Asked customer → Customer approved → Tech signed, or Customer declined?", "Those five stages.", "OPS, DIR"),
   ("Are the alert windows right: Critical ≤ 21 days, Urgent ≤ 40, Heads up / renewal window opens ≤ 50?", "21 / 40 / 50 days (admins can change them).", "OPS, DIR"),
   ("Who receives the renewal request email at the hospital, and should the director be copied?", "All account contacts marked \"receives renewal emails\", with the director in Cc.", "OPS, DIR"),
   ("Should the technician also be asked whether they want to extend? Before or after the customer?", "Not built; recorded as the \"Tech signed\" stage.", "OPS"),
   ("What is the usual extension length? Can rates change at extension?", "The new end date is entered by hand; rates can be edited.", "OPS, FIN"),
   ("If the customer declines, does the placement become Outgoing until its end date?", "Yes.", "OPS"),
   ("Do we need the wording of the renewal email approved by Legal or Marketing?", "A plain, editable template.", "BUS, SEC"),
  ]),
 ("Accounts (hospitals)",
  "The customers we staff.",
  [
   ("Is there a hierarchy (health system → hospital → department) or just a flat list of hospitals?", "Flat list.", "OPS"),
   ("Who maintains target headcount and open slots? Should open slots be calculated (target minus on site minus inbound)?", "Entered by hand.", "OPS"),
   ("Does each account have deadlines we must track (for example a credentialing deadline before a technician can start)?", "Kept as an optional date.", "OPS"),
   ("Which credentials does each hospital require beyond the standard set?", "Configurable per account.", "OPS"),
   ("Which contacts do we keep per account (SPD manager, HR, director of nursing…)? Who is the primary contact?", "Any number of contacts; one primary.", "OPS"),
   ("Should accounts have an assigned director and/or recruiter?", "Director is set per placement, not per account.", "OPS, DIR"),
   ("Is there contract information per account (MSA dates, rate card) we should hold?", "Not stored.", "FIN"),
  ]),
 ("Requisitions",
  "Staffing requests from hospitals.",
  [
   ("Does one requisition always equal one technician, or can one request be for several heads?", "One requisition = one technician.", "OPS"),
   ("Is there an approval step before a requisition is open?", "No approval; open on creation.", "OPS, BUS"),
   ("Which fields are required: shift, days, start date, rate, stipends (M&IE, housing)?", "Only the account is required.", "OPS"),
   ("Who may see requisition rates and stipends?", "Admin and Finance.", "FIN"),
   ("Should a requisition close automatically when someone is placed on it?", "Yes, it becomes Filled.", "OPS"),
   ("How should candidate matches be ranked? (home state, distance, shift preference, credentials, availability, past performance)", "Same state, shift preference, completed credentials, active technician.", "OPS"),
   ("Should we calculate real distance (miles) from the technician's home to the hospital?", "Not yet; uses state only.", "OPS"),
  ]),
 ("Recruitment pipeline",
  "Candidates before they become technicians.",
  [
   ("Are these stages right: Contacted, Interested, Screened, Offer sent, Offer accepted (plus Closed)?", "Those stages.", "OPS"),
   ("What is the standard list of candidate sources (Indeed, LinkedIn, referral, job fair…)?", "Free text.", "OPS"),
   ("When an offer is accepted, should the app create the technician and start onboarding automatically?", "Yes.", "OPS"),
   ("Do recruiters need to upload résumés? Should AI read them into the form?", "Not built (planned as an optional AI feature).", "OPS"),
   ("When a candidate is closed, do we need a reason (declined, not qualified, no response)?", "No reason captured.", "OPS"),
   ("Is there a job board or ATS we should integrate with?", "None.", "OPS, IT"),
  ]),
 ("Onboarding",
  "Clearing a new hire before day one: how it works today, and how it should work in the new app.",
  [
   ("Please walk us through onboarding today, step by step, from offer accepted to the first day on site. Who does each step, and how long does it usually take?", "Not documented. The app assumes: offer accepted → three checks → clear → placed.", "OPS"),
   ("Where does onboarding happen today: email and phone, spreadsheets, a vendor portal, a STERIS HR system, or a mix? Please name each tool or portal.", "Unknown.", "OPS, IT"),
   ("Is there an existing onboarding portal (STERIS HR, a background-check vendor, occupational health, a hospital's vendor credentialing system)? Who logs into it, and can it export data or send updates automatically?", "No portal integration; statuses are entered by hand.", "OPS, IT"),
   ("Should new hires use a self-service portal in the new app (sign in, upload documents, sign forms, see what is still missing), or does the recruiter handle everything for them?", "Recruiter handles everything; new hires only receive nudge emails.", "BUS, OPS"),
   ("If there is a new-hire portal, how should they sign in: email link, one-time code, or a Microsoft account? Which pages and data may they see?", "No external sign-in today.", "IT, SEC"),
   ("Which documents and forms does a new hire complete (application, W-4, I-9, direct deposit, policy acknowledgements, facility forms)? Which need an e-signature, and with which tool (DocuSign, Adobe Sign)?", "Not tracked; only credential files can be uploaded.", "OPS, SEC"),
   ("How are background checks, drug screens and medical clearances ordered and returned today: ordered in a vendor portal, results by email, or something else?", "Recruiter records the status by hand.", "OPS"),
   ("Does each hospital have its own vendor credentialing portal (for example Vector VMS, symplr/Vendormate, RepTrax) that the technician must also be cleared in before starting?", "Not tracked.", "OPS"),
   ("Who confirms a new hire is fully cleared to start, and how is the hospital told the start date?", "Recruiter marks onboarding Clear.", "OPS"),
   ("Are three checks enough: Background, Medical, Competency? What else is needed (drug screen, I-9, orientation, facility badge, EHR access)?", "Three checks with statuses Pending, Scheduled, Clear, Failed.", "OPS"),
   ("Who updates each check, and does a vendor send results we could import (background check company, occupational health clinic)?", "Updated by hand by the recruiter.", "OPS, IT"),
   ("How much detail about background and medical results may we store? We recommend only the status, never the result itself.", "Only the status is stored.", "SEC, OPS"),
   ("Nudge emails to new hires: is email enough, or is SMS needed? What should the message say?", "Email only, editable template.", "OPS"),
   ("Should nudges go out automatically (for example every 3 days while a check is pending), or only when a recruiter clicks?", "Manual only (keeps the number of jobs low).", "OPS"),
   ("What happens when all checks are clear: create the placement automatically, or notify the recruiter?", "Onboarding becomes Clear; the recruiter places them.", "OPS"),
   ("Are the close-out reasons right: Offer withdrew, Ghosted, Facility changed?", "Those three.", "OPS"),
  ]),
 ("Credentials & documents",
  "Certifications and the files that prove them.",
  [
   ("What is the master list of credential types, how long is each valid, and which are required by default? (CRCST, background check, drug screen, TB test, Hep B, flu, BLS/CPR, competency…)", "Eight sample types; admins can edit the list.", "OPS"),
   ("Are the credential expiry alert windows right (60 and 30 days)?", "Yes, configurable.", "OPS"),
   ("Which files may be uploaded (PDF, PNG, JPEG) and what is the maximum size?", "PDF/PNG/JPEG, 15 MB.", "OPS, IT"),
   ("Should medical documents (TB results, vaccination records) be uploaded at all, given they may be health information?", "Allowed; access limited to signed-in staff; every view is logged.", "SEC"),
   ("How long must documents be kept after a technician leaves? Who may delete them?", "Kept indefinitely; Admin and Recruiter may delete.", "SEC"),
   ("May AI read uploaded documents to suggest the credential number and dates? (A person always reviews before saving.)", "Yes, when AI is configured.", "SEC, BUS"),
   ("Who verifies a credential as complete? Is a second check needed?", "The person who marks it Complete is recorded.", "OPS"),
  ]),
 ("Days off (RDO)",
  "Requested days off during an assignment.",
  [
   ("Does a day off need approval (by the hospital or the director), or is it just recorded?", "Just recorded.", "OPS"),
   ("Should the hospital contact be emailed when days off are logged?", "No.", "OPS"),
   ("Are there limits (days per contract, blackout dates)? Paid or unpaid?", "Up to 60 days per entry; overlapping entries are blocked.", "OPS, FIN"),
  ]),
 ("Notifier report & emails",
  "The combined report email and all other outgoing email.",
  [
   ("Who should receive the combined report (roles and/or named people)?", "Admins.", "BUS"),
   ("How often: daily or weekly? On which day, at what time (Eastern)?", "Daily at 7:00 AM Eastern (off until enabled).", "BUS"),
   ("Which sections should the report include: contracts ending, past end, renewals, onboarding, credentials expiring, open requisitions?", "All six.", "BUS, DIR"),
   ("Should directors get their own report with only their placements?", "One shared report.", "DIR"),
   ("Which sender address and domain should email come from? Who can verify the domain in Azure?", "Azure-managed test domain until a company domain is verified.", "IT"),
   ("Do emails need STERIS branding, a legal footer or an unsubscribe link?", "Simple branded template, no footer.", "BUS, SEC"),
   ("When should we switch the notifier on (NOTIFIER_ENABLED) and allow scheduled sending (NOTIFIER_AUTO_SEND)?", "Both off.", "BUS"),
   ("Is SMS or Microsoft Teams notification wanted in addition to email?", "Email only.", "BUS, IT"),
  ]),
 ("Reports & dashboard",
  "What management needs to see.",
  [
   ("Which numbers must be on the home dashboard?", "On site, hospitals, fill rate, expiring by urgency, open slots, inbound, onboarding, unassigned, open requisitions.", "BUS"),
   ("Which reports are needed, for whom, and how often? (headcount by account/director, renewal rate, revenue at risk, time to fill)", "Activity report and business summary.", "BUS, FIN"),
   ("Is export to Excel/CSV required? From which screens?", "Not built yet.", "BUS, FIN"),
   ("Do we need trends over time (monthly snapshots), or only today's numbers?", "Today's numbers only.", "BUS"),
   ("How should fill rate be calculated?", "(Target headcount − open slots) ÷ target headcount.", "BUS, FIN"),
  ]),
 ("AI assistant & agents (MCP)",
  "The chat assistant and access for external AI agents.",
  [
   ("Is the use of Azure OpenAI GPT-5 approved for this data? Which data may be sent to it?", "Only working data is sent: names, cities, dates, statuses. No contact details, rates or screening results.", "SEC, BUS"),
   ("Is there an Azure OpenAI resource in a US region with a GPT-5 deployment and enough quota? Who owns it?", "Assumed to exist; deployment name \"gpt-5\".", "IT"),
   ("Which roles may use the assistant?", "All roles; each sees only the actions its role allows.", "BUS"),
   ("The assistant never changes data without the user clicking Confirm. Is that the right level of control for every action, including sending emails?", "Yes, for every change.", "BUS, SEC"),
   ("How long should chat conversations be kept?", "Kept until the user deletes them.", "SEC"),
   ("Should we turn on Azure AI Content Safety (Prompt Shields) as an extra protection against prompt injection?", "Supported; off until an endpoint is provided.", "SEC, IT"),
   ("Which external AI agents will use the MCP server (Microsoft Copilot Studio, VS Code, Claude Desktop, others)? Who gets an access key, and acting as which user?", "None configured; keys are issued per user by IT.", "IT, BUS"),
   ("What preferred tone should the assistant use (professional, friendly, brief)?", "Professional by default; each user can change it.", "BUS"),
   ("Is there a monthly AI budget or a usage cap?", "20 messages per user per minute; no monthly cap.", "FIN, IT"),
  ]),
 ("Azure hosting & operations",
  "Technical environment questions for the IT/Azure team.",
  [
   ("Which Azure subscription and resource group should we use? Is it STERIS's tenant or tekgo's?", "Unknown.", "IT"),
   ("Which US region: East US 2, Central US, or another? Is a second region needed for disaster recovery?", "East US 2, single region.", "IT"),
   ("How many environments: dev, test and prod? Who may deploy to prod?", "One template, deployable per environment.", "IT"),
   ("Must traffic stay on a private network (VNet, private endpoints), or are public endpoints with sign-in acceptable?", "Public endpoints, encrypted (HTTPS), with Microsoft sign-in.", "IT, SEC"),
   ("What custom domain should the app use (for example tracker.steris.com)? Who issues the certificate?", "Azure default domain.", "IT"),
   ("Which Microsoft Entra tenant hosts the app registrations? Who can create them and grant consent?", "Two app registrations (API and web) are needed.", "IT"),
   ("Which CI/CD tool should we use (GitHub Actions, Azure DevOps)? Where does the code live?", "Not set up.", "IT"),
   ("What backup and recovery targets apply (how much data may be lost, how fast must we recover)?", "Azure SQL default backups (point-in-time restore, 7 days).", "IT, SEC"),
   ("Who receives monitoring alerts (failed jobs, errors, downtime), and by which channel?", "Logs go to Log Analytics; no alert rules yet.", "IT"),
   ("Is there a monthly hosting budget?", "Small serverless sizes chosen to keep cost low.", "FIN, IT"),
   ("Is Azure Cache for Redis allowed, or must we use a different queue service?", "Azure Cache for Redis (Basic).", "IT"),
   ("Uptime expectation and maintenance windows?", "Business hours, best effort.", "BUS, IT"),
  ]),
 ("Security, privacy & compliance",
  "Rules the system must meet.",
  [
   ("Is any data in scope for HIPAA (medical clearance, TB tests, vaccinations)? Is a Business Associate Agreement needed with any party?", "We store statuses only, but documents may contain health information.", "SEC"),
   ("How long must we keep: technician records, documents, audit logs, emails sent, AI chat history?", "Everything is kept indefinitely.", "SEC"),
   ("Must all data stay in the United States?", "Yes; all resources are in US regions.", "SEC"),
   ("Is a security review or penetration test required before go-live? By whom?", "Not planned.", "SEC"),
   ("Are there company security standards we must follow (password policy, MFA, logging, vulnerability scanning)?", "Microsoft sign-in (MFA set by your tenant policy), HTTPS, audit log of every change.", "SEC, IT"),
   ("Can technicians ask to see or delete their data? Who handles such requests?", "No process yet.", "SEC"),
  ]),
 ("Integrations",
  "Other systems the tracker may need to talk to.",
  [
   ("Should technicians, placements or rates sync with HR or payroll (Workday, ADP, UKG…)?", "No integration.", "BUS, IT, FIN"),
   ("Any STERIS systems (CRM, contracts, invoicing) that should receive or provide data?", "None.", "BUS, IT"),
   ("Should key events appear in Microsoft Teams or Outlook calendars (start dates, contract ends)?", "No.", "BUS"),
  ]),
 ("Usability & accessibility",
  "How and where people use the app.",
  [
   ("Will people use the app on phones or tablets in the field, or mainly on desktop?", "Desktop first; works on phones.", "OPS"),
   ("Which browsers must be supported?", "Current Edge and Chrome.", "IT"),
   ("Is a formal accessibility standard required (WCAG 2.1 AA)?", "Built with accessibility in mind; not formally audited.", "BUS, SEC"),
   ("English only, or Spanish too?", "English only.", "BUS"),
   ("Do different accounts work in different time zones, and should dates follow the hospital's zone?", "One business time zone: US Eastern.", "OPS"),
   ("Is training needed (videos, guides, live session)? Who delivers it?", "Not planned.", "BUS"),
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
         Paragraph("Business, operational and technical questions for the new SP Traveler Tracker, a standalone system built from scratch. "
                   "Your answers decide how each module works, from onboarding to hosting.", BODY),
         Spacer(1, 18)]

total = sum(len(q) for _, _, q in SECTIONS)
how = [
    ["How to use this document"],
    [Paragraph("1. Answer each question in the <b>Answer</b> column. Short answers are fine.", CELL)],
    [Paragraph("2. If a question does not apply, write \"N/A\". If you are not sure, write who could answer it.", CELL)],
    [Paragraph("3. Return the completed PDF, or reply with question numbers (for example \"C4: 10 grace days\").", CELL)],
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
    for n, (q, _a, _o) in enumerate(qs, 1):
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
