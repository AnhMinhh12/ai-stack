"""Keep verified Office results at the end of the final Open WebUI message."""
import json
import re


def collect(files, name, result):
    if name not in {"generate_report_file", "edit_office_file", "run_code", "analyze_attached_files"}:
        return
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except (ValueError, RecursionError):
            return
    if not isinstance(result, dict) or result.get("ok") is not True:
        return
    outputs = [result] if name in {"generate_report_file", "edit_office_file"} else result.get("outputs")
    if not isinstance(outputs, list):
        return
    for entry in outputs:
        if not isinstance(entry, dict) or entry.get("ok") is not True:
            continue
        url = str(entry.get("download_url", ""))
        filename = str(entry.get("filename", ""))
        if not re.fullmatch(r"/api/v1/files/[0-9a-f-]{36}/content", url):
            continue
        if not re.fullmatch(r"[\w .()-]+\.(?:pptx|xlsx|docx)", filename, re.I):
            continue
        files[url] = filename


def finalize(output, files, new_id):
    if not files:
        return
    parts = [part for item in output if item.get("type") == "message"
             for part in (item.get("content") or []) if isinstance(part, dict) and part.get("type") == "output_text"]
    if not parts:
        parts.append({"type": "output_text", "text": ""})
        output.append({"type": "message", "id": new_id("msg"), "status": "completed",
                       "role": "assistant", "content": parts})
    links = []
    for url, filename in files.items():
        for part in parts:
            part["text"] = re.sub(r"!?\[[^\]\n]*\]\(" + re.escape(url) + r"\)", "", part["text"])
        links.append(f"[Tải {filename}]({url})")
    parts[-1]["text"] = "\n\n".join(filter(None, [parts[-1]["text"].strip(), *links]))
