from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from openai.types.realtime import (
    ConversationItem,
    ConversationItemCreateEvent,
    ConversationItemCreatedEvent,
    ConversationItemInputAudioTranscriptionCompletedEvent,
    ConversationItemInputAudioTranscriptionDeltaEvent,
    ConversationItemTruncateEvent,
    ConversationItemTruncatedEvent,
    ConversationItemRetrieveEvent,
)
from openai.types.realtime.conversation_item_input_audio_transcription_completed_event import (
    UsageTranscriptTextUsageDuration,
)

from api.openai_realtime.events import PartialTranscriptionEvent, TranscriptionCompletedEvent
from api.openai_realtime.handlers.base import RealtimeBaseHandler, _generate_id

if TYPE_CHECKING:
    from api.openai_realtime.service import ServerEvent

logger = logging.getLogger(__name__)


class ConversationItemRetrievedEvent(BaseModel):
    type: Literal["conversation.item.retrieved"]
    event_id: str
    item: ConversationItem


class ConversationHandler(RealtimeBaseHandler):
    """Owns conversation item injection and pipeline-to-protocol translation."""

    def handle_conversation_item_truncate(
        self, conn_id: str, event: ConversationItemTruncateEvent,
    ) -> list[ServerEvent]:
        """Acknowledge client-side audio truncation after an interrupted response."""
        return [ConversationItemTruncatedEvent(
            type="conversation.item.truncated",
            event_id=self._next_event_id(),
            item_id=event.item_id,
            content_index=event.content_index,
            audio_end_ms=event.audio_end_ms,
        )]

    def handle_conversation_item_retrieve(
        self, conn_id: str, event: ConversationItemRetrieveEvent,
    ) -> list[ServerEvent]:
        st = self._state(conn_id)
        item = st.conversation_items.get(event.item_id)
        if item is None:
            return [self.make_error(
                f"Conversation item not found: {event.item_id}",
                _type="conversation_item_not_found",
            )]
        return [ConversationItemRetrievedEvent.model_validate({
            "type": "conversation.item.retrieved",
            "event_id": self._next_event_id(),
            "item": item,
        })]

    def handle_conversation_item_create(
        self, conn_id: str, event: ConversationItemCreateEvent,
    ) -> list[ServerEvent]:
        """Inject a text message or function-call output into the LLM context.

        Items are added to the LLM chat context but do NOT trigger response
        generation on their own.  A subsequent ``response.create`` event is
        required to trigger the model.
        """
        events: list[ServerEvent] = []
        item = event.item

        if not self._append_item(conn_id, item):
            return []

        if item:
            st = self._state(conn_id)
            if not item.id:
                item.id = _generate_id("item")
            if item.id:
                st.conversation_items[item.id] = item.model_dump(exclude_none=True)
            events.append(
                ConversationItemCreatedEvent(
                    type="conversation.item.created",
                    event_id=self._next_event_id(),
                    previous_item_id=st.last_item_id,
                    item=item,
                )
            )
            st.last_item_id = item.id

        return events

    def _append_item(self, conn_id: str, item: ConversationItem) -> bool:
        """Add a conversation item directly to the connection's chat history.

        Returns ``True`` if the item was handled, ``False`` otherwise.
        """
        st = self._state(conn_id)

        if getattr(item, "type", None) == "message" and getattr(item, "content", None):
            role = getattr(item, "role", None)
            if not role or role not in ("user", "assistant"):
                logger.warning("Unsupported message role: %s", role)
                return False
            content_parts: list[dict] = []
            for part in item.content:
                if (part.type == "input_text" and part.text) or (part.type == "input_image" and part.image_url):
                    content_parts.append(part.model_dump(exclude_none=True))
                else:
                    logger.warning("Unsupported content part type: %s", part.type)
            if content_parts:
                st.runtime_config.chat.append({"role": role, "content": content_parts})
                logger.debug("Added message to chat (role=%s, %d parts)", role, len(content_parts))
                return True
            return False

        if getattr(item, "type", None) == "function_call_output" and getattr(item, "output", None) is not None:
            st.runtime_config.chat.append({
                "type": "function_call_output",
                "call_id": item.call_id,
                "output": item.output,
            })
            logger.debug("Added function_call_output to chat (call_id=%s)", item.call_id)
            return True

        logger.warning("Unsupported item type: %s", getattr(item, "type", None))
        return False

    # ── Pipeline event handlers ────────────────────

    def on_partial_transcription(self, conn_id: str, event: PartialTranscriptionEvent) -> list[ServerEvent]:
        """Handle partial_transcription: emit transcription delta event."""
        response = self._service.response
        return [ConversationItemInputAudioTranscriptionDeltaEvent(
            type="conversation.item.input_audio_transcription.delta",
            event_id=self._next_event_id(),
            content_index=response._next_content_index(conn_id),
            item_id=response._current_item_id(conn_id),
            delta=event.delta,
        )]

    def on_transcription_completed(self, conn_id: str, event: TranscriptionCompletedEvent) -> list[ServerEvent]:
        """Handle transcription_completed: accumulate duration and emit completed event."""
        response = self._service.response
        st = self._state(conn_id)
        st.response_usage.audio_duration_s += st.input_audio_duration_s
        item_id = response._current_item_id(conn_id)
        st.conversation_items[item_id] = {
            "id": item_id,
            "object": "realtime.item",
            "type": "message",
            "role": "user",
            "content": [{"type": "input_audio", "transcript": event.transcript}],
        }
        return [ConversationItemInputAudioTranscriptionCompletedEvent(
            type="conversation.item.input_audio_transcription.completed",
            event_id=self._next_event_id(),
            content_index=0,
            item_id=response._current_item_id(conn_id),
            transcript=event.transcript,
            usage=UsageTranscriptTextUsageDuration(
                seconds=st.input_audio_duration_s, type="duration",
            ),
        )]
