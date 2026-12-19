# INSAF (إنصاف) — formerly HAQAK. HAQAK · حقك — Financial Rights Agent

<div dir="rtl">


> **New — multi-agent upgrade:** 10 cooperating agents with a live Agents board, a Financial Auditor
> ("how much are you owed?"), a Bank's Advocate vs Defender debate scored by a Judge, a Privacy Guard,
> free AI providers (Gemini / Groq) with automatic fallback, and an MCP server.
> See [docs/MULTI_AGENT.md](docs/MULTI_AGENT.md).

## ملخص بالعربية

**«حقك»** وكيل ذكاء اصطناعي يساعد المستهلك في الأردن على **إعداد** ملف شكوى مالية ضد بنك أو جهة مالية. تصف مشكلتك بالعربية أو الإنجليزية وترفع وثائقك (كشف حساب، عقد، رد البنك، إيصال)، فيقوم الوكيل بما يلي:

1. يبني خطة خاصة بحالتك؛
2. يقرأ الوثائق (مع التعرّف الضوئي للمستندات الممسوحة)؛
3. يسترجع إرشادات البنك المركزي الأردني الرسمية ويقتبسها حرفياً مع مصدرها؛
4. يكشف الأدلة الموجودة والناقصة وغير المؤكدة، ويسألك فقط عمّا ينقص؛
5. يكتب مسودة الشكوى ثم **يتوقف إلزامياً لمراجعتك وموافقتك الصريحة**؛
6. بعد موافقتك فقط، يُنشئ تقرير PDF ويتحقق منه.

«حقك» **لا** يقدّم الشكوى نيابةً عنك، ولا يتواصل مع أي مؤسسة، ولا يدخل إلى حساباتك، ولا يقدّم استشارة قانونية.

**التشغيل السريع (ويندوز):** نزّل المشروع (Code ← Download ZIP) ثم فكّ الضغط ← انقر مرتين على `start.bat` ← يفتح المتصفح تلقائياً.
**للمحكّمين:** اضغط «جرّب الحالة التجريبية S01» واتبع الخطوات في قسم *For judges* أدناه.
**البيانات:** وثائق عامة رسمية من البنك المركزي الأردني + حالات ووثائق وهمية أعدّها الفريق. **لا توجد أي بيانات شخصية حقيقية.**

</div>

---

> From financial confusion to clarity. From scattered evidence to organised rights.
> RoboCraft 2.0.0 · Phase Two · Track: Finance & Microfinance.

## What HAQAK does

HAQAK helps consumers in Jordan **prepare** a complaint against a bank or another regulated financial provider.
You describe the problem in Arabic or English and upload your documents. The agent then:

1. plans its own steps for your case;
2. reads the documents with page numbers (PyMuPDF, with OCR for scans);
3. retrieves official Central Bank of Jordan (CBJ) guidance and quotes it verbatim with its source;
4. checks which evidence is present, missing or uncertain, and asks you only for what is missing;
5. drafts the complaint and **stops for your review and explicit approval** (the server enforces this);
6. after approval only, generates a verified bilingual PDF complaint-preparation report.

HAQAK **never** submits complaints, contacts institutions, accesses bank accounts, moves money or gives legal conclusions.

## Quick start (3 steps)

1. **Download ZIP.** On GitHub press **Code → Download ZIP**, then unzip it anywhere.
2. **Double-click `start.bat`** (Windows). On macOS / Linux, run `./start.sh` in a terminal.
3. **The browser opens** at <http://127.0.0.1:8000> by itself.

The first start creates a `.venv` folder and installs the pinned requirements (`requirements-lock.txt`). This takes a
few minutes and needs internet. Later starts take a few seconds. To stop HAQAK, close the black window or press Ctrl+C in it.

You need **Python 3.12 or newer** (tested with 3.14 on Windows 11). If it is missing, `start.bat` tells you and shows
the link: <https://www.python.org/downloads/>. During setup tick **"Add python.exe to PATH"**.

<details><summary>Manual install (any OS)</summary>

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements-lock.txt
python run.py            # options: --port 8080, --no-browser
```
</details>

## For judges: try S01 first (≈ 3 minutes)

S01 is a fictional case: a credit-card annual fee was charged twice, plus a late fee despite an on-time payment.
It loads 4 fictional documents, one of them a scanned receipt that needs OCR.

1. On the home page press **▶ Try sample case S01** (Arabic: «جرّب الحالة التجريبية S01»).
   The language switch (العربية / English) is in the top bar. Arabic is the default.
2. **Step 3: the agent works.** It starts by itself. You watch the plan and live progress: reading documents,
   searching CBJ guidance and checking evidence. It takes about 10–15 s (the very first run can take over a minute while OCR loads).
   Open **⚙ Technical details** to see the real plan, tool calls, timings and one *replan*.
3. **Step 4: the agent asks a question.** The desired outcome is missing on purpose (the planted gap), so the agent asks for it
   instead of inventing it. Type, for example, *"Refund of the duplicate JOD 45 fee and reversal of the JOD 15 late fee"*,
   or tick **I don't have this**. Then press **Send answers and continue**.
4. **Step 5: ⚖ HUMAN APPROVAL REQUIRED.** This is the human-in-the-loop point. The agent stops here:
   * review or edit the draft (**Save edits**), and check the tabs *Documents & facts*, *Evidence & gaps*, *Timeline* and *Official guidance*;
     click a fact to see it highlighted on the document page;
   * tick the **three confirmations**, then press **I approve — generate the report**.

   Nothing is generated before this. The server refuses a report without approval (HTTP 403), and it refuses an approval
   for a version you did not review (HTTP 409, content hash). Any later edit withdraws the approval.
5. **Step 6: report.** Press **Generate PDF report**, then **Download the PDF report**. The PDF is verified (pages and SHA-256)
   and keeps official sources, your statements and system interpretations labelled separately.

All 10 sample cases (S01–S10, English and Arabic) are under **My cases → More sample cases**.

## Try your own case

1. Press **Start** (top bar) or **Start a complaint file**.
2. Describe the problem in your own words: what happened, when, the amount and the institution. For example:
   * `البنك خصم مني 25 دينار رسوم صيانة حساب بدون ما يبلغني`
   * `Someone used my card online on 3 November 2026 for 89.990 JOD; I still have my card.`
3. Optionally add PDF / PNG / JPG documents (up to 8). There are ready fictional ones in `data/sample_docs/`.
4. Press **Start the agent** and follow the same steps 3 → 6.

Please **do not enter real personal financial data**: this is a competition prototype. Cases are stored only on your
machine (`storage/`). Bad inputs are rejected with a clear message: an empty description, a fake or corrupted PDF
(try `data/test_fixtures/`), or an unsupported file type.

## Data sources

* **Official open data:** public pages and publications of the **Central Bank of Jordan** (Financial Consumer Protection
  Report 2024, consumer FAQ, customer rights & responsibilities, complaint page, and others). They were snapshotted on
  14 Dec 2026 into `data/kb/sources/`, with URLs in `data/kb/sources_manifest.json`. They are quoted verbatim, never paraphrased as official text.
* **Team-made fictional data:** 10 scenarios (`data/scenarios/`) and 5 documents (`data/sample_docs/`). Every page is stamped
  *FICTIONAL DEMONSTRATION DATA*, with invented institutions (e.g. *Rawabi Demo Bank*) and masked card numbers.
* **No real personal data** is used anywhere. See `docs/DATA_SOURCE_STATEMENT.md`.

## What works / what is not done yet

**Works (tested):**
* The full journey in the browser and through the API: S01 → question → human approval → verified PDF.
* A server-side approval gate (403 without approval, 409 for a stale or wrong version).
* Arabic (RTL) and English UI, and bilingual errors.
* Input validation: empty text, fake PDFs, unsupported files.
* 75 automated tests pass offline: `python -m pytest -q`.
* The offline engine runs with no internet and no API key.

**Not done yet / limitations (honest):**
* **Claude mode is optional and has not been tested end-to-end.** No credentials were available, so every measured result
  uses the offline engine (keyword rules + bilingual templates). To try Claude, run `ant auth login` or set `ANTHROPIC_API_KEY`
  in `.env` (copy `.env.example`). If a Claude call fails, the agent falls back to offline mode and shows it.
* The offline classifier is keyword-based, so unusual wording can be misclassified. When unsure, it asks a scope question.
* OCR reads Latin script only, so **scanned Arabic** documents are not read. Arabic PDFs with a text layer work.
* The knowledge base is English-only and a snapshot. Some CBJ documents could not be fetched (see `docs/KNOWN_LIMITATIONS.md`).
* It runs locally only: it is not deployed and has no user accounts. It was tested on Windows 11; macOS and Linux are untested.
* The scenario evaluation is a self-test (see `docs/EVALUATION_REPORT.md`).

## Troubleshooting

| Problem | Fix |
|---|---|
| "Python 3.12 or newer was not found" | Install Python from <https://www.python.org/downloads/>, tick **Add python.exe to PATH**, then run `start.bat` again. |
| Windows SmartScreen warns about `start.bat` | Press **More info → Run anyway** (it only creates `.venv`, installs requirements and runs `run.py`). |
| `pip install` fails | Check your internet or proxy. Then delete the `.venv` folder and run `start.bat` again. Python 3.14 is the tested version. |
| Port 8000 is already in use | HAQAK may already be running: open <http://127.0.0.1:8000>. Or run `start.bat --port 8080`. |
| The browser did not open | Open <http://127.0.0.1:8000> yourself. |
| The first agent run is slow | The OCR model loads and antivirus scans the new libraries on the first run. Wait; later runs take ~10–15 s. |
| Arabic text looks wrong in the PDF | The fonts are bundled in `haqak/fonts/`. Make sure the folder was unzipped completely. |
| Start over with clean data | Stop the app and delete the `storage/` folder. |

## Tests and evaluation

```bash
python -m pytest -q                                  # 75 tests, offline, no paid API
python scripts/evaluate.py                           # scenarios S01–S10 -> docs/evaluation_results.json
python scripts/evaluate_holdout.py holdout_inputs    # unseen-style inputs
```

## Project structure

```
start.bat / start.sh   one-click start (venv + install + run)
run.py                 starts the web app (FastAPI + uvicorn) and opens the browser
haqak/api/             REST API + serves the web app
haqak/approval.py      human-approval gate (content hash, review edits, approve, gated report)
haqak/agent/           understanding, planning, executor, evidence pipeline, drafting, Claude client
haqak/tools/           extraction (PyMuPDF + RapidOCR), CBJ retrieval (TF-IDF), PDF report (ReportLab)
web/                   landing page + single-page app (vanilla JS, no build step)
data/                  CBJ source snapshots + fictional scenarios, documents and test fixtures
docs/                  architecture, data statement, limitations, evaluation, demo script
tests/                 75 automated tests
```

---

HAQAK is a complaint-preparation assistant. It is not a regulator, a bank or legal advice.
