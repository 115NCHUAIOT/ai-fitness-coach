from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone

import httpx
from nltk import sent_tokenize
from openai import OpenAI, Stream
from openai.types.responses import Response, ResponseStreamEvent

from baseHandler import BaseHandler
from cancel_scope import CancelScope
from LLM.chat import Chat
from LLM.utils import remove_unspeechable, resolve_auto_language
from LLM.voice_prompt import build_voice_system_prompt
from pipeline_messages import (
    EndOfResponse,
    GenerateResponseRequest,
    LLMResponseChunk,
    TokenUsage,
    Transcription,
)
from provider_config import provider_extra_body

logger = logging.getLogger(__name__)


_BLOCKCHAIN_SUBJECT = re.compile(r"區塊鏈|区块链|上鏈|上链|鏈上|链上|blockchain|on[- ]chain", re.I)
_STATUS_INTENT = re.compile(r"狀態|状态|摘要|事件|錨定|锚定|多少|是否|有沒有|有没有|了嗎|了吗|上鏈|上链|status|summary|events?|anchor|how many|confirmed|uploaded", re.I)
_UNAVAILABLE = "目前語音對話無法查證區塊鏈公開摘要或個人資料是否上鏈，請查看公開摘要畫面。"


_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$")


def _summary_time(value):
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        raise ValueError("invalid timestamp")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _public_summary_answer(provider):
    if provider is None:
        return _UNAVAILABLE
    try:
        data = provider()
        if not isinstance(data, dict) or type(data.get("schemaVersion")) is not int or data["schemaVersion"] != 1:
            return _UNAVAILABLE
        count = data.get("publicEvents")
        if type(count) is not int or not 0 <= count <= 9007199254740991 or "latestAnchor" not in data:
            return _UNAVAILABLE
        generated = _summary_time(data.get("generatedAt"))
        age = (datetime.now(timezone.utc) - generated).total_seconds()
        if not 0 <= age <= 300:
            return _UNAVAILABLE
        anchor = data["latestAnchor"]
        if anchor is not None:
            if not isinstance(anchor, dict) or type(anchor.get("chainId")) is not int or not 0 <= anchor["chainId"] <= 9007199254740991:
                return _UNAVAILABLE
            if not isinstance(anchor.get("txHash"), str) or not anchor["txHash"].strip() or _summary_time(anchor.get("anchoredAt")) > generated:
                return _UNAVAILABLE
        anchor_text = "有最新錨定紀錄" if anchor is not None else "沒有最新錨定紀錄"
        return f"公開摘要顯示目前有 {count} 筆公開事件，{anchor_text}。公開摘要無法確認個人資料是否上傳或上鏈。"
    except Exception:
        # Provider failures and malformed data must not leak their contents.
        return _UNAVAILABLE


def _last_user_text(chat):
    for item in reversed(chat.to_list()):
        if item.get("role") == "user":
            content = item.get("content", "")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(part.get("text", "") for part in content if isinstance(part, dict) and isinstance(part.get("text"), str))
            return ""
    return ""


def _blockchain_status_question(text):
    return bool(_BLOCKCHAIN_SUBJECT.search(text) and _STATUS_INTENT.search(text))


class OpenApiModelHandler(BaseHandler[Transcription | GenerateResponseRequest]):
    """
    Handles the language model part.
    """

    def setup(
        self,
        model_name="deepseek-chat",
        device="cuda",
        gen_kwargs={},
        base_url=None,
        api_key=None,
        stream=False,
        user_role="user",
        chat_size=1,
        init_chat_role="system",
        init_chat_prompt="You are a helpful AI assistant.",
        cancel_scope: CancelScope | None = None,
        disable_thinking=True,
        request_timeout_s=20.0,
        stream_batch_sentences=3,
        summary_provider=None,
    ):
        self.cancel_scope = cancel_scope
        self.summary_provider = summary_provider
        self.model_name = model_name
        self.stream = stream
        self.stream_batch_sentences = max(1, stream_batch_sentences)
        self.gen_kwargs = dict(gen_kwargs)
        self.request_timeout_s = float(request_timeout_s)
        self.request_timeout = httpx.Timeout(
            self.request_timeout_s,
            connect=min(10.0, self.request_timeout_s),
        )

        # TODO: chat is not used in the realtime pipeline, but still need to be kept for backward compatibility. Remove it in the future.
        self.chat = Chat(chat_size)
        if init_chat_role:
            if not init_chat_prompt:
                raise ValueError(
                    "An initial promt needs to be specified when setting init_chat_role."
                )
            full_prompt = build_voice_system_prompt(init_chat_prompt)
            self.chat.init_chat({"role": init_chat_role, "content": full_prompt})
        
        self.user_role = user_role
        self.client = OpenAI(api_key=api_key, base_url=base_url)
        self._extra_body = provider_extra_body(base_url, disable_thinking)
        self.warmup()

    def _prepare_chat_messages(self, chat: Chat) -> list[dict]:
        """Convert chat messages to OpenAI Responses API input format.

        Regular messages are wrapped with ``type: "message"``.
        Tool-related items (``function_call``, ``function_call_output``)
        are passed through as top-level input items per the Responses API spec.
        """
        result = []
        for msg in chat.to_list():
            if msg.get("type") in ("function_call", "function_call_output"):
                result.append(msg)
            else:
                result.append({"type": "message", "role": msg["role"], "content": msg["content"]})
        return result

    def warmup(self):
        logger.info(f"Warming up {self.__class__.__name__}")
        start = time.time()
        self.client.responses.create(
            model=self.model_name,
            input=[
                {"type": "message", "role": "system", "content": [{"type": "input_text", "text": "You are a helpful assistant"}]},
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Hello"}]},
            ],
            max_output_tokens=8,
            extra_body=self._extra_body,
            timeout=self.request_timeout,
        )
        end = time.time()
        logger.info(
            f"{self.__class__.__name__}:  warmed up! time: {(end - start):.3f} s"
        )
    def _apply_config(
        self,
        chat: Chat,
        instructions: str | None,
    ) -> None:
        if instructions:
            full_instructions = build_voice_system_prompt(instructions)
            chat.init_chat({"role": "system", "content": [{"type": "input_text", "text": full_instructions}]})

    def process(self, request: Transcription | GenerateResponseRequest):
        language_code = None
        runtime_config = None
        response = None
        req_tools = None
        req_tool_choice = None

        if isinstance(request, GenerateResponseRequest):
            req = request
            runtime_config = req.runtime_config
            response = req.response
            original_chat = runtime_config.chat
            active_chat = original_chat.copy()
            language_code = req.language_code
            instructions = response.instructions if response and response.instructions else runtime_config.session.instructions
            req_tools = response.tools if response and response.tools else runtime_config.session.tools
            req_tool_choice = response.tool_choice if response and response.tool_choice else runtime_config.session.tool_choice
            self._apply_config(active_chat, instructions)
            language_code, lang_name = resolve_auto_language(language_code)
            if lang_name:
                active_chat.append({"role": self.user_role, "content": [{"type": "input_text", "text": f"Please reply to my message in {lang_name}."}]})
        elif isinstance(request, Transcription):
            original_chat = self.chat
            active_chat = original_chat
            logger.debug("call api language model...")
            language_code = request.language_code
            prompt_text = request.text
            language_code, lang_name = resolve_auto_language(language_code)
            if lang_name:
                prompt_text = f"Please reply to my message in {lang_name}. " + prompt_text
            active_chat.append({"role": self.user_role, "content": [{"type": "input_text", "text": prompt_text}]})
        else:
            raise TypeError(f"Unexpected request type: {type(request)}")

        # Streaming can speak before a tool response; stop recognized status requests.
        user_text = request.text if isinstance(request, Transcription) else _last_user_text(original_chat)
        if _blockchain_status_question(user_text):
            answer = _public_summary_answer(getattr(self, "summary_provider", None))
            original_chat.append({"role": "assistant", "content": [{"type": "output_text", "text": answer}]})
            yield LLMResponseChunk(text=answer, language_code=language_code, runtime_config=runtime_config, response=response)
            yield EndOfResponse()
            return

        optional_kwargs = {}
        if req_tools is not None:
            optional_kwargs["tools"] = req_tools
        if req_tool_choice is not None:
            optional_kwargs["tool_choice"] = req_tool_choice

        # CancelScope.is_stale(gen) is checked when the stream iterator advances; a
        # blocked read inside httpx cannot be aborted by cancel_scope.cancel() from
        # the websocket router. Mitigations: request_timeout_s / ReadTimeout. A future
        # option is to run this API call in a child process and terminate() on session
        # end (IPC and lifecycle cost).
        gen = self.cancel_scope.generation if self.cancel_scope else None
        api_response: Response | Stream[ResponseStreamEvent] | None = None
        tools: list[dict[str, str]] = []
        clean_text = ""
        input_tokens = 0
        output_tokens = 0
        try:
            api_response = self.client.responses.create(
                model=self.model_name,
                input=self._prepare_chat_messages(active_chat),
                stream=self.stream,
                extra_body=self._extra_body,
                timeout=self.request_timeout,
                **optional_kwargs,
            )
            if self.stream:
                cancelled = False
                printable_text = ""
                sentence_batch: list[str] = []
                for event in api_response:
                    if gen is not None and self.cancel_scope.is_stale(gen):
                        logger.info("LLM generation cancelled (interruption)")
                        cancelled = True
                        break
                    if event.type == "response.output_text.delta":
                        new_text = remove_unspeechable(event.delta)
                        clean_text += new_text
                        printable_text += new_text
                        sentences = sent_tokenize(printable_text)
                        if len(sentences) > 1:
                            for s in sentences[:-1]:
                                sentence_batch.append(s)
                                if len(sentence_batch) >= self.stream_batch_sentences:
                                    yield LLMResponseChunk(text=" ".join(sentence_batch), language_code=language_code, runtime_config=runtime_config, response=response)
                                    sentence_batch = []
                            printable_text = sentences[-1]
                    elif event.type == "response.output_item.done":
                        if event.item.type == "function_call":
                            tools.append(event.item.model_dump())
                        elif event.item.type == "message":
                            original_chat.append({
                                "role": event.item.role,
                                "content": event.item.content,
                            })
                    elif event.type == "response.completed":
                        usage = getattr(event.response, "usage", None)
                        if usage:
                            input_tokens = usage.input_tokens or 0
                            output_tokens = usage.output_tokens or 0
                if not cancelled:
                    for tool in tools:
                        original_chat.append(tool)
                    if printable_text.strip():
                        sentence_batch.append(printable_text.strip())
                    remaining = " ".join(sentence_batch)
                    if remaining or tools:
                        logger.debug(f"Clean text: {clean_text}")
                        logger.info(f"Tools: {tools}")
                        yield LLMResponseChunk(text=remaining, language_code=language_code, tools=tools, runtime_config=runtime_config, response=response)
            else:
                if gen is not None and self.cancel_scope.is_stale(gen):
                    logger.info("LLM generation cancelled (interruption)")
                else:
                    usage = getattr(api_response, "usage", None)
                    if usage:
                        input_tokens = usage.input_tokens or 0
                        output_tokens = usage.output_tokens or 0
                    for message in api_response.output:
                        if message.type == "function_call":
                            tools.append(message.model_dump())
                        elif message.type == "message":
                            original_chat.append({
                                "role": message.role,
                                "content": message.content,
                            })
                            for chunk in message.content:
                                if chunk.type == "output_text":
                                    clean_text += remove_unspeechable(chunk.text)
                        else:
                            logger.warning(f"Not supported message type: {message.type}")
                    for tool in tools:
                        original_chat.append(tool)
                    logger.debug(f"Clean text: {clean_text}")
                    logger.info(f"Tools: {tools}")
                    if clean_text.strip() or tools:
                        yield LLMResponseChunk(text=clean_text.strip(), language_code=language_code, tools=tools, runtime_config=runtime_config, response=response)
        except httpx.ReadTimeout:
            logger.warning(
                "OpenAI API read timed out after %.1fs; ending the current response",
                self.request_timeout_s,
            )
            yield LLMResponseChunk(text="Wow I'm a bit slow today, could you repeat that?", runtime_config=runtime_config, response=response)
        finally:
            if api_response is not None and hasattr(api_response, "close"):
                try:
                    api_response.close()
                except Exception:
                    pass

        original_chat.strip_images()
        if input_tokens or output_tokens:
            yield TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens)
        yield EndOfResponse()

    def on_session_end(self):
        logger.debug("OpenAI API language model session state reset")
