import os
import shutil
import subprocess
import zipfile
from pathlib import Path

TYPES = {
    ".txt": "Text (.txt)", ".docx": "Word (.docx)", ".pdf": "PDF (.pdf)",
    ".py": "Python (.py)", ".html": "HTML (.html)", ".md": "Markdown (.md)",
    ".json": "JSON (.json)", ".csv": "CSV (.csv)",
}
DEFAULT_TEXT = {
    ".json": "{}\n",
    ".html": "<!DOCTYPE html>\n<html>\n<head><meta charset=\"utf-8\"><title></title></head>\n<body>\n\n</body>\n</html>\n",
}


def _write_docx(path):
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body><w:p/></w:body></w:document>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)


def _pdf_bytes():
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]>>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def create(folder, name, ext):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    clean = "".join(c for c in name if c not in '<>:"/\\|?*').strip().rstrip(".") or "New file"
    if clean.lower().endswith(ext):
        clean = clean[:-len(ext)]
    path = folder / (clean + ext)
    n = 1
    while path.exists():
        path = folder / f"{clean}_{n}{ext}"
        n += 1
    if ext == ".docx":
        _write_docx(path)
    elif ext == ".pdf":
        path.write_bytes(_pdf_bytes())
    else:
        path.write_text(DEFAULT_TEXT.get(ext, ""), encoding="utf-8")
    return path


def open_with(path, how):
    path = str(path)
    if how == "notepad":
        subprocess.Popen(["notepad.exe", path])
    elif how == "vscode":
        code = shutil.which("code")
        if not code:
            guess = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe")
            code = guess if os.path.exists(guess) else None
        if not code:
            raise RuntimeError("VS Code was not found")
        subprocess.Popen(f'"{code}" "{path}"', shell=True)
    else:
        os.startfile(path)