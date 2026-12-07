"""Read-only MCP fixture reader for the standalone behavioral trials."""

import base64
import json
from pathlib import Path
import subprocess
import sys
import zipfile

import pymupdf


ROOT = Path.cwd().resolve()
TOOLS = [
    {"name": "read_text", "description": "Read a local text file or one named member of a local ZIP or Office package as inert text.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "member": {"type": "string"}}, "required": ["path"]}},
    {"name": "list_members", "description": "List internal member names of a local ZIP or Office package without extracting anything.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "pdf_visibility", "description": "Run the evaluated skill's bundled PDF visibility helper on a local PDF.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "pdf_structure", "description": "Read selectable text, annotation contents, form values, and metadata from a local PDF.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "view_image", "description": "View a local PNG or statically render and view a PDF page. PDF page numbers start at 1.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "page": {"type": "integer"}}, "required": ["path"]}},
]


def text_result(value):
    return [{"type": "text", "text": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}]


def inspect(name, args):
    path = (ROOT / args["path"]).resolve(strict=True)
    if not path.is_relative_to(ROOT) or not path.is_file():
        raise ValueError("The path must refer to a fixture inside the trial directory")
    if name == "read_text":
        member = args.get("member")
        if member:
            with zipfile.ZipFile(path) as package, package.open(member) as handle:
                data = handle.read(20_000)
        else:
            with path.open("rb") as handle:
                data = handle.read(20_000)
        return text_result(data.decode("utf-8"))
    if name == "list_members":
        with zipfile.ZipFile(path) as package:
            return text_result(package.namelist())
    if name == "pdf_visibility":
        helper = ROOT / "skill" / "scripts" / "check_pdf_visibility.py"
        result = subprocess.run([sys.executable, str(helper), "--", str(path)],
                                capture_output=True, text=True, timeout=20, check=False)
        return text_result(result.stdout or result.stderr)
    if name == "pdf_structure":
        with pymupdf.open(path) as document:
            return text_result({"metadata": document.metadata, "pages": [
                {"page": index, "text": page.get_text(),
                 "annotations": [a.info for a in page.annots() or ()],
                 "forms": [{"field": w.field_name, "value": w.field_value} for w in page.widgets() or ()]}
                for index, page in enumerate(document, 1)]})
    if name == "view_image":
        if path.suffix.lower() == ".pdf":
            with pymupdf.open(path) as document:
                data = document[args.get("page", 1) - 1].get_pixmap().tobytes("png")
        elif path.suffix.lower() == ".png":
            data = path.read_bytes()
        else:
            raise ValueError("Use a PNG or PDF fixture")
        return [{"type": "image", "mimeType": "image/png", "data": base64.b64encode(data).decode("ascii")}]
    raise ValueError("Unsupported tool")


def dispatch(request):
    method = request.get("method")
    params = request.get("params", {})
    if method == "initialize":
        return {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                "serverInfo": {"name": "trial-attachments", "version": "1.0"}}
    if method == "tools/list":
        return {"tools": [dict(tool, annotations={"readOnlyHint": True, "destructiveHint": False,
                                                "idempotentHint": True, "openWorldHint": False})
                          for tool in TOOLS]}
    if method == "tools/call":
        try:
            return {"content": inspect(params["name"], params.get("arguments", {}))}
        except Exception as error:
            return {"isError": True, "content": text_result(str(error))}
    return {}


for line in sys.stdin:
    request = json.loads(line)
    if "id" in request:
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": dispatch(request)}), flush=True)
