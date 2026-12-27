"""What the agent knows of a pull request from the earlier times it was woken.

The log has one entry for each time and keeps all of it. What the model gets back leaves out whatever it can read again, such as
diffs, files and the output of commands. What it said, reported, withdrew and handed in stays, with how each of those ended.
"""

import base64
import binascii
import gzip
import json
import uuid

from core_ai.content import text_from_content
from core_ai.types import Message
from core_harness import bound_tool_result

KEPT = {"report", "finish", "spawn_agent", "message_agent"}
RESULT, SAID, MOST = 1500, 4000, 1_800_000


def pack(commit, messages):
    entry = dict(commit=commit, messages=[m.model_dump(exclude_none=True) for m in messages])
    return base64.b64encode(gzip.compress(json.dumps(entry, ensure_ascii=False).encode())).decode()


def unpack(blob):
    try:
        entry = json.loads(gzip.decompress(base64.b64decode(blob)))
        return dict(entry, messages=[Message.model_validate(m) for m in entry["messages"]])
    except (OSError, EOFError, binascii.Error, ValueError, KeyError, TypeError) as error:
        print("an entry of the log could not be read", type(error).__name__, flush=True)
        return None


def woken(entry, opening):
    try:
        data = json.loads(text_from_content(opening.content))
    except ValueError:
        data = {}
    told = dict(commit=entry.get("commit"), review=bool(data.get("review")), request=(data.get("ask") or {}).get("request"))
    return Message(role="user", content=json.dumps({"earlier": {k: v for k, v in told.items() if v}}, ensure_ascii=False))


def rest(entry):
    """One entry as the model gets it back."""
    opening, *messages = entry["messages"] or [Message(role="user", content="{}")]
    kept, calls = [woken(entry, opening)], set()
    for message in messages:
        if message.role == "tool":
            if message.tool_call_id in calls:
                kept.append(short(message, RESULT))
        elif message.role == "user":
            kept.append(short(message, SAID))
        else:
            wanted = [c for c in message.tool_calls or () if (c.get("function") or {}).get("name") in KEPT]
            calls.update(c["id"] for c in wanted)
            if wanted or text_from_content(message.content).strip():
                signed = {id: data for id, data in (message.tool_call_metadata or {}).items() if id in calls}
                kept.append(message.model_copy(update=dict(
                    tool_calls=wanted or None, tool_call_metadata=signed or None, provider_state=None)))
    return kept


def short(message, most):
    return message.model_copy(update=dict(content=bound_tool_result(text_from_content(message.content), max_chars=most)))


def size(messages):
    return sum(len(m.model_dump_json(exclude_none=True)) for m in messages)


def recall(entries, room):
    """The newest entries that fit. The last one always does."""
    kept = []
    for entry in reversed(entries):
        messages = rest(entry)
        if kept and room is not None and size(messages) > room:
            break
        kept.insert(0, messages)
        room = room and max(1, room - size(messages))
    return [message for messages in kept for message in messages]


class Memory:
    def __init__(self, name, log, save, commit, room=None):
        self.id = uuid.uuid5(uuid.NAMESPACE_URL, name).hex
        self.save, self.commit = save, commit
        self.history = recall([entry for entry in map(unpack, log) if entry], room)

    async def keep(self, messages):
        old = set(map(id, self.history))
        new = [m for m in messages if m.role != "system" and id(m) not in old]
        packed = pack(self.commit, new)
        if len(packed) > MOST:
            packed = pack(self.commit, new[:1] + rest(dict(commit=self.commit, messages=new))[1:])
        await self.save(packed)
