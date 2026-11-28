import os

import tools
from providers import ask_gemini, ask_ollama


def ask(text):
    if tools.is_online() and os.getenv("GEMINI_API_KEY"):
        try:
            return "Online (Gemini)", ask_gemini(text)
        except Exception as e:
            print(f"Gemini failed ({e}). Switching to local AI...")
    return "Offline (Ollama)", ask_ollama(text)


print("AI Assistant ready. Type 'exit' to quit.")
while True:
    text = input("\nYou: ").strip()
    if text.lower() in ("exit", "quit"):
        break
    if not text:
        continue
    mode, reply = ask(text)
    print(f"[{mode}] Assistant: {reply}")