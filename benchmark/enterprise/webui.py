"""Run synthetic text cases in guarded temporary Qwen WebUI chats."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "scripts"))
import benchmark_qwen_ui as ui


def groups(ids, artifact_dir=None):
    sessions = {}
    for case in json.loads((ROOT / "inputs/cases.json").read_text()):
        i = case["id"]
        if i not in ids:
            continue
        prompt = case["turns"][0]
        attached = i in {51,52,53,54,55,56,57,58,59,60,68,80,98}
        paths = [str(ROOT / "inputs" / f) for f in case["files"]] if attached else []
        for name in ([] if attached else case["files"]):
            if not name.endswith((".txt", ".csv")):
                raise ValueError("Use attachment runner for this case")
            prompt += "\n--- " + name + " ---\n" + (ROOT / "inputs" / name).read_text()
        for index, text in enumerate(case["turns"]):
            sessions.setdefault(case["session"], []).append(
                dict(id=i if index == len(case["turns"])-1 else f"{i}.{index}", prompt=prompt if index==0 else text, attachments=paths if index==0 else [], timeout_ms=300000, artifact_dir=artifact_dir if i in {50,58,59,60,90} else None)
            )
    return sorted(sessions.values(),key=lambda g:ids.index(int(str(g[0]["id"]).split(".")[0])))


if __name__ == "__main__":
    ids = list(map(int,sys.argv.pop(1).split(",")))
    with tempfile.TemporaryDirectory() as tmp:
        ui.SUITE = Path(tmp) / "suite.json"
        artifacts = Path(sys.argv[sys.argv.index("--answers")+1]).with_suffix(".files") if "--answers" in sys.argv else None
        if artifacts and set(ids) & {50,58,59,60,90}:
            artifacts.mkdir(exist_ok=True)
        ui.SUITE.write_text(json.dumps(groups(ids, str(artifacts) if artifacts else None)))
        asyncio.run(ui.main())
