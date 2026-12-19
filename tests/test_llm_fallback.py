"""If Claude fails, the agent falls back to the offline engine and says so in the event log."""
from conftest import wait
from haqak.agent import llm


def test_llm_error_falls_back_visibly(client, monkeypatch):
    monkeypatch.setitem(llm._status, "checked", True)
    monkeypatch.setitem(llm._status, "available", True)

    def boom(*a, **k):
        raise llm.LLMError("simulated outage")
    monkeypatch.setattr(llm, "json_call", boom)
    c = wait(client, client.post("/api/cases", data={"narrative": "My bank charged the annual card fee twice, JOD 45 each"}).json()["id"])
    assert any(e["type"] == "fallback" for e in c["events"])
    assert c["understanding"]["engine"] != "claude"
    assert c["status"] in ("needs_input", "awaiting_approval")


def test_concurrent_status_calls_wait_for_the_real_answer(monkeypatch):
    """Regression: the first check used to publish 'checked' before finishing, so a concurrent caller
    (e.g. /api/health during a slow first `import anthropic`) saw 'unavailable' with an empty reason."""
    import threading
    import time

    from haqak import config
    monkeypatch.setattr(config, "LLM_MODE", "auto")
    monkeypatch.setitem(llm._status, "checked", False)
    monkeypatch.setitem(llm._status, "reason", "")

    def slow_check():
        time.sleep(0.3)
        return False
    monkeypatch.setattr(llm, "_credentials_present", slow_check)
    monkeypatch.setattr(llm, "_provider_keys", lambda: {"gemini": False, "groq": False, "deepseek": False})
    reasons = []
    threads = [threading.Thread(target=lambda: reasons.append(llm.status()["reason"])) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert reasons == ["no AI credentials (set GEMINI_API_KEY, GROQ_API_KEY or ANTHROPIC_API_KEY)"] * 6
