"""Create a private offline result viewer, safely treating model outputs as text."""
import json
import sys
from pathlib import Path
from evaluate import CASES, KEY, metrics

rows=[]
for source in sys.argv[1:]:
    data=[json.loads(line) for line in Path(source).read_text().splitlines()]
    print(source,metrics(data))
    rows.extend(data)
rows.sort(key=lambda row:(row["id"],row["run"]))
assert len({(r['id'],r['run']) for r in rows})==len(rows)
payload=json.dumps(dict(cases=CASES,reference=KEY,rows=rows),ensure_ascii=False).replace('<',r'\u003c')
template=r"""<!DOCTYPE html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HTMP · Phiếu đối chiếu Qwen</title>
<style>
body{margin:3vw auto;padding:0 18px;background:#f5f7fa;color:#17304c;font:16px/1.55 system-ui;max-width:1080px}
small{color:#02695d;letter-spacing:1px;font-weight:bold}h1{line-height:1.15}h2{font-size:20px}
article,details{background:white;border:1px solid #dae4eb;border-radius:12px;margin:10px 0;padding:12px 20px}
details{background:#f9fbfd}summary{cursor:pointer;font-weight:600}pre{font:15px/1.6 monospace;white-space:pre-wrap;overflow-wrap:anywhere}
input,select{font:inherit;padding:8px;border:1px solid #abc;border-radius:6px;max-width:85%;margin:3px}
header{position:sticky;top:0;background:#f5f7fa;padding:10px 0}b{color:#06655c}.warn{color:#ad3e12}
</style><small>HTMP &nbsp; / &nbsp; 01.01.2027 &nbsp; / &nbsp; QWEN4-35B-A3B</small>
<h1>Đối chiếu từng câu trả lời</h1>
<p>Thử trực tiếp model, không gắn công cụ. Câu 79 dùng bản gốc chỉ kiểm tra cấu trúc. Tệp văn bản được đưa vào ngữ cảnh. Mở từng lượt để đọc nguyên văn. Trạng thái kết thúc chỉ phản ánh kỹ thuật.</p>
<header><input id="filter" placeholder="Số câu hoặc từ khóa"><select id="mode"><option>Tất cả</option><option>Có kết quả</option><option>Chưa chạy</option><option>Bị cắt hoặc lỗi</option><option>Có 3 lượt</option></select> <span id="counter"></span></header><main></main>
<script>
const data=PAYLOAD,search=document.querySelector('input'),mode=document.querySelector('select'),main=document.querySelector('main');
function node(parent,tag,text){let el=document.createElement(tag);el.textContent=text;parent.append(el);return el}
function render(){
main.replaceChildren();let count=0;
for(let c of data.cases){
let rows=data.rows.filter(r=>r.id===c.id),q=search.value.trim().toLowerCase();
let title=c.id===80?'Nhớ chi tiết sau 20 lượt':c.turns[0];
if(q && (/^\d+$/.test(q)?c.id!==Number(q):!title.toLowerCase().includes(q)))continue;
if(![true,rows.length,!rows.length,rows.some(r=>r.finish!=='stop'),rows.length===3][mode.selectedIndex])continue;
let card=node(main,'article','');count++;
node(card,'small','CÂU '+c.id+'   /   '+rows.length+' LƯỢT');
node(card,'h2',title);node(card,'b','Tiêu chí đối chiếu');node(card,'p',data.reference[c.id-1]);
for(let r of rows){
let details=node(card,'details','');
let s=node(details,'summary','Lượt '+r.run+'   ·   '+r.seconds+' s   ·   TTFT '+(r.ttft??'—')+' s   ·   '+(r.tokens??'—')+' token   ·   '+(r.finish||r.error));
if(r.finish!=='stop')s.className='warn';
if(r.prompt){let t=node(details,'details','');node(t,'summary','Đầu vào');node(t,'pre',r.prompt)}
node(details,'pre',r.answer||r.error)
}}
document.querySelector('#counter').textContent=count+' câu'
}
search.oninput=mode.onchange=render;render()
</script></html>"""
Path("results.html").write_text(template.replace('PAYLOAD',payload))
