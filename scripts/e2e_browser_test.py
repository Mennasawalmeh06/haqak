"""Real-browser end-to-end test of HAQAK: clicks through every major button of the web app.

Optional tool (not needed to run HAQAK). Requires:  pip install playwright   and Microsoft Edge installed
(uses the installed Edge, no browser download). On machines without Edge, change channel="msedge" to
channel="chrome", or run `playwright install chromium` and remove the channel argument.

Usage:  1) start the app:  python run.py --no-browser
        2) python scripts/e2e_browser_test.py [output_folder]
Writes screenshots, the downloaded report and e2e_results.json to the output folder (default: e2e_output/).
Note: it creates cases in the running app's storage; use HAQAK_STORAGE_DIR for a throwaway store.
"""
import json, re, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = __import__("os").environ.get("HAQAK_E2E_URL", "http://127.0.0.1:8000")
ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "e2e_output"
OUT.mkdir(parents=True, exist_ok=True)
results, errors = [], []

def step(name, fn):
    t0 = time.time()
    try:
        info = fn()
        results.append({"step": name, "ok": True, "info": info, "s": round(time.time() - t0, 1)})
        print("PASS", name, info if info else "")
    except Exception as e:
        results.append({"step": name, "ok": False, "info": repr(e)[:300], "s": round(time.time() - t0, 1)})
        print("FAIL", name, repr(e)[:300])

def api(page, path):
    return page.evaluate(f"fetch('{path}').then(r=>r.json())")

def wait_status(page, cid, statuses, timeout=90, settle=1.5):
    t0 = time.time()
    while time.time() - t0 < timeout:
        c = api(page, f"/api/cases/{cid}")
        if c["status"] in statuses and not c["running"]:
            time.sleep(settle)   # make sure a resumed run did not just start
            c2 = api(page, f"/api/cases/{cid}")
            if c2["status"] in statuses and not c2["running"]:
                return c2
        time.sleep(0.5)
    raise TimeoutError(f"{cid} not in {statuses}")

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    ctx = b.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
    page.on("dialog", lambda d: d.accept())
    S = {}

    # ---------- landing
    def landing():
        page.goto(BASE + "/")
        assert "حقك" in page.inner_text("h1") or "الحيرة" in page.inner_text("h1")
        page.click("#langBtn"); assert "confusion" in page.inner_text("h1")
        page.click("#langBtn"); assert page.get_attribute("html", "dir") == "rtl"
        hrefs = page.eval_on_selector_all("a.btn", "els=>els.map(e=>e.getAttribute('href'))")
        assert "/app#/new" in hrefs and "/app#/dashboard" in hrefs
        page.screenshot(path=str(OUT / "e2e_01_landing.png"))
        return hrefs
    step("Landing page renders, language toggle works, CTAs link to app", landing)

    def cta():
        page.click("a.btn-gold >> nth=0"); page.wait_for_selector("#nar")
        return page.url
    step("Landing CTA 'Start a complaint file' opens the composer", cta)

    # ---------- dashboard (English for readability)
    def dash():
        page.goto(BASE + "/app#/dashboard"); page.wait_for_selector(".stat")
        page.click("#langBtn"); page.wait_for_selector("text=My cases")
        stats = api(page, "/api/stats")
        shown = page.eval_on_selector_all(".stat .v", "els=>els.map(e=>e.textContent)")
        assert shown[0] == str(stats["cases"]), (shown, stats)
        assert page.locator("[data-scen]").count() == 10
        sysbar = page.inner_text("#sys")
        page.screenshot(path=str(OUT / "e2e_02_dashboard_empty.png"))
        return {"stats": stats, "sys": sysbar}
    step("My cases shows real stats (match /api/stats) + 10 sample scenarios + engine status", dash)

    # ---------- S01 full flow through the UI
    def load_s01():
        page.goto(BASE + "/")
        page.click("#tryS01")   # landing page: "Try sample case S01" (route #/try/S01)
        page.wait_for_url(re.compile(r"#/case/HQ-"))
        page.wait_for_selector(".jstep.current")
        S["cid"] = page.url.split("/case/")[1]
        page.wait_for_selector("#sendAns", timeout=90000)
        page.screenshot(path=str(OUT / "e2e_03_clarification.png"), full_page=True)
        c = api(page, f"/api/cases/{S['cid']}")
        return {"cid": S["cid"], "status": c["status"], "questions": [q["id"] for q in c["questions"]],
                "events": len(c["events"]), "plan_steps": len(c["plan"])}
    step("'Try sample case S01' -> agent runs, pauses at step 4 with a clarification question", load_s01)

    def exec_panel():
        page.click("#tech > summary")   # the technical panel is collapsed by default
        n_steps = page.locator(".plan-step").count()
        n_log = page.locator(".log-item").count()
        page.locator(".log-item details summary").first.click()
        assert n_steps >= 10 and n_log >= 10
        assert page.locator(".origin:has-text('replan')").count() >= 1
        return {"plan_steps_shown": n_steps, "log_items": n_log}
    step("Agent execution panel shows real plan, replan step and expandable events", exec_panel)

    def answer():
        page.fill(".q textarea", "Refund of the duplicate JOD 45 annual fee and reversal of the JOD 15 late fee")
        page.click("#sendAns")
        c = wait_status(page, S["cid"], {"awaiting_approval"})
        page.wait_for_selector(".gate-card #approve", timeout=20000)
        assert "5" in page.inner_text(".jstep.current .b")
        return {"status": c["status"], "missing": c["evidence"]["counts"]["missing"]}
    step("Answer clarification -> agent resumes to step 5 'Human approval required'", answer)

    def evidence_tab():
        page.click("[data-tab='evidence']"); page.wait_for_selector("#pimg")
        page.wait_for_function("document.querySelector('#pimg').complete && document.querySelector('#pimg').naturalWidth>0")
        page.locator(".fact:has-text('Annual card fee')").first.click()
        page.wait_for_selector(".hl", timeout=10000)
        n_hl = page.locator(".hl").count()
        page.screenshot(path=str(OUT / "e2e_04_evidence_highlight.png"))
        return {"highlights": n_hl}
    step("Evidence Intelligence: page image loads, clicking a fact highlights it on the page", evidence_tab)

    def doc_tabs():
        names = []
        for i in range(page.locator("[data-doc]").count()):
            page.locator("[data-doc]").nth(i).click()
            page.wait_for_function("document.querySelector('#pimg') && document.querySelector('#pimg').complete && document.querySelector('#pimg').naturalWidth>0")
            names.append(page.locator(".doc-tab.on").inner_text())
        ocr = page.locator(".viewer-meta .chip:has-text('OCR')").count()
        return {"docs": names, "last_doc_ocr_badge": ocr}
    step("Switch between all 4 document tabs (incl. OCR-scanned receipt)", doc_tabs)

    def edit_fact():
        page.locator("[data-doc]").first.click(); page.wait_for_selector("[data-edit]")
        fid = page.locator("[data-edit]").first.get_attribute("data-edit")
        page.locator("[data-edit]").first.click()
        page.fill(f"[data-fact='{fid}'] input", "EDITED VALUE 01/03/2026")
        page.locator(f"[data-fact='{fid}'] .btn-primary").click()
        page.wait_for_selector("text=EDITED VALUE 01/03/2026")
        c = api(page, f"/api/cases/{S['cid']}")
        f = [x for x in c["facts"] if x["id"] == fid][0]
        assert f["edited"] and f["value"] == "EDITED VALUE 01/03/2026"
        return {"fact": fid}
    step("Edit a fact -> saved on server, marked edited", edit_fact)

    def toggle_fact():
        fid = page.locator("[data-toggle]").nth(1).get_attribute("data-toggle")
        page.locator(f"[data-toggle='{fid}']").click()
        page.wait_for_selector(f"[data-fact='{fid}'].excluded")
        page.locator(f"[data-toggle='{fid}']").click()
        page.wait_for_selector(f"[data-fact='{fid}']:not(.excluded)")
        return {"fact": fid}
    step("Exclude then re-include a fact", toggle_fact)

    def other_tabs():
        out = {}
        page.click("[data-tab='checklist']"); out["checklist_items"] = page.locator(".ck").count()
        out["official_basis_links"] = page.locator(".ck a[href^='https://www.cbj.gov.jo']").count()
        page.click("[data-tab='timeline']"); out["timeline_items"] = page.locator(".tl-item").count()
        page.click("[data-tab='refs']"); out["references"] = page.locator(".ref").count()
        out["ref_links"] = page.locator(".ref a[href^='https://www.cbj.gov.jo']").count()
        page.screenshot(path=str(OUT / "e2e_05_references.png"))
        assert all(v > 0 for v in out.values()), out
        return out
    step("Checklist, Timeline and Official guidance tabs render real data with CBJ links", other_tabs)

    def review_return():
        page.wait_for_selector("#approve")
        assert page.is_disabled("#approve")
        page.click("#ret")
        page.wait_for_selector("text=Returned for editing")
        page.fill("#dBody", page.input_value("#dBody") + "\n\nAdded by reviewer in E2E test.")
        page.click("#saveEd")
        c = wait_status(page, S["cid"], {"awaiting_approval"})
        assert "Added by reviewer" in c["draft"]["body"]
        return {"status": c["status"]}
    step("Review: approve disabled initially; Return for editing; edit draft; Save edits -> awaiting approval", review_return)

    def gate_direct():
        r = page.evaluate(f"fetch('/api/cases/{S['cid']}/report',{{method:'POST'}}).then(r=>r.status)")
        assert r == 403, r
        return {"direct_report_before_approval": r}
    step("Direct API call to generate report before approval is refused (403)", gate_direct)

    def approve():
        page.wait_for_selector("#approve")
        for i in range(3):
            page.locator(".ack").nth(i).check()
        assert page.is_enabled("#approve")
        page.screenshot(path=str(OUT / "e2e_06_approval.png"))
        page.click("#approve")
        page.wait_for_selector(".seal")
        c = api(page, f"/api/cases/{S['cid']}")
        assert c["status"] == "approved"
        return {"hash": c["approval"]["content_hash"][:16]}
    step("Tick 3 acknowledgements -> Approve -> approval seal with content hash", approve)

    def generate():
        page.click("#genRep")
        page.wait_for_selector("a[href$='report.pdf']", timeout=60000)
        c = api(page, f"/api/cases/{S['cid']}")
        with page.expect_download() as dl:
            page.evaluate("(()=>{const a=document.querySelector(\"a[href$='report.pdf']\");a.removeAttribute('target');a.setAttribute('download','');a.click();})()")
        path = OUT / "e2e_report_S01.pdf"; dl.value.save_as(str(path))
        data = path.read_bytes()
        assert data[:4] == b"%PDF"
        page.screenshot(path=str(OUT / "e2e_07_report_ready.png"))
        return {"status": c["status"], "pages": c["report"]["verification"]["pages"], "bytes": len(data)}
    step("Generate PDF report -> verified -> Download works", generate)

    def stats_after():
        page.click("#nav a[data-r='dashboard']"); page.wait_for_selector(".stat")
        s = api(page, "/api/stats")
        assert s["reports"] >= 1 and s["cases"] >= 1
        return s
    step("Dashboard stats update from real data after the run", stats_after)

    # ---------- new case with upload, and error handling
    def new_case_upload():
        page.click("#nav a[data-r='new']"); page.wait_for_selector("#nar")
        page.fill("#nar", "My bank charged me a JOD 15 late payment fee although I paid on time on 18/03/2026. I want the fee reversed.")
        page.set_input_files("#fileIn", str(ROOT / "data/sample_docs/01_card_statement_fictional.pdf"))
        page.wait_for_selector(".file-chip")
        page.click("#go")
        page.wait_for_url(re.compile(r"#/case/HQ-"))
        cid = page.url.split("/case/")[1]
        c = wait_status(page, cid, {"needs_input", "awaiting_approval"})
        S["cid2"] = cid
        return {"cid": cid, "status": c["status"], "docs": len(c["documents"]), "issue": c["understanding"]["issue_type"]}
    step("New case: type narrative + upload PDF -> agent runs", new_case_upload)

    def bad_upload():
        page.click("#nav a[data-r='new']"); page.wait_for_selector("#nar")
        page.fill("#nar", "Bank fee problem")
        page.set_input_files("#fileIn", str(ROOT / "data/test_fixtures/fake.pdf"))
        page.click("#go"); page.wait_for_selector("#err .alert-error")
        return page.inner_text("#err")
    step("Upload of a fake PDF is rejected with a clear message (no crash)", bad_upload)

    def empty_submit():
        page.goto(BASE + "/app#/dashboard"); page.reload(); page.goto(BASE + "/app#/new"); page.wait_for_selector("#nar")
        page.click("#go"); page.wait_for_selector("#err .alert-error")
        return page.inner_text("#err")
    step("Empty description is rejected with a clear message", empty_submit)

    def na_answer_and_add_docs_rerun():
        page.goto(BASE + f"/app#/case/{S['cid2']}"); page.wait_for_selector(".ws-head")
        c = api(page, f"/api/cases/{S['cid2']}")
        if c["status"] == "needs_input":
            for i in range(page.locator(".q .na").count()):
                page.locator(".q .na").nth(i).check()
            page.click("#sendAns")
            c = wait_status(page, S["cid2"], {"awaiting_approval"})
        page.set_input_files("#addDocs", str(ROOT / "data/sample_docs/02_card_terms_fictional.pdf"))
        page.wait_for_function(f"fetch('/api/cases/{S['cid2']}').then(r=>r.json()).then(c=>c.documents.length===2)")
        time.sleep(1)
        page.click("#rerun")
        c = wait_status(page, S["cid2"], {"needs_input", "awaiting_approval"})
        extracted = sum(1 for d in c["documents"] if d.get("extraction"))
        return {"status": c["status"], "docs": len(c["documents"]), "extracted": extracted}
    step("'I don't have this' answers; Add documents; Re-run agent re-processes both files", na_answer_and_add_docs_rerun)

    def arabic_case():
        page.click("#langBtn")  # back to Arabic
        page.goto(BASE + "/app#/new"); page.wait_for_selector("#nar")
        page.fill("#nar", "خصم مني البنك 25 دينار رسوم صيانة حساب بدون ما يبلغني، وأريد استرداد المبلغ")
        page.click("#go"); page.wait_for_url(re.compile(r"#/case/HQ-"))
        cid = page.url.split("/case/")[1]
        c = wait_status(page, cid, {"needs_input", "awaiting_approval"})
        page.wait_for_selector(".ws-head")
        page.screenshot(path=str(OUT / "e2e_08_arabic_case.png"), full_page=False)
        assert page.get_attribute("html", "dir") == "rtl"
        return {"cid": cid, "lang": c["language"], "issue": c["understanding"]["issue_type"], "status": c["status"]}
    step("Arabic free-text case in RTL UI", arabic_case)

    def out_of_scope():
        page.goto(BASE + "/app#/new"); page.wait_for_selector("#nar")
        page.fill("#nar", "hello can you help")
        page.click("#go"); page.wait_for_url(re.compile(r"#/case/HQ-"))
        cid = page.url.split("/case/")[1]
        c = wait_status(page, cid, {"needs_input"})
        assert [q["id"] for q in c["questions"]] == ["scope"]
        page.wait_for_selector("#sendAns")
        page.fill(".q textarea", "البنك أخذ مني عمولة 10 دنانير على سحب نقدي من حسابي")
        page.click("#sendAns")
        c = wait_status(page, cid, {"needs_input", "awaiting_approval"})
        S["cid3"] = cid
        return {"after_scope_answer": c["understanding"]["issue_type"], "status": c["status"]}
    step("Non-complaint input -> scope question -> answering it continues the agent", out_of_scope)

    def delete_case():
        page.goto(BASE + f"/app#/case/{S['cid3']}"); page.wait_for_selector("#opts")
        page.click("#opts > summary"); page.click("#del")   # delete lives in the collapsed Options menu; page.wait_for_function("location.hash==='#/dashboard'")
        r = page.evaluate(f"fetch('/api/cases/{S['cid3']}').then(r=>r.status)")
        assert r == 404
        return {"deleted": S["cid3"]}
    step("Delete case (with confirmation) -> removed (404)", delete_case)

    def all_scenarios_load():
        out = {}
        for sid in ["S02", "S04", "S09"]:
            cid = page.evaluate(f"fetch('/api/demo/scenarios/{sid}',{{method:'POST'}}).then(r=>r.json()).then(c=>c.id)")
            c = wait_status(page, cid, {"needs_input", "awaiting_approval"})
            out[sid] = c["status"]
        page.goto(BASE + "/app#/dashboard"); page.wait_for_selector(".case-row")
        page.screenshot(path=str(OUT / "e2e_09_dashboard_filled.png"))
        return out
    step("Other scenarios (Arabic S02, Arabic microfinance S04, blank-scan S09) run without errors", all_scenarios_load)

    b.close()

(OUT / "e2e_results.json").write_text(json.dumps({"results": results, "js_errors": errors}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"\n{sum(r['ok'] for r in results)}/{len(results)} steps passed; JS errors: {len(errors)}")
for e in errors[:20]:
    print("  ", e)
