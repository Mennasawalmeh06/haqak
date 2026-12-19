"""TOOL C — PDF report generation (ReportLab) + verification.

Arabic: ReportLab has no native bidi/shaping, so Arabic paragraphs use a small custom flowable
(RTLParagraph) that wraps words in logical order, then shapes (arabic_reshaper) and reorders
(python-bidi) each line before drawing it right-aligned. Mixed Arabic/English is handled per line.

The report can only be produced through generate_report(), which the API calls after
the approval gate; verify_report() re-opens the file with PyMuPDF to prove it is valid.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

import arabic_reshaper
import pymupdf
from bidi.algorithm import get_display  # this implementation mirrors brackets correctly
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)

from haqak.config import FONTS_DIR, REPORT_DIR

NAVY = colors.HexColor("#0E1B33")
TEAL = colors.HexColor("#0F6B6B")
TEAL_SOFT = colors.HexColor("#E3F0EE")
IVORY = colors.HexColor("#FAF6EE")
GOLD = colors.HexColor("#B8954A")
INK = colors.HexColor("#1B2333")
MUTED = colors.HexColor("#5C6577")
RED = colors.HexColor("#A33A2E")
AMBER = colors.HexColor("#9A6B12")
GREEN = colors.HexColor("#1E6B47")

_fonts_ready = False


def _register_fonts():
    global _fonts_ready
    if _fonts_ready:
        return
    for name, file in (("Plex", "IBMPlexSansArabic-Regular.ttf"), ("Plex-Medium", "IBMPlexSansArabic-Medium.ttf"),
                       ("Plex-Bold", "IBMPlexSansArabic-Bold.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(FONTS_DIR / file)))
    pdfmetrics.registerFontFamily("Plex", normal="Plex", bold="Plex-Bold", italic="Plex", boldItalic="Plex-Bold")
    _fonts_ready = True


AR = re.compile(r"[؀-ۿ]")


def has_ar(s: str) -> bool:
    return bool(AR.search(s or ""))


def vis(s: str, base: str = "R") -> str:
    """Shape + reorder one LINE of text for drawing."""
    if not has_ar(s):
        return s
    return get_display(arabic_reshaper.reshape(s), base_dir=base)


def esc(s) -> str:
    return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class RTLParagraph(Flowable):
    """Right-to-left paragraph with correct Arabic shaping and line wrapping."""

    def __init__(self, text: str, font="Plex", size=10, leading=None, color=INK, bullet=False):
        super().__init__()
        self.text, self.font, self.size = text or "", font, size
        self.leading = leading or size * 1.6
        self.color, self.bullet = color, bullet
        self.lines: list[str] = []

    def wrap(self, avail_w, avail_h):
        self.width = avail_w
        self.lines = []
        for para in self.text.split("\n"):
            words, cur = para.split(), ""
            for w in words:
                trial = f"{cur} {w}".strip()
                if stringWidth(vis(trial), self.font, self.size) <= avail_w - 4 or not cur:
                    cur = trial
                else:
                    self.lines.append(cur)
                    cur = w
            self.lines.append(cur)
        self.height = len(self.lines) * self.leading
        return avail_w, self.height

    def split(self, avail_w, avail_h):
        self.wrap(avail_w, avail_h)
        n = int(avail_h // self.leading)
        if n <= 0 or n >= len(self.lines):
            return [] if n <= 0 else [self]
        a = RTLParagraph("\n".join(self.lines[:n]), self.font, self.size, self.leading, self.color)
        b = RTLParagraph("\n".join(self.lines[n:]), self.font, self.size, self.leading, self.color)
        return [a, b]

    def draw(self):
        c = self.canv
        c.setFont(self.font, self.size)
        c.setFillColor(self.color)
        y = self.height - self.size
        for line in self.lines:
            c.drawRightString(self.width, y, vis(line))
            y -= self.leading


class Mark(Flowable):
    """INSAF geometric mark: a shield built from three evidence bars joined by a gold node."""

    def __init__(self, size=34, dark=False):
        super().__init__()
        self.size = size
        self.dark = dark
        self.width = self.height = size

    def draw(self):
        draw_mark(self.canv, 0, 0, self.size, on_dark=self.dark)


def draw_mark(c, x, y, s, on_dark=True):
    c.saveState()
    c.translate(x, y)
    k = s / 64.0
    p = c.beginPath()
    p.moveTo(32 * k, 62 * k)
    p.lineTo(58 * k, 52 * k)
    p.lineTo(58 * k, 30 * k)
    p.curveTo(58 * k, 14 * k, 46 * k, 5 * k, 32 * k, 1 * k)
    p.curveTo(18 * k, 5 * k, 6 * k, 14 * k, 6 * k, 30 * k)
    p.lineTo(6 * k, 52 * k)
    p.close()
    c.setFillColor(TEAL)
    c.setStrokeColor(GOLD if on_dark else TEAL)
    c.setLineWidth(1.2 * k)
    c.drawPath(p, fill=1, stroke=1)
    c.setFillColor(IVORY)
    for i, (x0, w) in enumerate(((16, 26), (16, 20), (16, 14))):
        c.roundRect(x0 * k, (40 - i * 9) * k, w * k, 4.2 * k, 2 * k, fill=1, stroke=0)
    c.setStrokeColor(GOLD)
    c.setLineWidth(1.4 * k)
    c.line(42 * k, 42 * k, 46 * k, 29 * k)
    c.line(36 * k, 33 * k, 46 * k, 29 * k)
    c.setFillColor(GOLD)
    c.circle(46 * k, 29 * k, 3.6 * k, fill=1, stroke=0)
    c.restoreState()


T = {
    "title": ("Complaint Preparation Report", "تقرير إعداد الشكوى"),
    "subtitle": ("Prepared with INSAF — Financial Rights Agent", "أُعِدّ باستخدام إنصاف — وكيل الحقوق المالية"),
    "case": ("Case", "الحالة"), "generated": ("Generated", "تاريخ الإنشاء"),
    "approved": ("Approved by user", "اعتمده المستخدم"), "hash": ("Approved content fingerprint", "بصمة المحتوى المعتمد"),
    "s_summary": ("1. Case summary", "١. ملخص الحالة"),
    "s_owed": ("2. Amount owed and stress test", "٢. المبلغ المستحق واختبار قوة الشكوى"),
    "s_route": ("3. Complaint route (official guidance)", "٣. مسار الشكوى (الإرشادات الرسمية)"),
    "s_timeline": ("4. Timeline", "٤. التسلسل الزمني"), "s_evidence": ("5. Evidence checklist", "٥. قائمة الأدلة"),
    "s_obs": ("6. Observations (INSAF interpretation — review required)", "٦. ملاحظات (تفسير إنصاف — تتطلب المراجعة)"),
    "s_facts": ("7. Extracted facts with sources", "٧. الحقائق المستخرجة ومصادرها"),
    "s_draft": ("8. Complaint draft (approved by the user)", "٨. مسودة الشكوى (اعتمدها المستخدم)"),
    "s_refs": ("9. Official references", "٩. المراجع الرسمية"),
    "s_log": ("10. Agent execution record", "١٠. سجل تنفيذ الوكيل"),
    "s_limits": ("11. Limitations and disclaimer", "١١. القيود وإخلاء المسؤولية"),
    "owed_total": ("Total owed to the customer (recalculated in code)", "إجمالي المستحق للعميل (محسوب بالكود)"),
    "finding": ("Finding", "البند"), "calc": ("Calculation", "طريقة الحساب"), "owed": ("Owed", "المستحق"),
    "strength": ("Complaint strength after the Bank's Advocate stress test", "قوة الشكوى بعد اختبار محامي البنك"),
    "objection": ("Bank's likely objection", "اعتراض البنك المتوقع"), "verdict": ("Judge's verdict", "حكم الحَكَم"),
    "annex_note": ("The original pages that prove each finding follow this report, with the exact lines highlighted.",
                   "الصفحات الأصلية التي تثبت كل بند مرفقة بعد هذا التقرير، والسطور المعنية مظلّلة."),
    "issue": ("Issue type", "نوع المشكلة"), "provider": ("Provider", "مقدّم الخدمة"),
    "outcome": ("Requested outcome", "النتيجة المطلوبة"), "desc": ("User description", "وصف المستخدم"),
    "present": ("Present", "متوفر"), "missing": ("Missing", "ناقص"), "uncertain": ("Uncertain", "غير مؤكد"),
    "item": ("Item", "البند"), "status": ("Status", "الحالة"), "basis": ("Basis", "الأساس"),
    "official": ("Official CBJ source", "مصدر رسمي — البنك المركزي"), "practice": ("INSAF practice", "ممارسة إنصاف"),
    "date": ("Date", "التاريخ"), "event": ("Event", "الحدث"), "source": ("Source", "المصدر"),
    "kind": ("Type", "النوع"), "value": ("Value", "القيمة"),
    "footer": ("INSAF prepares complaint files only. It does not submit complaints, contact institutions or give legal advice.",
               "إنصاف يُعِدّ ملفات الشكاوى فقط، ولا يقدّمها ولا يتواصل مع المؤسسات ولا يقدّم استشارة قانونية."),
    "demo": ("FICTIONAL DEMONSTRATION DATA", "بيانات تجريبية وهمية"),
    "page": ("Page", "صفحة"), "of": ("of", "من"),
}

LIMITS = {
    "en": ["This report organises information supplied by the user and found in the uploaded documents. INSAF did not "
           "verify any document with the institution.",
           "Observations are automated interpretations of the documents. They are not legal conclusions; the user must "
           "check them before relying on them.",
           "Official guidance is quoted from Central Bank of Jordan publications captured on 14/12/2026. Rules may "
           "change; check the linked source before submitting.",
           "INSAF did not submit this complaint, did not contact any institution and did not access any account. "
           "The user decides whether, where and how to submit it.",
           "Values marked 'uncertain' or read by OCR may contain recognition errors."],
    "ar": ["يُنظّم هذا التقرير المعلومات التي قدّمها المستخدم وتلك الموجودة في الوثائق المرفوعة، ولم يتحقق إنصاف من أي وثيقة لدى المؤسسة.",
           "الملاحظات تفسيرات آلية للوثائق وليست استنتاجات قانونية، ويجب على المستخدم التحقق منها قبل الاعتماد عليها.",
           "الإرشادات الرسمية مقتبسة من منشورات البنك المركزي الأردني كما حُفظت بتاريخ 14/12/2026، وقد تتغير القواعد؛ "
           "راجع المصدر المرفق رابطه قبل التقديم.",
           "لم يقدّم إنصاف هذه الشكوى ولم يتواصل مع أي مؤسسة ولم يدخل إلى أي حساب. المستخدم هو من يقرر إن كان سيقدّمها وأين وكيف.",
           "القيم المعلّمة بأنها غير مؤكدة أو المقروءة بالتعرّف الضوئي قد تحتوي على أخطاء."],
}


class ReportBuilder:
    def __init__(self, case: dict):
        _register_fonts()
        self.case = case
        self.lang = case.get("language", "en")
        self.ar = self.lang == "ar"
        self.i = 1 if self.ar else 0
        al = TA_RIGHT if self.ar else TA_LEFT
        self.st = {
            "body": ParagraphStyle("body", fontName="Plex", fontSize=9.5, leading=15, textColor=INK, alignment=al),
            "small": ParagraphStyle("small", fontName="Plex", fontSize=8, leading=12, textColor=MUTED, alignment=al),
            "cell": ParagraphStyle("cell", fontName="Plex", fontSize=8.2, leading=12, textColor=INK),
            "cellb": ParagraphStyle("cellb", fontName="Plex-Bold", fontSize=8.2, leading=12, textColor=NAVY),
            "h": ParagraphStyle("h", fontName="Plex-Bold", fontSize=13, leading=20, textColor=NAVY, alignment=al,
                                spaceBefore=10, spaceAfter=6),
        }

    def t(self, key):
        return T[key][self.i]

    # text helpers --------------------------------------------------------
    def para(self, text, style="body", color=None):
        text = text or ""
        if self.ar or has_ar(text):
            st = self.st[style]
            if self.ar:
                return RTLParagraph(text, st.fontName, st.fontSize, st.leading, color or st.textColor)
            # English report with an Arabic fragment: render the Arabic run visually per paragraph
            return Paragraph(esc(vis(text, "L")), st)
        return Paragraph(esc(text).replace("\n", "<br/>"), self.st[style])

    def cell(self, text, bold=False):
        text = str(text if text is not None else "")
        st = self.st["cellb" if bold else "cell"]
        if has_ar(text):
            return RTLParagraph(text, st.fontName, st.fontSize, st.leading, st.textColor) if self.ar else \
                Paragraph(esc(vis(text, "L")), st)
        return Paragraph(esc(text), st)

    def heading(self, key):
        return [CondPageBreak(40 * mm), self.para(self.t(key), "h", NAVY),
                HR(TEAL), Spacer(1, 4)]

    def table(self, rows, widths, header=True, zebra=True):
        if self.ar:
            rows = [list(reversed(r)) for r in rows]
            widths = list(reversed(widths))
        tbl = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
        style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D5D9E0")),
                 ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                 ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
        if header:
            style.append(("BACKGROUND", (0, 0), (-1, 0), TEAL_SOFT))
        if zebra:
            for r in range(1 if header else 0, len(rows)):
                if r % 2 == 0:
                    style.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#FBFAF7")))
        tbl.setStyle(TableStyle(style))
        return tbl

    # page decoration ----------------------------------------------------
    def _on_page(self, c, doc):
        w, h = A4
        c.saveState()
        if doc.page == 1:
            c.setFillColor(NAVY)
            c.rect(0, h - 62 * mm, w, 62 * mm, fill=1, stroke=0)
            c.setFillColor(GOLD)
            c.rect(0, h - 63.2 * mm, w, 1.2 * mm, fill=1, stroke=0)
            # subtle evidence-line motif
            c.setStrokeColor(colors.HexColor("#1D3050"))
            c.setLineWidth(0.6)
            for i in range(9):
                c.line(w - 80 * mm + i * 8 * mm, h - 8 * mm, w - 40 * mm + i * 8 * mm, h - 58 * mm)
            draw_mark(c, (w - 34 * mm) if self.ar else 18 * mm, h - 36 * mm, 16 * mm)
            c.setFillColor(IVORY)
            c.setFont("Plex-Bold", 21)
            title, sub = self.t("title"), self.t("subtitle")
            brand = vis("إنصاف") + "  INSAF" if not self.ar else "INSAF  " + vis("إنصاف")
            if self.ar:
                c.drawRightString(w - 40 * mm, h - 24 * mm, vis(title))
                c.setFont("Plex", 10.5)
                c.setFillColor(colors.HexColor("#C9D3E3"))
                c.drawRightString(w - 40 * mm, h - 32 * mm, vis(sub))
                c.setFillColor(GOLD)
                c.setFont("Plex-Bold", 11)
                c.drawRightString(w - 40 * mm, h - 44 * mm, brand)
            else:
                c.drawString(40 * mm, h - 24 * mm, title)
                c.setFont("Plex", 10.5)
                c.setFillColor(colors.HexColor("#C9D3E3"))
                c.drawString(40 * mm, h - 32 * mm, sub)
                c.setFillColor(GOLD)
                c.setFont("Plex-Bold", 11)
                c.drawString(40 * mm, h - 44 * mm, brand)
        else:
            c.setFillColor(NAVY)
            c.rect(0, h - 11 * mm, w, 11 * mm, fill=1, stroke=0)
            draw_mark(c, 14 * mm if not self.ar else w - 21 * mm, h - 9.5 * mm, 7.5 * mm)
            c.setFont("Plex-Medium", 8.5)
            c.setFillColor(IVORY)
            label = f"INSAF · {self.case['id']}"
            if self.ar:
                c.drawRightString(w - 24 * mm, h - 7 * mm, vis(f"إنصاف · {self.case['id']}"))
            else:
                c.drawString(24 * mm, h - 7 * mm, label)
        if self.case.get("demo_data"):
            c.setFillColor(RED)
            c.setFont("Plex-Bold", 7.5)
            c.drawCentredString(w / 2, 13 * mm, vis(f"{T['demo'][0]} · {T['demo'][1]}", "L"))
        c.setFillColor(MUTED)
        c.setFont("Plex", 7.3)
        c.drawCentredString(w / 2, 8.5 * mm, vis(self.t("footer"), "R" if self.ar else "L"))
        c.setStrokeColor(GOLD)
        c.setLineWidth(0.5)
        c.line(18 * mm, 17 * mm, w - 18 * mm, 17 * mm)
        c.restoreState()

    # content -------------------------------------------------------------
    def story(self) -> list:
        case, ar = self.case, self.ar
        s = []
        u = case.get("understanding") or {}
        appr = case.get("approval") or {}
        from haqak.agent.understanding import ISSUE_TYPES  # local import keeps the tool importable on its own
        issue = ISSUE_TYPES.get(u.get("issue_type"), {}).get("ar" if ar else "en", u.get("issue_type") or "—")
        meta_rows = [
            [self.cell(self.t("case"), True), self.cell(case["id"])],
            [self.cell(self.t("generated"), True), self.cell(datetime.now().strftime("%d/%m/%Y %H:%M"))],
            [self.cell(self.t("approved"), True), self.cell(appr.get("approved_at", "—"))],
            [self.cell(self.t("hash"), True), self.cell((appr.get("content_hash") or "—")[:32] + "…")],
        ]
        s += [Spacer(1, 48 * mm), self.table(meta_rows, [45 * mm, 120 * mm], header=False, zebra=False), Spacer(1, 6)]

        s += self.heading("s_summary")
        provider = next((i["evidence"][0] for i in (case.get("evidence") or {}).get("items", [])
                         if i["id"] == "provider_identified" and i["status"] == "present" and i["evidence"]), "—")
        rows = [[self.cell(self.t("issue"), True), self.cell(issue)],
                [self.cell(self.t("provider"), True), self.cell(provider)],
                [self.cell(self.t("outcome"), True), self.cell(self.outcomes(case) or "—")]]
        s += [self.table(rows, [45 * mm, 120 * mm], header=False, zebra=False), Spacer(1, 6),
              self.para(self.t("desc") + ":", "small"), self.para(case.get("narrative", ""))]
        if u.get("summary"):
            s += [Spacer(1, 4), self.para(u["summary"], "small")]

        s += self.owed_section(case)

        route = case.get("route") or {}
        s += self.heading("s_route")
        s.append(self.para(route.get("ar" if ar else "en", "—")))
        b = route.get("basis")
        if b:
            s += [Spacer(1, 4), self.quote(b)]

        s += self.heading("s_timeline")
        tl = case.get("timeline") or []
        if tl:
            rows = [[self.cell(self.t("date"), True), self.cell(self.t("event"), True), self.cell(self.t("source"), True)]]
            for e in tl:
                src = e["source"] + (f" · p.{e['page']}" if e.get("page") else "")
                rows.append([self.cell(e["date"]), self.cell(e["description"]), self.cell(src)])
            s.append(self.table(rows, [24 * mm, 96 * mm, 45 * mm]))
        else:
            s.append(self.para("—"))

        s += self.heading("s_evidence")
        ev = (case.get("evidence") or {}).get("items", [])
        rows = [[self.cell(self.t("item"), True), self.cell(self.t("status"), True), self.cell(self.t("basis"), True)]]
        for it in ev:
            label = it["label_ar"] if ar else it["label_en"]
            note = it["note_ar"] if ar else it["note_en"]
            evid = "; ".join(str(x) for x in it["evidence"][:3])
            txt = label + (f"\n{evid}" if evid else "") + (f"\n{note}" if note else "")
            basis = (f"{self.t('official')}: {it['basis']['locator']}" if it.get("basis") else self.t("practice"))
            rows.append([self.cell(txt), self.status_cell(it["status"]), self.cell(basis)])
        s.append(self.table(rows, [96 * mm, 24 * mm, 45 * mm]))

        s += self.heading("s_obs")
        obs = case.get("observations") or []
        if obs:
            for o in obs:
                s += [self.para("• " + o["ar" if ar else "en"]), Spacer(1, 2)]
        else:
            s.append(self.para("—"))

        s += self.heading("s_facts")
        facts = [f for f in case.get("facts", []) if f.get("included", True) and f["kind"] != "answer"][:60]
        rows = [[self.cell(self.t("kind"), True), self.cell(self.t("value"), True), self.cell(self.t("source"), True)]]
        for f in facts:
            src = f["source"] + (f" · p.{f['page']}" if f.get("page") else "") + \
                  (" · " + ("معدّل" if ar else "edited") if f.get("edited") else "") + \
                  (" · OCR" if f.get("confidence") in ("medium", "low") and f["provenance"] == "document_extracted" else "")
            val = f["value"] if not f.get("normalized") or f["kind"] in ("institution", "clause", "fee") else \
                f"{f['value']} → {f['normalized']}"
            rows.append([self.cell(f["kind"]), self.cell(val[:160]), self.cell(src)])
        s.append(self.table(rows, [22 * mm, 98 * mm, 45 * mm]))

        d = case.get("draft") or {}
        s += self.heading("s_draft")
        s += [self.para(d.get("subject", ""), "body", NAVY), Spacer(1, 4)]
        # one table row per paragraph so a long draft can flow across pages
        blocks = [b for b in re.split(r"\n\s*\n", d.get("body", "")) if b.strip()] or ["—"]
        bt = Table([[self.para(b)] for b in blocks], colWidths=[165 * mm])
        bt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), IVORY), ("BOX", (0, 0), (-1, -1), 0.6, GOLD),
                                ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                                ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        s.append(bt)

        s += self.heading("s_refs")
        for r in case.get("references", [])[:10]:
            s += [self.quote(r), Spacer(1, 5)]

        s += self.heading("s_log")
        tools = [e for e in case.get("events", []) if e["type"] in ("tool_result", "plan", "plan_revised", "llm_call",
                                                                    "fallback", "approval")]
        rows = [[self.cell("#", True), self.cell(self.t("event"), True), self.cell("ms", True)]]
        for e in tools[:40]:
            rows.append([self.cell(e["seq"]), self.cell(e["title_ar"] if ar else e["title_en"]),
                         self.cell(e.get("duration_ms", ""))])
        s.append(self.table(rows, [12 * mm, 131 * mm, 22 * mm]))

        s += self.heading("s_limits")
        for line in LIMITS[self.lang]:
            s += [self.para("• " + line, "small"), Spacer(1, 2)]
        return s

    def owed_section(self, case) -> list:
        """Auditor's recalculation + the debate's verdicts (both produced by agents before approval)."""
        a, d = case.get("audit") or {}, case.get("debate") or {}
        if not a.get("items") and not d.get("rounds"):
            return []
        s = self.heading("s_owed")
        if a.get("items"):
            rows = [[self.cell(self.t("finding"), True), self.cell(self.t("calc"), True), self.cell(self.t("owed"), True)]]
            for it in a["items"]:
                rows.append([self.cell(it["title_ar" if self.ar else "title_en"]),
                             self.cell(it["calculation_ar" if self.ar else "calculation_en"]),
                             self.cell(f"{it['owed']} {it['currency']}")])
            rows.append([self.cell(self.t("owed_total"), True), self.cell(""),
                         self.cell(f"{a['total_owed']} {a['currency']}", True)])
            s += [self.table(rows, [45 * mm, 95 * mm, 25 * mm]), Spacer(1, 6)]
        if d.get("rounds"):
            s.append(self.para(f"{self.t('strength')}: {d['score']}% — {d['label_ar' if self.ar else 'label_en']}", "body", NAVY))
            vt = {"rebutted": ("Rebutted with evidence", "مردود بالأدلة"), "fixed": ("Handled", "عولج"),
                  "partial": ("Partly answered", "مردود جزئياً"), "conceded": ("Weak point", "نقطة ضعف")}
            rows = [[self.cell(self.t("objection"), True), self.cell(self.t("verdict"), True)]]
            for r in d["rounds"]:
                rows.append([self.cell(r["objection_ar" if self.ar else "objection_en"]), self.cell(vt[r["verdict"]][self.i])])
            s += [Spacer(1, 4), self.table(rows, [125 * mm, 40 * mm])]
        if a.get("items"):
            s += [Spacer(1, 4), self.para(self.t("annex_note"), "small")]
        return s

    def outcomes(self, case) -> str:
        from haqak.agent.drafting import OUTCOME_TEXT
        u = case.get("understanding") or {}
        labels = [OUTCOME_TEXT[o][self.i] for o in (u.get("desired_outcomes") or []) if o in OUTCOME_TEXT]
        ans = (case.get("answers") or {}).get("desired_outcome")
        if ans and ans.get("status") == "provided":
            labels.append(ans["value"])
        return ("، " if self.ar else ", ").join(labels)

    def status_cell(self, status):
        color = {"present": GREEN, "missing": RED, "uncertain": AMBER}[status]
        st = ParagraphStyle("st", fontName="Plex-Bold", fontSize=8.2, leading=12, textColor=color)
        txt = self.t(status)
        return RTLParagraph(txt, "Plex-Bold", 8.2, 12, color) if self.ar else Paragraph(esc(txt), st)

    def quote(self, ref: dict):
        title = ref.get("title_ar") if self.ar and ref.get("title_ar") else ref.get("title")
        head = f"{title} — {ref.get('locator', '')}"
        quote = ref.get("text", "")[:700]
        inner = [self.para(head, "body", TEAL), Spacer(1, 2),
                 Paragraph(esc(quote), self.st["small"]),
                 Paragraph(esc(ref.get("url", "")), ParagraphStyle("u", fontName="Plex", fontSize=7, leading=10,
                                                                   textColor=TEAL))]
        tbl = Table([[inner]], colWidths=[165 * mm])
        side = "RIGHT" if self.ar else "LEFT"
        tbl.setStyle(TableStyle([("LINEBEFORE" if side == "LEFT" else "LINEAFTER", (0, 0), (0, 0), 2, GOLD),
                                 ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F6F8F8")),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8)]))
        return KeepTogether(tbl)


class HR(Flowable):
    def __init__(self, color):
        super().__init__()
        self.color = color

    def wrap(self, w, h):
        self.width = w
        return w, 2

    def draw(self):
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(0.8)
        self.canv.line(0, 1, self.width, 1)


def generate_report(case: dict) -> dict:
    """Build the PDF. Caller (API) must have verified the approval gate."""
    if (case.get("status") != "approved") or not case.get("approval"):
        raise PermissionError("Report generation refused: the case has not been approved by the user.")
    builder = ReportBuilder(case)
    out = REPORT_DIR / f"HAQAK_{case['id']}.pdf"
    tmp = out.with_suffix(".tmp.pdf")
    w, h = A4
    doc = BaseDocTemplate(str(tmp), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                          bottomMargin=22 * mm, title=f"INSAF report {case['id']}", author="INSAF",
                          subject="Complaint preparation report")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame], onPage=builder._on_page)])
    doc.build(builder.story())
    _stamp_page_numbers(tmp, out, builder)
    tmp.unlink(missing_ok=True)
    annex = _append_evidence_annex(out, case)
    rep = verify_report(out, case)
    rep["verification"]["evidence_pages"] = annex
    return rep


def _append_evidence_annex(path: Path, case: dict) -> int:
    """Append the original page behind every auditor finding, with the proving lines highlighted.

    The highlight is a real PDF highlight annotation placed on the text found on that page (PyMuPDF
    search); scanned pages without a text layer are appended unmarked. Returns the pages added."""
    items = (case.get("audit") or {}).get("items") or []
    docs = {d["id"]: d for d in case.get("documents", [])}
    wanted: dict[tuple, list] = {}
    for it in items:
        for p in it["proof"]:
            if p.get("doc_id") in docs:
                wanted.setdefault((p["doc_id"], p.get("page") or 1), []).append((it["id"], p))
    if not wanted:
        return 0
    out = pymupdf.open(path)
    added = 0
    for (doc_id, page_no), proofs in wanted.items():
        d = docs[doc_id]
        try:
            src = pymupdf.open(d["path"])
            if not src.is_pdf:
                src = pymupdf.open("pdf", src.convert_to_pdf())
            if page_no > src.page_count:
                continue
            out.insert_pdf(src, from_page=page_no - 1, to_page=page_no - 1)
        except Exception:
            continue
        pg = out[-1]
        labels = sorted({i for i, _ in proofs})
        for _, p in proofs:
            for part in [x.strip() for x in (p.get("snippet") or "").split("|") if x.strip()][:4]:
                for r in pg.search_for(part)[:2]:
                    annot = pg.add_highlight_annot(r)
                    annot.set_colors(stroke=(1, 0.85, 0.2))
                    annot.update()
        band = pymupdf.Rect(0, 0, pg.rect.width, 22)
        pg.draw_rect(band, color=None, fill=(0.055, 0.106, 0.2))
        pg.insert_text((14, 15), f"INSAF evidence {', '.join(labels)}  -  {d['filename']}  -  p.{page_no}  -  case {case['id']}",
                       fontsize=8.5, color=(0.98, 0.96, 0.93))
        added += 1
    tmp = path.with_suffix(".annex.pdf")
    out.save(tmp, garbage=3, deflate=True)
    out.close()
    tmp.replace(path)
    return added


def _stamp_page_numbers(src: Path, dst: Path, builder: ReportBuilder) -> None:
    """Second pass: 'Page X of Y' needs the total page count."""
    doc = pymupdf.open(src)
    total = doc.page_count
    for i, page in enumerate(doc, 1):
        label = f"{builder.t('page')} {i} {builder.t('of')} {total}" if not builder.ar else f"Page {i} / {total}"
        r = page.rect
        page.insert_text((r.width - 20 * mm - 42, r.height - 4.5 * mm), label, fontsize=7.3,
                         color=(0.36, 0.4, 0.47))
    doc.save(dst, garbage=3, deflate=True)


def verify_report(path: Path, case: dict) -> dict:
    """Re-open the generated file to prove it is a valid, non-empty PDF for this case."""
    data = path.read_bytes()
    doc = pymupdf.open(path)
    text = "".join(p.get_text() for p in doc)
    checks = {
        "is_pdf": data[:5] == b"%PDF-",
        "pages": doc.page_count,
        "contains_case_id": case["id"] in text,
        "size_bytes": len(data),
    }
    checks["valid"] = checks["is_pdf"] and checks["pages"] >= 1 and checks["contains_case_id"]
    return {"path": str(path), "filename": path.name, "sha256": hashlib.sha256(data).hexdigest(),
            "generated_at": datetime.now().isoformat(timespec="seconds"), "verification": checks}
