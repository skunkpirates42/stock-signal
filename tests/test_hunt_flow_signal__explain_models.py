"""LLM_MODEL and GROQ_MODEL may name another model than the default; "explain" must still work.

The fakes follow the providers' documented rules: thinking counts against max_tokens, and Groq
accepts reasoning_effort only for its reasoning models, with values that differ per family.
"""

import shlex
from types import SimpleNamespace

import anthropic
import openai
import pytest

import config
from dashboard.app import create_app
from db.logger import init_db, log_signal
from scripts import backfill_reasoning
from tests.test_hunt_flow_signal__skip_reason import candidate

THINKING_TOKENS = 700
ANSWER = "Four votes were bullish."


def thinking_model_answer(params):
    """A model that thinks by default, asked with `params`."""
    room = params["max_tokens"] - THINKING_TOKENS
    text, stop = (ANSWER, "end_turn") if room >= 100 else ("Four votes", "max_tokens")
    blocks = [SimpleNamespace(type="thinking", thinking="")]
    return SimpleNamespace(
        content=[*blocks, SimpleNamespace(type="text", text=text)], stop_reason=stop
    )


def use_anthropic(monkeypatch, answer):
    messages = SimpleNamespace(create=lambda **params: answer(params))
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_: SimpleNamespace(messages=messages))
    monkeypatch.setattr(config, "LLM_PROVIDER", "anthropic")
    monkeypatch.setattr(config, "LLM_MODEL", "claude-haiku-5-5")


def use_groq(monkeypatch, model, answer):
    chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **params: answer(params)))
    monkeypatch.setattr(openai, "OpenAI", lambda **_: SimpleNamespace(chat=chat))
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(config, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(config, "GROQ_MODEL", model)


def groq_answer(params, supported):
    effort = params.get("reasoning_effort")
    if effort is not None and effort not in supported:
        raise ValueError("400: reasoning_effort is not supported with this model")
    cut = "low" in supported and params["max_tokens"] < THINKING_TOKENS
    message = SimpleNamespace(content="Four votes" if cut else ANSWER)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="length" if cut else "stop")]
    )


@pytest.fixture
def journal(tmp_path):
    db = str(tmp_path / "live.db")
    init_db(db)
    signal = {**candidate("AAA", {}), "reasoning": "template text", "synthesis_source": "template"}
    log_signal(signal, "2026-06-10 14:00:00+00:00", db)
    return db


def explain(db):
    """The answer to the click, then what /signals shows after a reload."""
    client = create_app(db_path=db).test_client()
    answer = client.post("/api/signals/1/explain").get_json()
    return answer, client.get("/api/signals/search").get_json()["items"][0]


def test_model_that_thinks_first_still_explains_the_signal(journal, monkeypatch):
    use_anthropic(monkeypatch, thinking_model_answer)
    answer, saved = explain(journal)
    assert answer["reasoning"] == saved["reasoning"] == ANSWER
    assert saved["synthesis_source"] == "anthropic:claude-haiku-5-5"


@pytest.mark.parametrize(
    "stop_reason,text", [("max_tokens", "Four votes"), ("refusal", "Four votes"), ("end_turn", "")]
)
def test_unfinished_text_is_not_saved_as_the_explanation(journal, monkeypatch, stop_reason, text):
    # A saved explanation is final: the page offers no second try.
    cut = SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)], stop_reason=stop_reason
    )
    use_anthropic(monkeypatch, lambda params: cut)
    answer, saved = explain(journal)
    assert answer["synthesis_source"].startswith("template (fell back from anthropic")
    assert (saved["reasoning"], saved["synthesis_source"]) == ("template text", "template")


@pytest.mark.parametrize(
    "model,supported",
    [
        ("openai/gpt-oss-120b", ("low", "medium", "high")),
        ("llama-3.3-70b-versatile", ()),
    ],
)
def test_groq_models_of_other_families_explain_too(journal, monkeypatch, model, supported):
    use_groq(monkeypatch, model, lambda params: groq_answer(params, supported))
    answer, saved = explain(journal)
    assert answer["reasoning"] == saved["reasoning"] == ANSWER
    assert saved["synthesis_source"] == f"groq:{model}"


@pytest.mark.parametrize(
    "content,expected",
    [
        (f"<think>\nOkay, the user wants\n</think>\n\n{ANSWER}", ANSWER),
        ("<think>\nOkay, the user wants", "template text"),
    ],
)
def test_groq_scratchpad_is_not_saved_as_the_explanation(journal, monkeypatch, content, expected):
    message = SimpleNamespace(content=content)
    done = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")])
    use_groq(monkeypatch, "some/other-reasoning-model", lambda params: done)
    assert explain(journal)[1]["reasoning"] == expected


def test_groq_text_cut_at_the_limit_is_not_saved(journal, monkeypatch):
    message = SimpleNamespace(content="Four votes")
    cut = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="length")])
    use_groq(monkeypatch, "llama-3.3-70b-versatile", lambda params: cut)
    assert explain(journal)[1]["reasoning"] == "template text"


@pytest.mark.parametrize("refuses,expected", [(False, ANSWER), (True, "template text")])
def test_backfill_saves_only_finished_text(journal, monkeypatch, refuses, expected):
    sent = []

    def results(_):
        message = thinking_model_answer(sent[0]["params"])
        if refuses:
            message.stop_reason = "refusal"
        result = SimpleNamespace(type="succeeded", message=message)
        return [SimpleNamespace(custom_id=sent[0]["custom_id"], result=result)]

    def create(requests):
        sent.extend(requests)
        return SimpleNamespace(id="batch")

    batches = SimpleNamespace(
        create=create,
        retrieve=lambda _: SimpleNamespace(id="batch", processing_status="ended"),
        results=results,
    )
    client = SimpleNamespace(messages=SimpleNamespace(batches=batches))
    monkeypatch.setattr(anthropic, "Anthropic", lambda: client)
    argv = ["backfill", "--db", journal, "--provider", "anthropic", "--resynthesize-template"]
    monkeypatch.setattr("sys.argv", argv)
    backfill_reasoning.main()
    saved = create_app(db_path=journal).test_client().get("/api/signals/search").get_json()
    assert saved["items"][0]["reasoning"] == expected


@pytest.mark.parametrize("explained_meanwhile", [False, True])
def test_interrupted_backfill_collects_the_batch_it_already_paid_for(
    journal, monkeypatch, capsys, explained_meanwhile
):
    submitted = {}
    online = []

    def create(requests):
        submitted[f"msgbatch_{len(submitted)}"] = requests
        return SimpleNamespace(id=f"msgbatch_{len(submitted) - 1}")

    def retrieve(batch_id):
        if not online:
            raise ConnectionError("the computer went to sleep")
        return SimpleNamespace(id=batch_id, processing_status="ended")

    def results(batch_id):
        for request in submitted[batch_id]:
            message = thinking_model_answer(request["params"])
            message.model = "model-of-the-batch"
            result = SimpleNamespace(type="succeeded", message=message)
            yield SimpleNamespace(custom_id=request["custom_id"], result=result)

    batches = SimpleNamespace(create=create, retrieve=retrieve, results=results)
    client = SimpleNamespace(messages=SimpleNamespace(batches=batches))
    monkeypatch.setattr(anthropic, "Anthropic", lambda: client)
    argv = ["backfill", "--db", journal]
    monkeypatch.setattr("sys.argv", [*argv, "--provider", "anthropic", "--resynthesize-template"])
    with pytest.raises(ConnectionError):
        backfill_reasoning.main()
    command = capsys.readouterr().out.strip().splitlines()[-1]
    if explained_meanwhile:
        use_groq(monkeypatch, "qwen/any", lambda params: groq_answer(params, ("none",)))
        explain(journal)

    online.append(True)
    monkeypatch.setattr("sys.argv", shlex.split(command)[1:])
    backfill_reasoning.main()
    saved = create_app(db_path=journal).test_client().get("/api/signals/search").get_json()
    signal = saved["items"][0]
    assert signal["reasoning"] == ANSWER
    expected = "groq:qwen/any" if explained_meanwhile else "anthropic:model-of-the-batch"
    assert signal["synthesis_source"] == expected
    assert len(submitted) == 1
