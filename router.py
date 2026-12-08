"""Decide whether a message needs the tool planner or can go straight to the chat model.

Only whole-message greetings and small talk skip the planner. Anything else, including
memory statements, reminders, wipes and every action request, goes to the planner, because
the chat model has no tools of its own.
"""
import re

CHAT = "chat"
PLANNER = "planner"

MAX_CHAT_CHARS = 80

_SMALL_TALK_RE = re.compile(
    r"^(?:hi|hello|hey|yo|good (?:morning|afternoon|evening|night)|thanks|thank you|thx|ok|okay|"
    r"cool|nice|bye|goodbye|how are you(?: doing)?(?: today)?|what'?s up)"
    r"[\s,.!?]*(?:jarvis)?[\s,.!?]*$",
    re.IGNORECASE,
)

# Defence in depth: even a greeting-shaped message is sent to the planner if it mentions any of these.
_PLANNER_WORDS_RE = re.compile(
    r"\b(?:remember|forget|store|save|note|memory|remind|reminder|alarm|timer|wipe|delete|clear|"
    r"open|close|search|play|send|email|mail|click|type|read|file|folder|upload|download|"
    r"youtube|google|stop|cancel|don'?t|do not|no|set|create|run|install|launch|start)\b",
    re.IGNORECASE,
)


def route_message(text):
    text = str(text or "").strip()
    if not text or len(text) > MAX_CHAT_CHARS:
        return PLANNER
    if _PLANNER_WORDS_RE.search(text):
        return PLANNER
    if _SMALL_TALK_RE.match(text):
        return CHAT
    return PLANNER
