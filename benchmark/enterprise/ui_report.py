"""Build an offline WebUI review page from sanitized, synthetic UI evidence."""
import html
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent
evidence=ROOT/'evidence'/'webui'
cases=json.loads((ROOT/'inputs/cases.json').read_text())
answers=[json.loads(l) for l in (evidence/'answers.jsonl').read_text().splitlines()]
reference=(ROOT/'reference.txt').read_text().splitlines()
notes=json.loads((evidence/'review.json').read_text())
count=len({a['id'] for a in answers if isinstance(a['id'],int)})
out=['''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HTMP · Kiểm thử giao diện</title>
<style>body{background:#f2f6fa;color:#14324b;font:16px/1.55 system-ui;max-width:1060px;margin:3vw auto;padding:0 15px}
header{position:sticky;top:0;background:#f2f6fa;padding:12px 0}h1{line-height:1.15}h2{font-size:18px}
article{background:white;border:1px solid #d7e1e9;border-radius:14px;padding:20px;margin:12px 0}
small,b{color:#04675d;font-weight:bold}small{letter-spacing:1.6px}
details{padding:10px;border-top:1px solid #d7e1e9}summary{cursor:pointer}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:15px/1.5 monospace}
input,select{padding:10px;max-width:95%;font:inherit;border:1px solid #b2c4d1;border-radius:6px}
aside{background:#fff5dd;padding:12px;margin:10px 0;border-radius:6px;color:#713e11}
</style><small>HTMP &nbsp; / &nbsp; 01.01.2027 &nbsp; / &nbsp; QWEN4-35B-A3B</small>
<h1>Kiểm thử trực tiếp trên Open WebUI</h1>''',
f'<p>Đã thu phản hồi hiển thị cho {count}/100 câu. Các lượt chạy dùng tab tạm, dữ liệu giả lập và Web Auto. Số giây tính từ lúc gửi tới khi giao diện hoàn thành. Nội dung bảng được chuyển thành văn bản. Có phản hồi chưa đồng nghĩa với đạt.</p>',
'''<header><input type="search" placeholder="Số câu hoặc từ khóa"> <select><option>Tất cả</option><option>Có nhận xét</option><option>Đã thử lại</option><option>Thiếu phản hồi</option></select> <span></span></header>''']
for c in cases:
    i=c["id"]
    rows=[a for a in answers if a['id']==i]
    note=notes.get(str(i))
    title=c['turns'][-1]
    out.extend([f'<article data-id="{i}" data-count="{len(rows)}"><small>CÂU {i:02} &nbsp; / &nbsp; {len(rows)} LƯỢT</small>',
                f'<h2>{html.escape(title)}</h2>',f'<p><b>Đối chiếu</b> · {html.escape(reference[i-1])}</p>'])
    if note:
        out.append(f'<aside>{html.escape(note)}</aside>')
    for r in reversed(rows):
        out.append(f'<details><summary>{html.escape(r["phase"])} · {r["total_s"]} giây · HTTP {r["status"]}</summary><pre>{html.escape(r["answer"])}</pre></details>')
    out.append('</article>')
out.append('''<script>
const q=document.querySelector('input'),sel=document.querySelector('select');
function show(){
let n=0,s=q.value.trim().toLowerCase();
for(let a of document.querySelectorAll('article')){
let matches=/^[0-9]+$/.test(s)?+a.dataset.id===+s:a.querySelector('h2').textContent.toLowerCase().includes(s);
a.hidden=!(matches && [true,a.querySelector('aside'),a.dataset.count>1,+a.dataset.count===0][sel.selectedIndex]);if(!a.hidden)n++;
}
document.querySelector('span').textContent=n+' câu'
}
q.oninput=sel.onchange=show;show();
</script></html>''')
(ROOT/'webui.html').write_text(''.join(out))
