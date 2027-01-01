import voice
import tools

print("Starting the speech engine, please wait...")
text, err = voice.listener.listen(on_ready=lambda: print(">>> SPEAK NOW: say 'open calculator' <<<"))
print("Heard:", text, "| error:", err, "| confidence:", voice.listener.last_confidence)
print("Hints from the engine:", voice.listener.heard_hints)

if text:
    t = text.lower().strip()
    if t.startswith("open "):
        print(tools.open_app(t[5:]))
    else:
        print("This test only handles 'open <app>' commands.")