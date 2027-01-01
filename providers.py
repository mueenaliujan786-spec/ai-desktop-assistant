import os
import json
import inspect
import logging

import ollama
from google import genai
from google.genai import types

import settings
import tool_defs
from tools import BASE

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    filename=str(BASE / "assistant.log"),
)
log = logging.getLogger("providers")

MAX_STEPS = 5
MAX_RESULT_CHARS = 2000
MAX_HISTORY = 20
NOTE_CHARS = 500


class Cancelled(Exception):
    """Raised when the user presses Stop."""


def _check_cancel():
    if tool_defs.STOP_EVENT.is_set():
        raise Cancelled()


# ------------------------------------------------------------------
# Tool schema
# ------------------------------------------------------------------
TYPE_MAP = {str: "string", int: "integer", float: "number", bool: "boolean"}


def _build_schema():
    schema = []
    for fn in tool_defs.TOOLS:
        sig = inspect.signature(fn)
        props, required = {}, []
        for name, p in sig.parameters.items():
            props[name] = {
                "type": TYPE_MAP.get(p.annotation, "string"),
                "description": name.replace("_", " "),
            }
            if p.default is inspect.Parameter.empty:
                required.append(name)
        schema.append({
            "name": fn.__name__,
            "description": (fn.__doc__ or "").strip(),
            "parameters": {"type": "object", "properties": props, "required": required},
        })
    return schema


SCHEMA = _build_schema()
TOOL_MAP = {fn.__name__: fn for fn in tool_defs.TOOLS}
OLLAMA_TOOLS = [{"type": "function", "function": s} for s in SCHEMA]


def _gemini_tools():
    decls = []
    for s in SCHEMA:
        params = s["parameters"] if s["parameters"]["properties"] else None
        decls.append(types.FunctionDeclaration(
            name=s["name"], description=s["description"], parameters=params))
    return [types.Tool(function_declarations=decls)]


SYSTEM_PROMPT = """You are a helpful Windows desktop assistant with tools.
- File name or part of one -> search_files.
- Files by type ("all PDFs", "photos from last week") -> search_by_type (last week = days 7, last month = days 30).
- "open the first one" / "open it" -> open_file with a path from the earlier search result.
- "what is inside / summarize that file" -> read_file.
- "what is in this folder" -> list_folder.
- Open notepad, calculator, paint, explorer, chrome, edge -> open_app. Open a website -> open_url.
- Create a text file -> create_file. Download a link -> download_file. Delete a file -> delete_file.
- Time, date, RAM, disk space -> get_system_info.
- For normal conversation or questions, answer in plain text without tools.
- Never invent file paths. Only use paths from tool results.
- Lines starting with [Tool results] in history are for your reference only. Never print them.
Be brief."""


# ------------------------------------------------------------------
# Safe tool runner
# ------------------------------------------------------------------
def _coerce(value, annotation):
    t = TYPE_MAP.get(annotation, "string")
    if t == "boolean":
        return value if isinstance(value, bool) else str(value).lower() in ("true", "1", "yes")
    if t == "integer":
        return int(float(value))
    if t == "number":
        return float(value)
    return str(value)


def _run_tool(name, arguments):
    fn = TOOL_MAP.get(name)
    if fn is None:
        return f"Error: unknown tool '{name}'"
    try:
        if isinstance(arguments, str):
            arguments = json.loads(arguments or "{}")
        arguments = dict(arguments or {})
        params = inspect.signature(fn).parameters
        clean = {}
        for k, v in arguments.items():
            if k not in params:
                continue                      # small models invent argument names
            try:
                clean[k] = _coerce(v, params[k].annotation)
            except (ValueError, TypeError):
                continue                      # bad value: use the default
        log.info("Running %s %s", name, clean)
        return str(fn(**clean))[:MAX_RESULT_CHARS]
    except Exception as e:
        log.exception("Tool %s failed", name)
        return f"Error running {name}: {e}"


# ------------------------------------------------------------------
# History (list of {"role": "user"|"assistant", "content": str})
# ------------------------------------------------------------------
def _trim(history):
    while len(history) > MAX_HISTORY:
        history.pop(0)
    while history and history[0]["role"] != "user":
        history.pop(0)


def _save_turn(history, prompt, reply, tool_log):
    history.append({"role": "user", "content": prompt})
    content = reply
    if tool_log:
        notes = "\n".join(f"{n} -> {o[:NOTE_CHARS]}" for n, o in tool_log)
        content += f"\n[Tool results]\n{notes}"
    history.append({"role": "assistant", "content": content})
    _trim(history)


# ------------------------------------------------------------------
# Ollama (offline, streaming)
# ------------------------------------------------------------------
def _ollama_stream(messages, on_token, use_tools=True):
    kwargs = {"model": settings.get("ollama_model"), "messages": messages, "stream": True}
    if use_tools:
        kwargs["tools"] = OLLAMA_TOOLS
    text, calls = "", []
    for chunk in ollama.chat(**kwargs):
        _check_cancel()
        m = chunk.message
        if m.content:
            text += m.content
            if on_token:
                on_token(m.content)
        if m.tool_calls:
            calls.extend(m.tool_calls)
    return text, calls


def _ollama_round(messages, on_token):
    try:
        return _ollama_stream(messages, on_token, True)
    except ollama.ResponseError as e:
        log.warning("Model rejected tools (%s). Retrying without tools.", e)
        return _ollama_stream(messages, on_token, False)


def ask_ollama(prompt, history, on_token=None):
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + list(history)
    messages.append({"role": "user", "content": prompt})
    tool_log = []
    reply = "Stopped: too many tool steps."

    for _ in range(MAX_STEPS):
        _check_cancel()
        text, calls = _ollama_round(messages, on_token)
        entry = {"role": "assistant", "content": text}
        if calls:
            entry["tool_calls"] = calls
        messages.append(entry)

        if not calls:
            reply = text
            break

        for call in calls:
            _check_cancel()
            name = call.function.name
            out = _run_tool(name, call.function.arguments)
            tool_log.append((name, out))
            messages.append({"role": "tool", "tool_name": name, "content": out})

    _save_turn(history, prompt, reply, tool_log)
    return reply


# ------------------------------------------------------------------
# Gemini (online, streaming)
# ------------------------------------------------------------------
_client = None
_client_sig = None


def reset_client():
    global _client
    _client = None


def _get_client():
    global _client, _client_sig
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    timeout_ms = int(settings.get("gemini_timeout")) * 1000
    sig = (key, timeout_ms)
    if _client is None or sig != _client_sig:
        _client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=timeout_ms))
        _client_sig = sig
    return _client


def ask_gemini(prompt, history, on_token=None):
    client = _get_client()
    model = settings.get("gemini_model")
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=_gemini_tools(),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )

    contents = []
    for h in history:
        role = "user" if h["role"] == "user" else "model"
        contents.append(types.Content(role=role, parts=[types.Part(text=h["content"])]))
    contents.append(types.Content(role="user", parts=[types.Part(text=prompt)]))

    tool_log = []
    reply = "Stopped: too many tool steps."

    for _ in range(MAX_STEPS):
        _check_cancel()
        all_parts, calls, text = [], [], ""
        for chunk in client.models.generate_content_stream(
                model=model, contents=contents, config=config):
            _check_cancel()
            cands = chunk.candidates or []
            if not cands or not cands[0].content or not cands[0].content.parts:
                continue
            for part in cands[0].content.parts:
                all_parts.append(part)
                if part.function_call:
                    calls.append(part.function_call)
                elif part.text and not getattr(part, "thought", False):
                    text += part.text
                    if on_token:
                        on_token(part.text)

        if not calls:
            reply = text
            break

        contents.append(types.Content(role="model", parts=all_parts))
        result_parts = []
        for c in calls:
            _check_cancel()
            out = _run_tool(c.name, dict(c.args or {}))
            tool_log.append((c.name, out))
            result_parts.append(types.Part.from_function_response(
                name=c.name, response={"result": out}))
        contents.append(types.Content(role="user", parts=result_parts))

    _save_turn(history, prompt, reply, tool_log)
    return reply