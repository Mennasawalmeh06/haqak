"""Generates the 5 FICTIONAL supporting documents used for demos and evaluation.

All names, institutions, reference numbers, dates and amounts are invented and every page
is stamped "FICTIONAL DEMONSTRATION DATA". Institutions carry the word "Demo" so they can
never be mistaken for a real bank.

Run:  python scripts/make_sample_docs.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from haqak.config import FONTS_DIR, SAMPLE_DOCS_DIR  # noqa: E402

CSS = """
@font-face {font-family: plex; src: url(IBMPlexSansArabic-Regular.ttf);}
@font-face {font-family: plex; font-weight: bold; src: url(IBMPlexSansArabic-Bold.ttf);}
* {font-family: plex; font-size: 10.5px; color: #1d2433;}
h1 {font-size: 17px; color: #12305a; margin: 0 0 4px 0;}
h2 {font-size: 12.5px; color: #12305a; margin: 14px 0 4px 0;}
.stamp {color: #b0302a; font-weight: bold; font-size: 9.5px; border: 1px solid #b0302a; padding: 3px;}
table {border-collapse: collapse; width: 100%;}
td, th {border: 1px solid #b8c0cc; padding: 4px; text-align: left;}
th {background-color: #e8edf4;}
.muted {color: #5b6475; font-size: 9px;}
.rtl {direction: rtl; text-align: right;}
"""

STAMP_EN = "FICTIONAL DEMONSTRATION DATA — not a real document, person, account or institution."
STAMP_AR = "بيانات تجريبية وهمية — ليست وثيقة أو شخصاً أو حساباً أو مؤسسة حقيقية."


def _page(doc: pymupdf.Document, html: str) -> pymupdf.Page:
    page = doc.new_page(width=595, height=842)
    arch = pymupdf.Archive(str(FONTS_DIR))
    body = f'<p class="stamp">{STAMP_EN}<br/>{STAMP_AR}</p>{html}'
    page.insert_htmlbox(pymupdf.Rect(42, 40, 553, 800), body, css=CSS, archive=arch)
    return page


def card_statement() -> pymupdf.Document:
    doc = pymupdf.open()
    _page(doc, """
<h1>Rawabi Demo Bank (fictional) — Credit Card Statement</h1>
<p class="rtl">بنك روابي التجريبي (وهمي) — كشف حساب بطاقة ائتمان</p>
<p>Cardholder: Demo Customer R. Saleh (fictional)<br/>
Card Number: XXXX-XXXX-XXXX-4417 &nbsp; Statement No: STM-2026-0331<br/>
Statement period: 01/03/2026 – 31/03/2026 &nbsp; Payment due date: 20/03/2026<br/>
Credit limit: JOD 2,000.000</p>
<h2>Transactions</h2>
<table>
<tr><th>Date</th><th>Description</th><th>Reference</th><th>Amount</th></tr>
<tr><td>02/03/2026</td><td>Annual card fee</td><td>TRX-2026-770001</td><td>JOD 45.000</td></tr>
<tr><td>05/03/2026</td><td>Annual card fee</td><td>TRX-2026-770214</td><td>JOD 45.000</td></tr>
<tr><td>09/03/2026</td><td>Grocery purchase — Demo Market</td><td>TRX-2026-771090</td><td>JOD 62.350</td></tr>
<tr><td>18/03/2026</td><td>Payment received — thank you</td><td>TRX-2026-778120</td><td>JOD -320.000</td></tr>
<tr><td>21/03/2026</td><td>Late payment fee</td><td>TRX-2026-779555</td><td>JOD 15.000</td></tr>
</table>
<h2>Summary</h2>
<p>Opening balance: JOD 410.000 &nbsp; Closing balance: JOD 257.350<br/>
Minimum payment due: JOD 25.000</p>
<p class="muted">For enquiries or complaints contact the Rawabi Demo Bank (fictional) complaints unit.
Keep this statement for your records.</p>
""")
    return doc


def card_terms() -> pymupdf.Document:
    doc = pymupdf.open()
    _page(doc, """
<h1>Rawabi Demo Bank (fictional) — Credit Card Terms and Conditions (extract)</h1>
<p>Agreement Reference: CON-2025-118802 &nbsp; Version date: 15/01/2025</p>
<h2>Fees</h2>
<p>Clause 7: An annual card fee of JOD 45.000 is charged once per card year on the card anniversary
date. The annual fee shall not be charged more than once in the same card year.</p>
<p>Clause 9: A late payment fee of JOD 15.000 applies only if the minimum payment is not received
by the payment due date shown on the statement.</p>
<p>Clause 11: Interest of 1.5% per month is charged on the outstanding balance after the due date.</p>
<h2>Complaints</h2>
<p>Clause 14: The cardholder may submit a complaint to the bank's complaints unit. The bank will
reply in writing and provide a complaint reference number.</p>
<p class="rtl">البند 7: تُستوفى رسوم سنوية للبطاقة بقيمة 45 دينار مرة واحدة في كل سنة بطاقة.</p>
""")
    return doc


def bank_response() -> pymupdf.Document:
    doc = pymupdf.open()
    _page(doc, """
<h1>Rawabi Demo Bank (fictional) — Complaints Unit</h1>
<p>Date: 09/04/2026<br/>To: Demo Customer R. Saleh (fictional)<br/>
Subject: Response to your complaint No. CMP-2026-00417 dated 25/03/2026</p>
<p>Dear Customer,</p>
<p>We have reviewed your complaint regarding fees on card number XXXX-XXXX-XXXX-4417.
We regret to inform you that the late payment fee of JOD 15.000 dated 21/03/2026 is
considered correct according to our records. Regarding the annual card fee, our team is still
reviewing the transaction history.</p>
<p>If you are not satisfied with this response you may contact us again quoting the complaint
reference number above.</p>
<p>Complaints Unit<br/>Rawabi Demo Bank (fictional)</p>
""")
    return doc


def scanned_receipt() -> pymupdf.Document:
    """Render a receipt to an image, then build a PDF that has NO text layer (simulates a scan)."""
    src = pymupdf.open()
    page = src.new_page(width=420, height=300)
    arch = pymupdf.Archive(str(FONTS_DIR))
    page.insert_htmlbox(pymupdf.Rect(20, 20, 400, 290), """
<p class="stamp">FICTIONAL DEMONSTRATION DATA</p>
<h1>Rawabi Demo Bank (fictional)</h1>
<p><b>Payment Receipt</b></p>
<p>Receipt No: RCP-2026-55810</p>
<p>Card Number: XXXX-XXXX-XXXX-4417</p>
<p>Payment date: 18/03/2026</p>
<p>Amount paid: JOD 320.000</p>
<p>Transaction Ref: TRX-2026-778120</p>
<p>Channel: Branch cash deposit</p>
""", css=CSS + "* {font-size: 13px;} h1 {font-size: 16px;}", archive=arch)
    pix = page.get_pixmap(dpi=110)
    out = pymupdf.open()
    img_page = out.new_page(width=420, height=300)
    img_page.insert_image(img_page.rect, stream=pix.tobytes("png"))
    return out


def microfinance_contract_ar() -> pymupdf.Document:
    doc = pymupdf.open()
    _page(doc, """
<div class="rtl">
<h1>شركة الزيتونة التجريبية للتمويل الأصغر (وهمية) — عقد تمويل</h1>
<p>رقم العقد: MF-2025-30917<br/>تاريخ العقد: 10 أيلول 2025<br/>
اسم العميلة: عميلة تجريبية س. ن. (وهمية)<br/>مبلغ التمويل: 1,500 دينار<br/>مدة التمويل: 24 شهراً</p>
<h2>الشروط</h2>
<p>البند 4: القسط الشهري 72 دينار يستحق في اليوم الخامس من كل شهر.</p>
<p>البند 6: سعر الفائدة متناقص بنسبة 9.5% سنوياً، ويتم إشعار العميلة بأي تعديل خطياً.</p>
<p>البند 8: في حال السداد المبكر لا تُستوفى أي عمولة سداد مبكر.</p>
<p>البند 10: غرامة التأخير 5 دينار عن كل قسط متأخر.</p>
</div>
<p>Contract No: MF-2025-30917 — Zaitouna Demo Microfinance (fictional). Arabic contract;
English line added for reference only.</p>
""")
    return doc


DOCS = {
    "01_card_statement_fictional.pdf": card_statement,
    "02_card_terms_fictional.pdf": card_terms,
    "03_bank_response_letter_fictional.pdf": bank_response,
    "04_scanned_payment_receipt_fictional.pdf": scanned_receipt,
    "05_microfinance_contract_ar_fictional.pdf": microfinance_contract_ar,
}


def test_fixtures() -> None:
    """Edge-case files used by tests and scenario S09 (not part of the 5 supporting documents)."""
    fx = SAMPLE_DOCS_DIR.parent / "test_fixtures"
    fx.mkdir(parents=True, exist_ok=True)
    # 1) a "scan" with no readable content: an almost-white image page
    src = pymupdf.open()
    pg = src.new_page(width=420, height=300)
    pg.draw_rect(pymupdf.Rect(30, 40, 390, 260), color=(0.93, 0.93, 0.93), fill=(0.97, 0.97, 0.97))
    pix = pg.get_pixmap(dpi=60)
    out = pymupdf.open()
    ip = out.new_page(width=420, height=300)
    ip.insert_image(ip.rect, stream=pix.tobytes("png"))
    out.save(fx / "blank_scan_fictional.pdf")
    # 2) a corrupted PDF: valid header, broken body
    (fx / "corrupted.pdf").write_bytes(b"%PDF-1.4\n%broken file for testing\n1 0 obj <<>>\ntrailer\n")
    # 3) a file that pretends to be a PDF but is text
    (fx / "fake.pdf").write_bytes(b"this is not a pdf")
    print("wrote test fixtures to", fx)


def main() -> None:
    SAMPLE_DOCS_DIR.mkdir(parents=True, exist_ok=True)
    test_fixtures()
    for name, fn in DOCS.items():
        doc = fn()
        doc.set_metadata({"title": name, "author": "HAQAK team — fictional demo data",
                          "subject": "FICTIONAL DEMONSTRATION DATA"})
        doc.save(SAMPLE_DOCS_DIR / name, garbage=3, deflate=True)
        print("wrote", SAMPLE_DOCS_DIR / name)


if __name__ == "__main__":
    main()
