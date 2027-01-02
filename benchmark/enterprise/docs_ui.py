"""Check rendered Docs responses. Persist only counts and aggregate flags."""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import benchmark_qwen_ui as ui


async def run(cdp):
    ui.MODEL = "htmp-docs"
    async with ui.async_playwright() as p:
        browser = await p.chromium.connect_over_cdp(cdp)
        ref = next(t for c in browser.contexts for t in c.pages
                   if ui.urlsplit(t.url).hostname == "192.168.31.10")
        origin = await ref.evaluate("location.origin")
        page = await ref.context.new_page()
        await asyncio.sleep(7)
        await page.add_init_script(ui.GUARD)
        try:
            def emit(row, answer):
                row["empty"] = "Chưa tìm thấy" in answer
                print(json.dumps(row), flush=True)

            for i, question in enumerate([
                "Tài liệu nội bộ quy định gì về nhập kho?",
                "Tài liệu nội bộ quy định gì về kiểm tra chất lượng?",
                "Quy trình mã XZ-994136 có nội dung gì?",
            ]):
                await ui.exercise(page, origin, [dict(id=i, prompt=question)], 0, None, emit)
        finally:
            await page.close()


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1]))
