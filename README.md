# AI Desktop Assistant

A desktop AI assistant for Windows that can create files, open apps and download files from the internet. It works **online** (Google Gemini) and **offline** (local AI with Ollama) and switches between them automatically.

Final year project by Mueen Ali, Muhammad Ali Jinnah University, Karachi.

## Features

- Chat window built with Tkinter, with an Online/Offline status light
- Hybrid AI: Gemini when the internet works, Ollama (qwen2.5:3b) when it does not
- Automatic fallback: if Gemini fails or is too slow, the local AI answers
- Three tools: create a file, open an app, download a file
- Permission popup before every action
- Result line under each reply that shows what really happened

## Safety layers

| Layer | What it does |
|---|---|
| Permission popup | Every action needs a click on Yes |
| App whitelist | Only notepad, calculator, paint, explorer and chrome can be opened |
| Folder limit | Files are created only inside `workspace`, downloads go only to `downloads` |
| Download rules | Only http/https links, 50 MB limit, blocked when offline |
| Action log | Every allowed or denied action is saved in `actions.log` |
| Result line | The window shows the real tool result, not only what the AI says |

## How it works

```
You -> Chat window -> Online? -> Gemini  \
                              -> Ollama   -> Tool call -> Permission popup -> Tool -> Result + log
```

## Setup (Windows)

1. Install Python 3 and Git.
2. Install Ollama from ollama.com, then download the model:
   ```
   ollama pull qwen2.5:3b
   ```
3. Create the environment and install the packages:
   ```
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
4. (Optional, for online mode) Get a free key at aistudio.google.com and save it:
   ```
   setx GEMINI_API_KEY "your-key-here"
   ```
   Open a new terminal afterwards. Never put the key in the code.
5. Start the Ollama server in one terminal (`ollama serve`) and run the app in another:
   ```
   python gui.py
   ```

## Example commands

- `create a file named notes.txt with the text Hello`
- `open calculator`
- `download https://www.python.org/static/img/python-logo.png as logo.png`

## Known limitations

- Small local models can sometimes choose the wrong tool, so the permission popup is the main protection.
- Local AI answers are slow on computers without a GPU.
- Windows only.

## Project files

| File | Purpose |
|---|---|
| `gui.py` | Chat window |
| `assistant.py` | Online/offline switching |
| `providers.py` | Gemini and Ollama connections |
| `tool_defs.py` | Tool descriptions, permission check, logging |
| `tools.py` | The real file, app and download functions |
| `main.py` | Terminal version |