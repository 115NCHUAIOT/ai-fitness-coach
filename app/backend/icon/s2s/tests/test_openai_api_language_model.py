from pathlib import Path
from types import SimpleNamespace
import sys

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cancel_scope import CancelScope
from LLM.chat import Chat
from LLM.openai_api_language_model import OpenApiModelHandler
from pipeline_messages import EndOfResponse, LLMResponseChunk, Transcription


def _make_text_delta_event(text):
    return SimpleNamespace(type="response.output_text.delta", delta=text)


def _make_output_item_done_event(role="assistant", content="Hello.", item_type="message"):
    if item_type == "function_call":
        return SimpleNamespace(
            type="response.output_item.done",
            item=SimpleNamespace(
                type="function_call",
                model_dump=lambda: {"type": "function_call", "name": "test_fn"},
            ),
        )
    return SimpleNamespace(
        type="response.output_item.done",
        item=SimpleNamespace(
            type="message",
            role=role,
            content=content,
        ),
    )


def _make_handler(*, disable_thinking=False, stream=True, cancel_scope=None):
    handler = object.__new__(OpenApiModelHandler)
    handler.model_name = "test-model"
    handler.stream = stream
    handler.stream_batch_sentences = 1
    handler.gen_kwargs = {}
    handler.request_timeout_s = 20.0
    handler.request_timeout = 20.0
    handler.disable_thinking = disable_thinking
    handler._extra_body = (
        {"chat_template_kwargs": {"enable_thinking": False}}
        if disable_thinking
        else None
    )
    handler.user_role = "user"
    handler.chat = Chat(1)
    handler.cancel_scope = cancel_scope
    handler.tools = None
    handler.tools_choice = None
    return handler


def test_process_streams_text_from_response_events():
    handler = _make_handler()

    streamed_events = [
        _make_text_delta_event("Hello. "),
        _make_text_delta_event("How are you?"),
        _make_output_item_done_event(content="Hello. How are you?"),
    ]

    handler.client = SimpleNamespace(
        responses=SimpleNamespace(
            create=lambda **kwargs: iter(streamed_events),
        )
    )

    outputs = list(handler.process(Transcription(text="Hi")))

    assert len(outputs) == 3
    assert isinstance(outputs[0], LLMResponseChunk) and outputs[0].text == "Hello."
    assert isinstance(outputs[1], LLMResponseChunk) and outputs[1].text == "How are you?"
    assert isinstance(outputs[2], EndOfResponse)


def test_process_handles_cancellation():
    scope = CancelScope()
    handler = _make_handler(cancel_scope=scope)

    def fake_create(**kwargs):
        scope.cancel()
        return iter([_make_text_delta_event("Hello")])

    handler.client = SimpleNamespace(
        responses=SimpleNamespace(create=fake_create)
    )

    outputs = list(handler.process(Transcription(text="Hi")))

    assert len(outputs) == 1
    assert isinstance(outputs[0], EndOfResponse)


def test_process_read_timeout_ends_response_cleanly():
    handler = _make_handler()

    class TimeoutStream:
        def __iter__(self):
            raise httpx.ReadTimeout("timed out")

        def close(self):
            return None

    handler.client = SimpleNamespace(
        responses=SimpleNamespace(create=lambda **kwargs: TimeoutStream())
    )

    outputs = list(handler.process(Transcription(text="Hi")))

    assert len(outputs) == 2
    assert isinstance(outputs[0], LLMResponseChunk) and outputs[0].text == "Wow I'm a bit slow today, could you repeat that?"
    assert isinstance(outputs[1], EndOfResponse)


def test_disable_thinking_passes_extra_body():
    handler = _make_handler(disable_thinking=True)
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return iter([
            _make_text_delta_event("Ok"),
            _make_output_item_done_event(content="Ok"),
        ])

    handler.client = SimpleNamespace(
        responses=SimpleNamespace(create=fake_create)
    )

    list(handler.process(Transcription(text="Hi")))

    assert captured["extra_body"] == {
        "chat_template_kwargs": {"enable_thinking": False}
    }


def test_no_disable_thinking_omits_extra_body():
    handler = _make_handler(disable_thinking=False)
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return iter([
            _make_text_delta_event("Ok"),
            _make_output_item_done_event(content="Ok"),
        ])

    handler.client = SimpleNamespace(
        responses=SimpleNamespace(create=fake_create)
    )

    list(handler.process(Transcription(text="Hi")))

    assert captured.get("extra_body") is None


def test_second_turn_flattens_assistant_history_for_responses():
    handler = _make_handler(stream=False)
    captured = {}

    first_response = SimpleNamespace(
        usage=None,
        output=[
            SimpleNamespace(
                type="message",
                role="assistant",
                content=[SimpleNamespace(type="output_text", text="Hello.")],
            )
        ],
    )
    second_response = SimpleNamespace(usage=None, output=[])
    call_count = 0

    def fake_create(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return first_response
        captured.update(kwargs)
        return second_response

    handler.client = SimpleNamespace(
        responses=SimpleNamespace(create=fake_create)
    )

    list(handler.process(Transcription(text="Hi")))
    list(handler.process(Transcription(text="Again")))

    assistant_items = [
        item for item in captured["input"]
        if item.get("role") == "assistant"
    ]
    assert assistant_items == [
        {
            "type": "message",
            "role": "assistant",
            "content": [SimpleNamespace(type="output_text", text="Hello.")],
        }
    ]


def test_blockchain_status_is_stopped_before_model_or_speech_stream():
    handler = _make_handler()
    handler.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: (_ for _ in ()).throw(AssertionError('model called'))))
    for question in ('區塊鏈公開摘要目前有多少事件？', '我的資料上鏈了嗎？', 'What is the blockchain anchor status?'):
        outputs = list(handler.process(Transcription(text=question)))
        assert len(outputs) == 2
        assert '無法' in outputs[0].text
        assert isinstance(outputs[1], EndOfResponse)


def test_generic_sensor_question_still_reaches_model():
    handler = _make_handler()
    calls = []
    handler.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: calls.append(kwargs) or iter([])))
    list(handler.process(Transcription(text='感測器溫度是多少？')))
    assert len(calls) == 1


def test_realtime_status_request_never_starts_stream():
    from api.openai_realtime.runtime_config import RuntimeConfig
    from pipeline_messages import GenerateResponseRequest

    handler = _make_handler()
    handler.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: (_ for _ in ()).throw(AssertionError('model called'))))
    runtime = RuntimeConfig()
    runtime.chat.append({'role': 'user', 'content': [{'type': 'input_text', 'text': '區塊鏈公開摘要狀態？'}]})
    outputs = list(handler.process(GenerateResponseRequest(runtime_config=runtime)))
    assert len(outputs) == 2
    assert '無法' in outputs[0].text
    assert isinstance(outputs[1], EndOfResponse)


def test_status_uses_validated_provider_before_any_output_or_model_call():
    from datetime import datetime, timezone
    handler = _make_handler()
    calls = []
    handler.summary_provider = lambda: calls.append('lookup') or {
        'schemaVersion': 1, 'generatedAt': datetime.now(timezone.utc).isoformat(),
        'publicEvents': 3, 'latestAnchor': None, 'private': 'SECRET',
    }
    handler.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: (_ for _ in ()).throw(AssertionError('model called'))))
    outputs = list(handler.process(Transcription(text='我的資料上鏈了嗎？')))
    assert calls == ['lookup']
    assert outputs[0].text == '公開摘要顯示目前有 3 筆公開事件，沒有最新錨定紀錄。公開摘要無法確認個人資料是否上傳或上鏈。'
    assert 'SECRET' not in str(outputs)
    assert isinstance(outputs[-1], EndOfResponse)


def test_status_provider_failures_are_closed():
    from datetime import datetime, timedelta, timezone
    import pytest
    now = datetime.now(timezone.utc)
    valid = {'schemaVersion': 1, 'generatedAt': now.isoformat(), 'publicEvents': 0, 'latestAnchor': None}
    cases = [None, {}, {**valid, 'generatedAt': (now - timedelta(minutes=6)).isoformat()},
             {**valid, 'generatedAt': (now + timedelta(minutes=1)).isoformat()},
             {**valid, 'publicEvents': True}, {**valid, 'latestAnchor': {}},
             {**valid, 'schemaVersion': True}]
    for value in cases:
        handler = _make_handler()
        handler.summary_provider = lambda value=value: value
        handler.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: pytest.fail('model called')))
        outputs = list(handler.process(Transcription(text='區塊鏈摘要？')))
        assert '無法' in outputs[0].text
    handler.summary_provider = lambda: (_ for _ in ()).throw(RuntimeError('secret'))
    outputs = list(handler.process(Transcription(text='區塊鏈摘要？')))
    assert '無法' in outputs[0].text and 'secret' not in str(outputs)


def test_status_anchor_and_empty_summary():
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    handler = _make_handler()
    handler.client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: (_ for _ in ()).throw(AssertionError('model called'))))
    handler.summary_provider = lambda: {'schemaVersion': 1, 'generatedAt': now, 'publicEvents': 0, 'latestAnchor': {'chainId': 1, 'txHash': 'PRIVATE-TX', 'anchoredAt': now}}
    outputs = list(handler.process(Transcription(text='區塊鏈錨定狀態？')))
    assert '0 筆公開事件' in outputs[0].text and '有最新錨定紀錄' in outputs[0].text
    assert 'PRIVATE-TX' not in str(outputs)
