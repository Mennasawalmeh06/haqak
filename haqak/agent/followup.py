"""Follow-up Agent: the work does not stop at the PDF.

After the user submits the approved complaint themselves, they tell INSAF the date (and the
reference number the institution gave them). The Follow-up Agent then:

  1. computes the response deadline from the official CBJ rule (FAQ Q8: the provider has up to
     30 days to respond before the complaint can be escalated to the CBJ);
  2. gives a calendar reminder (.ics) for that date;
  3. when the bank does not respond in time, or the user is not convinced by its reply, prepares
     the escalation letter to the CBJ's Financial Consumer Protection Department from the case
     (findings, amount owed, dates, reference), ready for the user to review and send.

Boundaries (same as the rest of INSAF): it never submits, never contacts the bank or the CBJ, and
it refuses an early "no response" escalation — the official 30-day window must have passed.
When the complaint already went to the CBJ, no deadline is invented: only an optional reminder
(labelled INSAF practice) is offered.
"""
from __future__ import annotations

from datetime import date, timedelta

from haqak import config, store
from haqak.agent.events import emit, message

WINDOW_DAYS = 30  # CBJ FAQ Q8: "up to 30 days"
FAQ_Q8 = "cbj_faq#68"


def _basis(case: dict) -> dict | None:
    ref = next((r for r in case.get("references") or [] if r["chunk_id"] == FAQ_Q8), None)
    if ref:
        return {k: ref.get(k) for k in ("chunk_id", "title", "title_ar", "locator", "url", "text")}
    b = (case.get("route") or {}).get("basis")
    return b if b and b.get("chunk_id") == FAQ_Q8 else None


def state(case: dict) -> dict | None:
    """The follow-up record with live fields (days left, whether escalation is allowed)."""
    f = case.get("followup")
    if not f:
        return None
    today = config.today()
    out = dict(f)
    if f.get("deadline"):
        dl = date.fromisoformat(f["deadline"])
        out["days_left"] = (dl - today).days
        out["deadline_passed"] = today > dl
    out["days_since"] = (today - date.fromisoformat(f["submitted_on"])).days
    return out


def start(case: dict, submitted_on: str, reference: str = "") -> dict:
    if case.get("status") != "report_ready":
        raise ValueError("report_not_ready")
    d = date.fromisoformat(submitted_on)
    if d > config.today():
        raise ValueError("future_date")
    to_cbj = (case.get("route") or {}).get("route") == "cbj"
    basis = None if to_cbj else _basis(case)
    f = {"submitted_on": d.isoformat(), "reference": reference.strip()[:60], "submitted_to": "cbj" if to_cbj else "provider",
         "deadline": None if to_cbj else (d + timedelta(days=WINDOW_DAYS)).isoformat(),
         "reminder": (d + timedelta(days=WINDOW_DAYS)).isoformat(),
         "deadline_basis": "official" if basis else ("haqak_practice" if to_cbj else "official_rule_not_in_case"),
         "basis": basis, "status": "waiting", "escalation": None, "logged_at": store.now()}
    case["followup"] = f
    if to_cbj:
        en = (f"Submission to the CBJ recorded ({d:%d/%m/%Y}). No official deadline is assumed; "
              f"a follow-up reminder is set for {f['reminder']} (INSAF practice).")
        ar = (f"سُجّل تقديم الشكوى للبنك المركزي ({d:%d/%m/%Y}). لا نفترض مهلة رسمية؛ "
              f"ضُبط تذكير متابعة بتاريخ {f['reminder']} (ممارسة إنصاف).")
    else:
        en = (f"Submission to the bank recorded ({d:%d/%m/%Y}). Under CBJ FAQ Q8 the bank has up to {WINDOW_DAYS} days: "
              f"deadline {f['deadline']}. I will prepare the CBJ escalation if needed.")
        ar = (f"سُجّل تقديم الشكوى للبنك ({d:%d/%m/%Y}). حسب الأسئلة الشائعة للبنك المركزي (س8) للبنك حتى {WINDOW_DAYS} يوماً: "
              f"الموعد {f['deadline']}. سأجهّز التصعيد للبنك المركزي إن لزم.")
    message(case, "followup", "orchestrator", en, ar, {"kind": "handoff", "deadline": f["deadline"]})
    store.save(case)
    return f


def escalate(case: dict, reason: str, provider_reply: str = "") -> dict:
    f = case.get("followup")
    if not f:
        raise ValueError("no_followup")
    if f["submitted_to"] == "cbj":
        raise ValueError("already_at_cbj")
    if reason not in ("no_response", "not_convinced"):
        raise ValueError("bad_reason")
    st = state(case)
    if reason == "no_response" and not st.get("deadline_passed"):
        message(case, "followup", "orchestrator",
                f"Escalation refused: the bank still has {st['days_left']} day(s) until {f['deadline']} (CBJ FAQ Q8).",
                f"رفضت التصعيد: ما زال أمام البنك {st['days_left']} يوماً حتى {f['deadline']} (س8 من أسئلة البنك المركزي).",
                {"kind": "verdict"}, status="warning")
        raise ValueError("deadline_not_passed")
    letter = escalation_letter(case, reason, provider_reply)
    f["escalation"] = {**letter, "reason": reason, "created_at": store.now()}
    f["status"] = "escalation_ready"
    message(case, "followup", "drafter",
            "The bank did not respond in time: drafting the CBJ escalation" if reason == "no_response"
            else "The customer is not convinced by the bank's reply: drafting the CBJ escalation",
            "لم يرد البنك خلال المهلة: أجهّز التصعيد للبنك المركزي" if reason == "no_response"
            else "العميل غير مقتنع برد البنك: أجهّز التصعيد للبنك المركزي", {"kind": "handoff"})
    emit(case, "tool_result", "CBJ escalation letter prepared — review it, then submit it yourself",
         "تم تجهيز رسالة التصعيد للبنك المركزي — راجعها ثم قدّمها بنفسك", {"tool": "prepare_escalation", "reason": reason},
         agent="drafter")
    store.save(case)
    return f["escalation"]


def escalation_letter(case: dict, reason: str, provider_reply: str = "") -> dict:
    """Deterministic letter built only from the case (never invents facts)."""
    f = case["followup"]
    ar = case.get("language") == "ar"
    a = case.get("audit") or {}
    inst = next((i["evidence"][0] for i in (case.get("evidence") or {}).get("items", [])
                 if i["id"] == "provider_identified" and i["status"] == "present" and i["evidence"]), None)
    inst = (inst or ("[اسم البنك]" if ar else "[bank name]")).split(" — ")[0]
    ref = f["reference"] or ("[الرقم المرجعي لدى البنك]" if ar else "[bank's complaint reference]")
    sub = date.fromisoformat(f["submitted_on"]).strftime("%d/%m/%Y")
    dl = date.fromisoformat(f["deadline"]).strftime("%d/%m/%Y") if f.get("deadline") else ""
    report = (case.get("report") or {}).get("filename", "")
    L = []
    if ar:
        subject = f"تصعيد شكوى ضد {inst} — المرجع {ref}"
        L += ["إلى: دائرة حماية المستهلك المالي — البنك المركزي الأردني", "", "تحية طيبة وبعد،",
              f"قدّمتُ بتاريخ {sub} شكوى إلى {inst} برقم مرجعي {ref}."]
        L.append(f"ولم أتلقَّ رداً خلال المهلة المحددة (حتى 30 يوماً) والتي انتهت بتاريخ {dl}." if reason == "no_response"
                 else "وقد تلقيت رداً من البنك، إلا أنني غير مقتنع به" + (f"، ومضمونه: {provider_reply.strip()}" if provider_reply.strip() else "") + ".")
        L.append("وعليه أتقدّم بتصعيد الشكوى إلى البنك المركزي استناداً إلى الأسئلة الشائعة للمستهلك المالي (س8).")
        if a.get("items"):
            L += ["", "ملخص البنود محل الاعتراض:"] + [f"• {i['title_ar']}: {i['calculation_ar']}" for i in a["items"]]
            L.append(f"إجمالي المبلغ المطالب به: {a['total_owed']} {a['currency']}.")
        L += ["", "المرفقات: الرقم المرجعي للشكوى لدى البنك" + ("، رد البنك" if reason == "not_convinced" else "")
              + (f"، ملف الشكوى ({report})" if report else "") + ".", "", "مقدّم الشكوى: [الاسم ووسيلة التواصل]"]
    else:
        subject = f"Escalation of a complaint against {inst} — reference {ref}"
        L += ["To: Financial Consumer Protection Department — Central Bank of Jordan", "", "Dear Sir/Madam,",
              f"On {sub} I submitted a complaint to {inst} (reference {ref})."]
        L.append(f"I received no response within the stipulated period (up to 30 days), which ended on {dl}." if reason == "no_response"
                 else "I received a reply from the bank but I am not convinced by it" + (f": {provider_reply.strip()}" if provider_reply.strip() else "") + ".")
        L.append("I am therefore escalating the complaint to the CBJ, as described in the CBJ Financial Consumer FAQ (Q8).")
        if a.get("items"):
            L += ["", "Summary of the disputed items:"] + [f"• {i['title_en']}: {i['calculation_en']}" for i in a["items"]]
            L.append(f"Total amount claimed: {a['total_owed']} {a['currency']}.")
        L += ["", "Attachments: the bank's complaint reference" + (", the bank's reply" if reason == "not_convinced" else "")
              + (f", the complaint file ({report})" if report else "") + ".", "", "Complainant: [name and contact details]"]
    return {"subject": subject, "body": "\n".join(L)}


def ics(case: dict) -> str:
    """A calendar reminder for the deadline (or the optional follow-up date)."""
    f = case["followup"]
    day = (f.get("deadline") or f["reminder"]).replace("-", "")
    ar = case.get("language") == "ar"
    summary = (f"إنصاف: موعد رد البنك على شكواك {f['reference']}" if f.get("deadline") else f"إنصاف: متابعة شكواك {f['reference']}") \
        if ar else (f"INSAF: bank response deadline {f['reference']}" if f.get("deadline") else f"INSAF: follow up on complaint {f['reference']}")
    desc = ("If the bank has not replied, open INSAF and prepare the CBJ escalation (case " + case["id"] + ")").replace(",", "\\,")
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//INSAF//Follow-up//EN", "CALSCALE:GREGORIAN", "BEGIN:VEVENT",
        f"UID:{case['id']}-followup@haqak", f"DTSTAMP:{date.today():%Y%m%d}T000000Z",
        f"DTSTART;VALUE=DATE:{day}", f"SUMMARY:{summary.strip()}", f"DESCRIPTION:{desc}",
        "BEGIN:VALARM", "TRIGGER:-P2D", "ACTION:DISPLAY", f"DESCRIPTION:{summary.strip()}", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR", ""])
