from openai.types.realtime import ConversationItemCreateEvent, ConversationItemRetrieveEvent

from api.openai_realtime.events import AssistantTextEvent


def test_completed_function_calls_have_distinct_retrievable_items(service, conn_id):
    events = service.dispatch_pipeline_event(conn_id, AssistantTextEvent(
        text="Checking",
        tools=[
            {"call_id": "call_1", "name": "lookup", "arguments": {"query": "a"}},
            {"call_id": "call_2", "name": "lookup", "arguments": "{}"},
        ],
    ))
    arguments = [event for event in events if event.type == "response.function_call_arguments.done"]
    completed = [event for event in events if event.type == "response.output_item.done"]
    assert len(completed) == len(arguments) == 2
    assert len({event.item.id for event in completed}) == 2
    for args, done in zip(arguments, completed):
        item = done.item
        assert (done.response_id, done.output_index, item.id) == (args.response_id, args.output_index, args.item_id)
        assert (item.type, item.status, item.call_id, item.name, item.arguments) == (
            "function_call", "completed", args.call_id, args.name, args.arguments,
        )
        retrieved = service.handle_conversation_item_retrieve(
            conn_id, ConversationItemRetrieveEvent(type="conversation.item.retrieve", item_id=item.id),
        )[0]
        assert retrieved.item == item


def test_function_call_output_receives_id_and_follows_call(service, conn_id):
    events = service.dispatch_pipeline_event(conn_id, AssistantTextEvent(
        text="", tools=[{"call_id": "call_1", "name": "lookup", "arguments": "{}"}],
    ))
    call = next(event.item for event in events if event.type == "response.output_item.done")
    created = service.handle_conversation_item_create(conn_id, ConversationItemCreateEvent(
        type="conversation.item.create",
        item={"type": "function_call_output", "call_id": "call_1", "output": ""},
    ))[0]
    assert created.previous_item_id == call.id
    assert created.item.id and created.item.id != call.id
    assert service._state(conn_id).runtime_config.chat.to_list()[-1] == {
        "type": "function_call_output", "call_id": "call_1", "output": "",
    }
    retrieved = service.handle_conversation_item_retrieve(
        conn_id, ConversationItemRetrieveEvent(type="conversation.item.retrieve", item_id=created.item.id),
    )[0]
    assert retrieved.item == created.item
