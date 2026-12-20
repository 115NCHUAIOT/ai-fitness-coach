"""Incrementally separate a small expression vocabulary from spoken text."""

import asyncio

EXPRESSIONS = frozenset({'neutral', 'happy', 'sad', 'surprised'})


class ExpressionParser:
    def __init__(self):
        self.tag = None

    def feed(self, chunk):
        events = []
        text = ''
        for char in chunk:
            if self.tag is not None:
                if char == '>':
                    if self.tag.startswith('expression:'):
                        expression = self.tag[len('expression:'):]
                        if expression in EXPRESSIONS:
                            events.append(('expression', expression))
                    self.tag = None
                elif char == '<':
                    self.tag = ''
                elif len(self.tag) < 128:
                    self.tag += char
                continue
            if char == '<':
                if text:
                    events.append(('text', text))
                    text = ''
                self.tag = ''
            else:
                text += char
        if text:
            events.append(('text', text))
        return events

    def finish(self):
        self.tag = None
        return []


async def stream_segments(tokens, synthesize):
    sentences = asyncio.Queue(maxsize=16)
    output = asyncio.Queue()

    async def produce():
        parser = ExpressionParser()
        pending = ''
        expression = 'neutral'
        sentence_expression = expression
        total = segment = 0
        async for token in tokens:
            total += len(token)
            if total > 4000:
                raise ValueError('reply too long')
            for kind, value in parser.feed(token):
                if kind == 'expression':
                    expression = value
                    continue
                await output.put({'type': 'text', 'value': value})
                for char in value:
                    if not pending.strip():
                        sentence_expression = expression
                    pending += char
                    if char in '。！？.!?\n' or len(pending) >= 200:
                        if pending.strip():
                            await sentences.put((pending, sentence_expression, segment))
                            segment += 1
                        pending = ''
        parser.finish()
        if pending.strip():
            await sentences.put((pending, sentence_expression, segment))
        await sentences.put(None)

    async def speak():
        while True:
            item = await sentences.get()
            if item is None:
                break
            sentence, expression, segment = item
            audio = await synthesize(sentence)
            await output.put({'type': 'audio', 'value': audio, 'expression': expression, 'segment': segment})

    async def run():
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(produce())
                group.create_task(speak())
        except Exception as error:
            await output.put(error)
        finally:
            await output.put(None)

    task = asyncio.create_task(run())
    try:
        while True:
            event = await output.get()
            if event is None:
                break
            if isinstance(event, Exception):
                raise event
            yield event
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
