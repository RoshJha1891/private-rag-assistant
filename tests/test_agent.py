import json
from types import SimpleNamespace

from backend.agent import AIAgent, safe_calculate


def test_safe_calculate_valid_expressions():
    assert safe_calculate("12.5 * 24") == "300"
    assert safe_calculate("(100 + 50) * 0.18") == "27"
    assert safe_calculate("10 / 4") == "2.5"
    assert safe_calculate("2 ** 5") == "32"
    assert safe_calculate("5 x 6") == "30"


def test_safe_calculate_blocks_unsafe_input():
    res = safe_calculate("__import__('os').system('echo hi')")
    assert res.startswith("Calculation Error:")

    res_attr = safe_calculate("(1).__class__")
    assert res_attr.startswith("Calculation Error:")


def test_agent_stream_openai_emits_status_sources_and_tokens(monkeypatch):
    agent = AIAgent()
    monkeypatch.setattr("backend.agent.PROVIDER", "openai")

    # Mock rag_engine.similarity_search to return a user-scoped match
    monkeypatch.setattr(
        "backend.agent.rag_engine.similarity_search",
        lambda query, k=3, user_id="local": [
            {"text": f"Hourly rate is $12.50 for {user_id}", "source": "pricing.txt", "page": 1, "score": 0.03}
        ],
    )

    # Simulate two OpenAI streaming turns:
    # Turn 1: calls document_search
    # Turn 2: streams final answer tokens
    turn_counter = {"count": 0}

    def fake_create(**kwargs):
        turn_counter["count"] += 1
        if turn_counter["count"] == 1:
            tc_delta = SimpleNamespace(
                index=0,
                id="call_1",
                function=SimpleNamespace(name="document_search", arguments='{"query": "hourly rate"}'),
            )
            return iter([
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=[tc_delta]))])
            ])
        return iter([
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="The rate ", tool_calls=None))]),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="is $12.50.", tool_calls=None))]),
        ])

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    monkeypatch.setattr("backend.agent.rag_engine.get_openai_client", lambda: fake_client)

    raw_events = list(agent.stream_execute("What is the hourly rate?", user_id="user-abc"))
    events = [json.loads(line.replace("data: ", "").strip()) for line in raw_events]

    types = [e["type"] for e in events]
    assert "status" in types
    assert "sources" in types
    assert "token" in types
    assert events[-1]["type"] == "done"

    full_text = "".join(e["content"] for e in events if e["type"] == "token")
    assert full_text == "The rate is $12.50."

    source_events = [e for e in events if e["type"] == "sources"]
    assert source_events[-1]["sources"][0]["source"] == "pricing.txt"
