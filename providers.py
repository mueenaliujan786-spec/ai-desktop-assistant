import ollama
from google import genai
from google.genai import types

from tool_defs import TOOLS, TOOL_MAP

OLLAMA_MODEL = "qwen2.5:3b"
GEMINI_MODEL = "gemini-3.5-flash-lite"

SYSTEM = (
    "You are a desktop assistant. You can create files, open apps and download "
    "files using the tools provided. Whenever the user asks for an action, you "
    "MUST call the matching tool. Never say that an action was done unless a tool "
    "returned a result. Only do exactly what the user asked. If the user asks for "
    "an app that is not allowed (the allowed apps are notepad, calculator, paint, "
    "explorer, chrome), do NOT open a different app instead. Just say it is not "
    "allowed. Reply briefly."
)

def ask_ollama(user_text):
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user_text},
    ]
    for _ in range(5):
        resp = ollama.chat(model=OLLAMA_MODEL, messages=messages, tools=TOOLS)
        msg = resp.message
        messages.append(msg)
        if not msg.tool_calls:
            return msg.content
        for call in msg.tool_calls:
            fn = TOOL_MAP.get(call.function.name)
            try:
                result = fn(**call.function.arguments) if fn else "Error: unknown tool"
            except Exception as e:
                result = f"Error: {e}"
            messages.append(
                {"role": "tool", "tool_name": call.function.name, "content": str(result)}
            )
    return "Stopped: too many steps"


def ask_gemini(user_text):
    client = genai.Client(http_options=types.HttpOptions(timeout=20000))
    resp = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=user_text,
        config=types.GenerateContentConfig(system_instruction=SYSTEM, tools=TOOLS),
    )
    return resp.text or ""