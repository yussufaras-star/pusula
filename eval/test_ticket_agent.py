import pytest

from pusula import ticket_agent, tickets

OWNER = "temsilci@rexven.com"


@pytest.fixture
def store(monkeypatch):
    state = {"row": {"id": 7, "created_by": OWNER, "status": "yeni", "title": "Bakiye yok"}, "notes": [], "sent": []}

    def add_note(tid, *, email, name, staff, body, status=None, priority=None):
        state["notes"].append((email, name, staff, body, status))
        if status:
            state["row"]["status"] = status

    monkeypatch.setattr(tickets, "get_ticket", lambda tid: dict(state["row"]) if tid == 7 else None)
    monkeypatch.setattr(tickets, "add_note", add_note)
    monkeypatch.setattr(tickets, "notify", lambda t, event, to, **kw: state["sent"].append((event, to, kw)))
    return state


def test_stage_change_notifies_owner_as_agent(store):
    after = ticket_agent.act(7, status="inceleniyor", note="Bakıyorum.")
    assert after["status"] == "inceleniyor"
    assert store["notes"] == [(ticket_agent.AGENT_EMAIL, ticket_agent.AGENT_NAME, True, "Bakıyorum.", "inceleniyor")]
    assert store["sent"] == [("durum", OWNER, {"note": "Bakıyorum."})]


def test_reply_without_stage_is_yanit(store):
    ticket_agent.act(7, note="  Hangi sekmede?  ")
    assert store["sent"] == [("yanit", OWNER, {"by": ticket_agent.AGENT_NAME, "note": "Hangi sekmede?"})]
    assert store["row"]["status"] == "yeni"


def test_rejects_empty_and_unknown(store):
    with pytest.raises(ValueError):
        ticket_agent.act(7, note="   ")
    with pytest.raises(ValueError):
        ticket_agent.act(7, status="bitti")
    with pytest.raises(LookupError):
        ticket_agent.act(8, note="x")
    assert store["notes"] == [] and store["sent"] == []


def test_pending_sql_skips_agent_notes_and_closed_unseen():
    sql = ticket_agent.PENDING_SQL
    assert "n.author <> %s" in sql
    assert "s.ticket_id IS NULL AND t.status = ANY(%s)" in sql


def test_summary_goes_to_ticket_recipients(monkeypatch):
    monkeypatch.setenv("PUSULA_TICKET_CLIQ_USERS", "yonetici@rexven.com")
    sent = []
    monkeypatch.setattr(ticket_agent, "post_cliq", lambda text, to: sent.append((text, to)) or ["1"])
    assert ticket_agent.send_summary("  🧭 Destek turu\n✅ #7  ") == ["1"]
    assert sent == [("🧭 Destek turu\n✅ #7", "yonetici@rexven.com")]
