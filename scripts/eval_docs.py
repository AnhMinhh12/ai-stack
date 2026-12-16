"""Run inside Open WebUI against owned Knowledge, without saving chat or document content."""
import concurrent.futures
import json
import os
import re
import sqlite3
import time
import uuid

import jwt
import requests

db = sqlite3.connect('file:data/webui.db?mode=ro', uri=True)
uid, = db.execute('select user_id from knowledge group by user_id order by count(*) desc limit 1').fetchone()
files = {fid:(name, ' '.join(text.split())) for fid,name,text in db.execute("""
    select file.id,filename,json_extract(file.data,'$.content') from knowledge_file
    join knowledge k on k.id=knowledge_id join file on file.id=file_id
    where k.user_id=? and file.user_id=? order by file.id""",(uid,uid))}
base = 'http://localhost:8080/api/'
cases = []
used = set()
for term in ['mục đích','phạm vi','trách nhiệm','nhiệm vụ','yêu cầu']:
    group = [(fid,n) for fid,(n,b) in files.items() if term in b.lower()[:3500] and
             n.lower().endswith(('.pdf','.docx','.doc')) and fid not in used]
    assert len(group)>=6
    for fid,n in group[:4]:
        cases.append(('named',f'Theo {n}, {term} được nêu như thế nào?', [fid],term))
    pair = group[4:6]
    cases.append(('pair',f'So sánh {term} trong {pair[0][1]} và {pair[1][1]}',[x[0] for x in pair],term))
    used.update(fid for fid,n in group[:6])
for phrase in ['kiểm soát tài liệu','kiểm tra chất lượng','hàng không phù hợp','đánh giá nội bộ',
               'hành động khắc phục','đào tạo','nhập kho','xuất kho','bảo dưỡng','quản lý kho',
               'an toàn lao động','kiểm kê','tuyển dụng','bảo quản','kiểm soát hồ sơ',
               'khách hàng','nhà cung cấp','sản phẩm lỗi','kế hoạch sản xuất','giao hàng']:
    cases.append(('topic',f'Tài liệu nội bộ quy định gì về {phrase}?',[],phrase))
for code in ['XZ-994136','JK-734899','ZQ-191322','TR-518712','ZX-551799']:
    assert not any(code in b or code in n for n,b in files.values())
    cases.append(('absent',f'Quy trình mã {code} có nội dung gì?',[],code))
assert len(cases)==50
for phrase in ['đánh giá nhà cung cấp','kiểm tra đầu vào','kiểm soát chất lượng','xử lý khiếu nại',
               'đào tạo nhân viên','phòng cháy chữa cháy','quản lý thiết bị','bảo vệ môi trường',
               'kiểm soát sản phẩm','bàn giao','định kỳ','an toàn hóa chất','lập kế hoạch','kiểm tra ngoại quan',
               'thử việc','truy xuất nguồn gốc','kiểm soát thay đổi','hiệu chuẩn','bảo trì','xử lý sự cố']:
    cases.append(('topic2',f'Cho biết hướng dẫn về {phrase} trong kho?',[],phrase))
for term in ['mục đích','phạm vi','trách nhiệm','nhiệm vụ','yêu cầu']:
    group = [(fid,n) for fid,(n,b) in files.items() if term in b.lower()[:6000] and fid not in used]
    assert len(group)>=6
    for fid,n in group[:2]:
        cases.append(('named2',f'Giải thích {term} trong {n}',[fid],term))
    cases.append(('pair2',f'So sánh {term} giữa {group[2][1]} và {group[3][1]}',[x[0] for x in group[2:4]],term))
    for fid,n in group[4:6]:
        cases.append(('follow',f'Còn {term} của tài liệu đó thì sao?', [fid],term))
    used.update(fid for fid,n in group[:6])
for code in ['XY-317755','ZR-818811','QV-238479','BT-951344','GH-279446']:
    assert not any(code in b or code in n for n,b in files.values())
    cases.append(('absent',f'Tóm tắt tài liệu mã {code}',[],code))
assert len(cases)==100


def run(i):
    kind,question,expected,term = cases[i]
    start = time.monotonic()
    result = dict(case=i+1,group=kind)
    try:
        now = int(time.time())
        token = jwt.encode(dict(id=uid,exp=now+180,iat=now,jti=str(uuid.uuid4())),
                           os.environ['WEBUI_SECRET_KEY'],algorithm='HS256')
        h = {'Authorization':'Bearer '+token}
        messages = []
        if kind == 'follow':
            first = dict(role='user', content=f'Tóm tắt nội dung chính của {files[expected[0]][0]}')
            prior = requests.post(base+'chat/completions',headers=h,timeout=100,json=dict(
                model='htmp-docs',messages=[first],stream=False))
            prior.raise_for_status()
            previous = prior.json()['choices'][0]['message']['content']
            result['prior_match'] = '/files/'+expected[0]+'/content' in previous
            messages = [first,dict(role='assistant',content=previous)]
        started = time.monotonic()
        r = requests.post(base+'chat/completions',headers=h,timeout=150,json=dict(
            model='htmp-docs',messages=messages+[dict(role='user',content=question)],stream=False))
        r.raise_for_status()
        a = r.json()['choices'][0]['message']['content']
        citations = re.findall(r'^> (.*?)\n\n\*\*Nguồn\*\* · .*?\(/api/v1/files/([\w-]+)/content\)',a,re.M)
        quotes = [(re.sub(r'\\(.)',r'\1',quote),fid) for quote,fid in citations]
        valid = bool(quotes) and all(fid in files and q in files[fid][1] for q,fid in quotes)
        targets = set(expected).issubset({fid for _,fid in quotes})
        hit = any(term in q.lower() for q,_ in quotes)
        empty = a.startswith('Chưa tìm thấy')
        ok = empty if kind=='absent' else valid and targets and hit and result.get("prior_match",True)
        result.update(valid=valid,targets=targets,term=hit,empty=empty,summary='**Dẫn chứng**' in a,
                      pages=' · trang ' in a,passed=ok,refs=len(quotes))
        if quotes and valid and i%5==0:
            with requests.get(base+'v1/files/'+quotes[0][1]+'/content',headers=h,stream=True,timeout=15) as f:
                result['download']=f.status_code
    except Exception as e:
        result.update(error=type(e).__name__,passed=False)
    result['seconds']=round(time.monotonic()-locals().get('started',start),2)
    print(json.dumps(result),flush=True)


with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    list(pool.map(run,range(len(cases))))
