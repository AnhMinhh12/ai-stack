"""Exercise only fresh temporary chats in an already signed-in Open WebUI browser."""
import argparse
import asyncio
import json
import mimetypes
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright

MODEL = "qwen4-35b-a3b"
SUITE = Path(__file__).resolve().parents[1] / "docs/evidence/QWEN-UI-100/suite.json"

# Keep the guard local to the test tab. CDP route interception caused failed fetches
# with Chrome 159. Validate before sending, then verify the observed request too.
GUARD = r"""
(() => {
    if (window !== window.top) return;
    const send = window.fetch.bind(window);
    const normalize = s => s.normalize('NFC').replace(/[‘’]/g, "'").replace(/[“”]/g, '"')
        .trim().replace(/\s+/g, ' ');
    const reject = reason => {
        window.qaRejected = reason;
        throw Error(reason);
    };
    window.fetch = (url, init) => {
        const path = new URL(url.url || url, location.href).pathname;
        if ((init?.method || url.method || "GET").toUpperCase() === "POST") {
            if (path.includes("/chats/new")) reject("saved chat");
            if (path.endsWith("/chat/completions")) {
                const body = JSON.parse(init.body);
                const expected = window.qaExpected;
                if (!expected || !body.chat_id?.startsWith("temporary") ||
                    body.model !== expected.model || (expected.model === "qwen4-35b-a3b" && !body.features?.web_search)) reject("profile");
                const turns = body.messages.filter(m => m.role === "user");
                const raw = turns.at(-1)?.content;
                const text = expected.attachments && Array.isArray(raw)
                    ? raw.filter(x=>x.type==="text").map(x=>x.text).join(" ") : raw;
                if (expected.attachments && (body.files?.length || 0) +
                    (Array.isArray(raw) ? raw.filter(x=>x.type==="image_url").length : 0)
                    < expected.attachments) reject("attachment");
                if (turns.length !== expected.turn || typeof text !== "string" ||
                    normalize(text) !== expected.prompt) reject("history");
            }
        }
        return send(url, init);
    };
})();
"""

# Measure in the page, so the SSH round trip is not counted on every delta.
WATCH = """() => {
    const start = performance.now();
    const seen = new Set(
        [...document.querySelectorAll('.chat-assistant')]
            .map(el => el.closest('[id^="message-"]')?.id)
            .filter(Boolean)
    );
    let first = null, previous = null, timer = null, targetId = null;
    window.qaResult = null;
    const check = () => {
        const nodes = [...document.querySelectorAll('.chat-assistant')];
        let msg = null;
        if (targetId) {
            msg = document.getElementById(targetId)?.querySelector('.chat-assistant') || null;
        } else {
            for (let k = nodes.length - 1; k >= 0; k--) {
                const pid = nodes[k].closest('[id^="message-"]')?.id;
                if (pid && !seen.has(pid)) {
                    targetId = pid;
                    msg = nodes[k];
                    break;
                }
            }
        }
        if (!msg) return;
        const blocks = [...msg.querySelectorAll('.markdown-prose')].filter(
            x => !x.closest('details') && x.innerText.trim());
        if (!blocks.length) return;
        const now = (performance.now()-start)/1000;
        first ??= now;
        const parent = msg.closest('[id^="message-"]');
        if (!parent?.querySelector('button[id^="info-"], button#continue-response-button')) return;
        const answer = blocks.map(x=>x.innerText).join('\\n');
        if (previous === answer) return;
        previous = answer;
        clearTimeout(timer);
        const result = {
            first_s: +first.toFixed(2), total_s: +now.toFixed(2),
            answer,
            tables: blocks.reduce((n,x)=>n+x.querySelectorAll('table').length,0),
            lists: blocks.reduce((n,x)=>n+x.querySelectorAll('li').length,0),
            links: blocks.reduce((n,x)=>n+x.querySelectorAll('a[href^="http"]').length,0),
            details: msg.querySelectorAll('details').length,
            inline_buttons: blocks.reduce((n,x)=>n+x.querySelectorAll('button[id^="bits-"]').length,0)
        };
        timer = setTimeout(() => {
            observer.disconnect();
            window.qaResult = result;
        }, 1000);
    };
    const observer = new MutationObserver(check);
    observer.observe(document.body, {subtree:true,childList:true,characterData:true});
}"""


def normalized_prompt(text):
    """Allow typographic quotes and whitespace normalization by the editor."""
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFC", text).translate(str.maketrans("‘’“”", '\'\'""'))
    return " ".join(text.split())


class LoginRequired(Exception):
    pass


async def exercise(page, origin, group, batch, gate, output):
    sent = []
    arrived = False
    posted = asyncio.Event()
    rejected = []
    statuses = []
    file_modes = []

    def record_status(response):
        if response.request.method == "POST" and urlsplit(response.url).path.endswith("/chat/completions"):
            statuses.append(response.status)

    def observe(req):
        if req.method != "POST" or not urlsplit(req.url).path.endswith("/chat/completions"):
            return
        body = req.post_data_json
        messages = body.get("messages") or []
        file_modes.append([
            "inline_binary" if str(f.get("content", "")).startswith("data:application/") else f.get("type")
            for f in body.get("files") or [] if isinstance(f, dict)
        ])
        if (body.get("model") != MODEL or not str(body.get("chat_id")).startswith("temporary")
                or (MODEL == "qwen4-35b-a3b" and not (body.get("features") or {}).get("web_search"))):
            rejected.append("profile")
        content = messages[-1].get("content") if messages else None
        if case.get("attachments") and isinstance(content, list):
            content = " ".join(x.get("text","") for x in content if x.get("type") == "text")
        if (not messages or normalized_prompt(content) != normalized_prompt(case["prompt"])
                or sum(m.get("role") == "user" for m in messages) != len(sent) + 1):
            rejected.append("history")
        sent.append(len(messages))
        posted.set()

    case = group[0]
    try:
        if page.url == "about:blank" or not await page.locator("#new-chat-button").count():
            await page.goto(f"{origin}/?models={MODEL}&temporary-chat=true",
                            wait_until="domcontentloaded", timeout=45000)
        else:
            await page.evaluate('document.querySelector("#new-chat-button").click()')
            await page.wait_for_function("!document.querySelector('.user-message')", timeout=7000)
        await page.wait_for_function("location.pathname === '/auth' || !!document.querySelector('#chat-input[contenteditable=\"true\"]')",
                                     timeout=45000)
        if urlsplit(page.url).path == "/auth":
            raise LoginRequired()
        box = page.locator("#chat-input")
        await page.wait_for_timeout(700)
        page.on("request", observe)
        page.on("response", record_status)
        for i, case in enumerate(group):
            files = case.get("attachments", [])
            if files:
                # CDP browser is remote. Pass bytes rather than local server paths.
                await page.locator('input[type=file][multiple]').first.set_input_files([
                    {"name": Path(f).name, "mimeType": mimetypes.guess_type(f)[0] or "application/octet-stream",
                     "buffer": Path(f).read_bytes()} for f in files
                ])
                await page.wait_for_timeout(5000)
            await box.fill(case["prompt"], timeout=9000)
            if normalized_prompt(await box.inner_text()) != normalized_prompt(case["prompt"]):
                await page.evaluate("""text => {
                    const el = document.querySelector('#chat-input');
                    el.focus();
                    const dt = new DataTransfer();
                    dt.setData('text/plain', text);
                    el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
                }""", case["prompt"])
            await page.locator("#send-message-button").wait_for(state="attached", timeout=9000)
            if i == 0 and gate:
                arrived = True
                await asyncio.wait_for(gate.wait(), 120)
            posted.clear()
            await page.evaluate("e => {window.qaExpected = e; window.qaRejected = null}",
                                dict(model=MODEL, prompt=normalized_prompt(case["prompt"]), turn=i+1, attachments=len(files)))
            await page.evaluate(WATCH)
            await page.evaluate('document.querySelector("#send-message-button").click()')
            try:
                await asyncio.wait_for(posted.wait(), 20)
            except asyncio.TimeoutError:
                reason = await page.evaluate("window.qaRejected")
                if reason:
                    rejected.append(reason)
                raise
            if rejected:
                raise ValueError("unexpected chat request")
            await page.wait_for_function("!!window.qaResult", polling=250, timeout=case.get("timeout_ms", 120000))
            result = await page.evaluate("window.qaResult")
            if len(sent) != i + 1 or (i and sent[-1] < 3):
                raise ValueError("unexpected request sequence")
            answer = result.pop("answer")
            status = statuses[i] if len(statuses) > i else 0
            if not 200 <= status < 300 or re.match(r"(?i)^(failed to fetch|unexpected token|internal server error)", answer):
                output(dict(id=case["id"], error="TransportError", status=status), "")
                return
            missing = [s for s in case.get("expect_contains", [])
                       if s.casefold() not in answer.casefold()
                       and not (s == "|" and result["tables"])
                       and not (s == "-" and result.get("lists"))]
            cjk = bool(re.search(r"[\u4e00-\u9fff\u0400-\u04ff]", answer)) and not case.get("allow_cjk")
            row = dict(id=case["id"], batch=batch, status=status, messages=sent[-1], chars=len(answer),
                       within_target=result["total_s"] <= case["max_s"] if "max_s" in case else None,
                       missing=missing, unexpected_cjk=cjk, **result)
            if files:
                row["file_modes"] = file_modes[-1]
            if case.get("artifact_dir"):
                # Fetch only same-origin generated test files from this assistant turn.
                import base64
                links = await page.locator(".chat-assistant").last.locator("a[href]").evaluate_all(
                    r"""nodes => nodes.map(n=>n.href).filter(h=>{
                        const u=new URL(h);
                        return u.origin===location.origin && /^\/api\/v1\/files\/[a-f0-9-]+\/content$/.test(u.pathname);
                    })"""
                )
                row["artifacts"] = 0
                for link in dict.fromkeys(links):
                    blob = await page.evaluate("""async href => {
                        const response = await fetch(href,{redirect:"error"});
                        if (!response.ok) return null;
                        const file = await response.blob();
                        if(file.size>12582912) return null;
                        return await new Promise(resolve=>{
                            const reader=new FileReader();
                            reader.onload=()=>resolve(reader.result.split(",")[1]);
                            reader.readAsDataURL(file);
                        })
                    }""",link)
                    if blob:
                        target = Path(case["artifact_dir"]) / f"{int(case['id'])}-{row['artifacts']}.bin"
                        target.write_bytes(base64.b64decode(blob))
                        row["artifacts"] += 1
            output(row, answer)
    except Exception as exc:
        if gate and not arrived:
            await gate.abort()
        output(dict(id=case["id"], batch=batch, line=exc.__traceback__.tb_lineno, error=type(exc).__name__, sent=len(sent), rejected=rejected), "")
        raise
    finally:
        page.remove_listener("request", observe)
        page.remove_listener("response", record_status)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cdp", default="http://127.0.0.1:19224")
    parser.add_argument("--host", default="192.168.31.10")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--groups", help="Comma-separated zero-based conversation indices")
    parser.add_argument("--batch", action="store_true")
    parser.add_argument("--answers", type=Path, help="Local review file for synthetic answers only")
    args = parser.parse_args()
    groups = json.loads(SUITE.read_text())
    if args.groups:
        groups = [groups[int(i)] for i in args.groups.split(",")]
    if not 1 <= args.workers <= 10 or (args.batch and len(groups) > args.workers):
        parser.error("Use 1–10 workers and at most one group per worker for synchronized batches")
    def output(row, answer):
        if row.get("error") == "TransportError":
            failed.append(row["id"])
        if args.answers and answer:
            with args.answers.open("a") as stream:
                print(json.dumps(dict(id=row["id"], answer=answer), ensure_ascii=False), file=stream)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.connect_over_cdp(args.cdp)
        ref = next(p for c in browser.contexts for p in c.pages if urlsplit(p.url).hostname == args.host)
        origin = await ref.evaluate("location.origin")
        gate = asyncio.Barrier(len(groups)) if args.batch else None
        queue = iter(groups)
        stop = asyncio.Event()
        ready = asyncio.Lock()

        failed = []

        async def worker():
            page = None
            try:
                for group in queue:
                    if stop.is_set():
                        break
                    if page is None:
                        async with ready:
                            if stop.is_set():
                                break
                            page = await ref.context.new_page()
                            await asyncio.sleep(7)
                            await page.add_init_script(GUARD)
                    try:
                        await exercise(page, origin, group, len(groups) if gate else 0, gate, output)
                    except (BrowserTimeout, asyncio.TimeoutError):
                        failed.append(group[0]["id"])
                        if gate:
                            stop.set()
                            raise
                        await page.close()
                        page = None
                        continue
                    except Exception:
                        stop.set()
                        raise
            finally:
                if page:
                    await page.close()

        results = await asyncio.gather(*(worker() for _ in range(args.workers)), return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                raise SystemExit(type(result).__name__)
        if failed:
            raise SystemExit("Incomplete groups: " + ",".join(map(str, failed)))


if __name__ == "__main__":
    asyncio.run(main())
