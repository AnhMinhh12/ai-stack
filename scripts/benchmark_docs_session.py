"""Check Docs through the signed-in browser's API. Only aggregate evidence leaves the tab."""
import argparse
import json
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

# Keep names, file IDs, extracted text and model answers in this dedicated tab.
SETUP = r"""async () => {
    const get = async path => {
        for (const delay of [450, 2500, 6000]) {
            await new Promise(resolve => setTimeout(resolve, delay));
            const response = await fetch('/api/v1/' + path, {signal: AbortSignal.timeout(30000)});
            if (response.status === 429) continue;
            if (!response.ok) throw Error('Read failed: ' + response.status);
            return response.json();
        }
        throw Error('Rate limited');
    };
    const libraries = (await get('knowledge/')).items;
    const kb = libraries.sort((a,b) => b.file_count - a.file_count)[0];
    if (!kb) throw Error('No readable Knowledge');
    const files = (await get('knowledge/' + kb.id + '/files?limit=100')).items
        .filter(f => /\.(docx?|pdf)$/i.test(f.filename));
    const norm = x => x.replace(/\s+/g,' ').trim();
    const read = async id => norm((await get('files/'+encodeURIComponent(id)+'/data/content')).content || '');
    const sections = {'mục đích': [], 'phạm vi': [], 'trách nhiệm': []};
    for (const file of files.slice(0,40)) {
        const text = (await read(file.id)).toLowerCase().slice(0,4000);
        for (const [term, group] of Object.entries(sections)) {
            if (group.length < 3 && text.includes(term)) {
                group.push(file);
                break;
            }
        }
        if (Object.values(sections).every(group => group.length >= 3)) break;
    }
    const ask = async messages => {
        const response = await fetch('/api/chat/completions', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({model: 'htmp-docs', messages, stream: false}),
            signal: AbortSignal.timeout(125000)
        });
        if (!response.ok) throw Error('Chat failed: ' + response.status);
        return (await response.json()).choices[0].message.content;
    };
    const cases = [];
    for (const [term, group] of Object.entries(sections)) {
        if (!group.length) continue;
        cases.push(['named', term, group.slice(0,1), 'Theo '+group[0].filename+', '+term+' là gì?']);
        if (group.length >= 3) cases.push(['pair', term, group.slice(1,3),
            'So sánh '+term+' giữa '+group[1].filename+' và '+group[2].filename]);
    }
    for (const term of ['nhập kho','đánh giá nội bộ','kiểm tra chất lượng','kiểm soát tài liệu','bảo trì','quản lý kho'])
        cases.push(['topic', term, [], 'Tài liệu nội bộ quy định gì về '+term+'?']);
    for (const code of ['XZ-994136','ZR-818811','GH-279446'])
        cases.push(['absent', code, [], 'Quy trình mã '+code+' có nội dung gì?']);
    for (const [term, group] of Object.entries(sections)) {
        if (group.length) cases.push(['follow', term, group.slice(0,1), 'Còn '+term+' của tài liệu đó thì sao?']);
    }
    const targets = Object.values(sections).flat().slice(0,2);
    if (targets.length === 2) cases.push(['compare', '', targets,
        'So sánh nội dung chính của '+targets[0].filename+' và '+targets[1].filename]);
    window.runDoc = async i => {
        const [kind, term, target, question] = cases[i];
        const messages = [];
        if (kind === 'follow') {
            messages.push({role:'user', content:'Tóm tắt '+target[0].filename});
            const prior = await ask(messages);
            if (!prior.includes('/files/'+target[0].id+'/content')) return {i, kind, passed:false, prior:false};
            messages.push({role:'assistant', content:prior});
        }
        const start = performance.now();
        const answer = await ask([...messages,{role:'user', content:question}]);
        const latency = (performance.now()-start)/1000;
        const quotes = [...answer.matchAll(/^> (.*?)\n\n\*\*Nguồn\*\* · .*?\(\/api\/v1\/files\/([\w-]+)\/content\)/gm)];
        let valid = quotes.length > 0, hit = false;
        const bodies = new Map();
        for (const [, raw, id] of quotes) {
            if (!bodies.has(id)) bodies.set(id, await read(id));
            const quote = norm(raw.replace(/\\(.)/g,'$1'));
            valid = valid && !!quote && bodies.get(id).includes(quote);
            hit = hit || quote.toLowerCase().includes(term);
        }
        const targets = target.every(file => bodies.has(file.id));
        const empty = answer.startsWith('Chưa tìm thấy');
        const has_summary = answer.includes('<details>');
        const passed = kind === 'absent' ? empty && !quotes.length : valid && targets && hit;
        return {i, kind, valid, hit, targets, empty, has_summary, refs:quotes.length, passed, latency_s:+latency.toFixed(2)};
    };
    return cases.map(([kind]) => kind);
}"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cdp", required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--groups", help="Comma-separated categories, e.g. follow,compare")
    args = parser.parse_args()
    selected = set(args.groups.split(",")) if args.groups else set()
    results = []
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(args.cdp)
        ref = next(t for ctx in browser.contexts for t in ctx.pages if urlsplit(t.url).hostname == args.host)
        page = ref.context.new_page()
        try:
            origin = ref.evaluate("location.origin")
            page.goto(origin + "/?models=htmp-docs&temporary-chat=true", wait_until="domcontentloaded")
            page.locator("#chat-input").wait_for()
            if page.evaluate("location.origin") != origin:
                raise RuntimeError("Origin changed")
            kinds = page.evaluate(SETUP)
            if selected - set(kinds):
                raise SystemExit("Requested group has no eligible documents")
            for index, kind in enumerate(kinds):
                if selected and kind not in selected:
                    continue
                try:
                    row = page.evaluate("i => window.runDoc(i)", index)
                except Exception as exc:
                    row = dict(i=index, kind=kind, error=type(exc).__name__, passed=False)
                print(json.dumps(row), flush=True)
                results.append(row["passed"])
        finally:
            page.close()
    if not results or not all(results):
        raise SystemExit("Incomplete document evidence")


if __name__ == "__main__":
    main()
