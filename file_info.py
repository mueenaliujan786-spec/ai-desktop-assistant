import os
import re
import time
import zipfile
from collections import Counter
from html import unescape
from pathlib import Path

KINDS = {
    ".txt": ("Text document", "Plain text"), ".md": ("Markdown document", "Plain text"),
    ".log": ("Log file", "Plain text"), ".csv": ("CSV table", "Data"),
    ".json": ("JSON data", "Data"), ".xml": ("XML data", "Data"),
    ".py": ("Python code", "Source code"), ".js": ("JavaScript code", "Source code"),
    ".html": ("Web page", "Source code"), ".css": ("Stylesheet", "Source code"),
    ".java": ("Java code", "Source code"), ".cpp": ("C++ code", "Source code"),
    ".c": ("C code", "Source code"), ".sql": ("SQL script", "Source code"),
    ".docx": ("Word document", "Document"), ".pdf": ("PDF document", "Document"),
    ".pptx": ("PowerPoint presentation", "Document"), ".xlsx": ("Excel spreadsheet", "Data"),
    ".png": ("PNG image", "Image"), ".jpg": ("JPEG image", "Image"),
    ".jpeg": ("JPEG image", "Image"), ".gif": ("GIF image", "Image"),
    ".mp4": ("MP4 video", "Video"), ".mkv": ("MKV video", "Video"),
    ".mp3": ("MP3 audio", "Audio"), ".wav": ("WAV audio", "Audio"),
    ".zip": ("ZIP archive", "Archive"), ".rar": ("RAR archive", "Archive"),
    ".exe": ("Windows program", "Program"),
}
TEXT_EXT = {e for e, (_, c) in KINDS.items() if c in ("Plain text", "Source code")} | {".csv", ".json", ".xml"}
STOP = set("the a an and or of to in is it that this for on with as are was be by at from not but have has had you your "
           "we our they their he she his her i me my can will would should could if then than so do does did".split())


def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def read_text(p, limit=30000):
    """Returns (text, note). text is None when the type cannot be read."""
    ext = p.suffix.lower()
    try:
        if ext in TEXT_EXT:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                return f.read(limit), ""
        if ext == ".docx":
            with zipfile.ZipFile(p) as z:
                xml = z.read("word/document.xml").decode("utf-8", "replace")
            xml = re.sub(r"</w:p>", "\n", xml)
            return unescape(re.sub(r"<[^>]+>", "", xml))[:limit], ""
        if ext == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                return None, "PDF text needs the package pypdf (pip install pypdf)."
            reader = PdfReader(str(p))
            out = []
            for page in reader.pages[:8]:
                out.append(page.extract_text() or "")
            return "\n".join(out)[:limit], ""
    except Exception as e:
        return None, f"Could not read the content: {e}"
    return None, "No text preview for this file type."


def summarize(text, count=3):
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.strip()) > 25]
    if not parts:
        return ""
    words = [w for w in re.findall(r"[a-zA-Z]{3,}", text.lower()) if w not in STOP]
    freq = Counter(words)
    scored = sorted(range(len(parts)), key=lambda i: -sum(freq.get(w, 0) for w in re.findall(r"[a-zA-Z]{3,}", parts[i].lower())) / (len(parts[i]) ** 0.5))
    keep = sorted(scored[:count])
    return " ".join(parts[i][:220] for i in keep)


def describe(path):
    p = Path(path)
    if not p.exists():
        return "File not found."
    if p.is_dir():
        try:
            n = len(os.listdir(p))
        except OSError:
            n = 0
        return f"Folder: {p.name}\nItems inside: {n}"
    ext = p.suffix.lower()
    kind, ctype = KINDS.get(ext, (f"{ext[1:].upper() or 'Unknown'} file", "Unknown"))
    st = p.stat()
    lines = [
        f"Name: {p.name}",
        f"Type: {kind}",
        f"Content type: {ctype}",
        f"Size: {human_size(st.st_size)}",
        "Modified: " + time.strftime("%d %b %Y, %H:%M", time.localtime(st.st_mtime)),
    ]
    text, note = read_text(p)
    if text is None:
        lines.append(note)
        return "\n".join(lines)
    if not text.strip():
        lines.append("Contents: the file is empty or has no readable text.")
        return "\n".join(lines)
    wc = len(re.findall(r"\w+", text))
    lines.append(f"Contents: about {wc} words, {len(text.splitlines())} lines (first part read)")
    if ctype == "Source code":
        names = re.findall(r"^\s*(?:def|class|function)\s+(\w+)", text, re.M)
        if names:
            lines.append("Defines: " + ", ".join(names[:10]))
    words = [w for w in re.findall(r"[a-zA-Z]{4,}", text.lower()) if w not in STOP]
    keys = [w for w, _ in Counter(words).most_common(6)]
    if keys:
        lines.append("Main topics: " + ", ".join(keys))
    if ctype != "Source code":
        s = summarize(text)
        if s:
            lines.append("Summary: " + s)
    return "\n".join(lines)