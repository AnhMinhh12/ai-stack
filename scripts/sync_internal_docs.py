"""Incremental ISO mirror -> Knowledge. Local read-only scan, append-only uploads."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path('/home/admin/htmp-iso-filtered')
KB = 'f938fe9b-951e-412c-9230-fcd270d20aad'
EXT = {'.pdf','.doc','.docx','.xls','.xlsx','.xlsm','.ppt','.pptx','.rtf','.txt'}


def slide_text(path):
    import zipfile
    import xml.etree.ElementTree as ET
    import posixpath
    with zipfile.ZipFile(path) as z:
        def xml(name):
            if z.getinfo(name).file_size > 16*1024*1024:
                raise ValueError('Oversize slide XML')
            return ET.fromstring(z.read(name))
        refs={r.get('Id'):r.get('Target') for r in xml('ppt/_rels/presentation.xml.rels')}
        slides=xml('ppt/presentation.xml').findall('.//{*}sldId')
        out=['Bản trích văn bản từ '+path.name+' (không gồm hình ảnh, âm thanh và video).']
        for i,slide in enumerate(slides,1):
            rid=slide.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
            name=posixpath.normpath(posixpath.join('ppt',refs[rid])).lstrip('/')
            lines=[''.join(x.text or '' for x in p.findall('.//{*}t')).strip()
                   for p in xml(name).findall('.//{*}p')]
            if any(lines):
                out.append('Slide '+str(i)+'\n'+'\n'.join(t for t in lines if t))
        if len(out)==1:
            raise ValueError('No slide text')
        return '\n\n'.join(out).encode()


def manifest(root):
    if root.is_symlink() or not root.is_dir():
        raise RuntimeError('Missing source')
    rows = []
    for file in sorted(root.rglob('*')):
        if file.is_symlink() or not file.is_file() or file.suffix.lower() not in EXT or file.name.startswith('~$'):
            continue
        if not file.resolve().is_relative_to(root.resolve()):
            continue
        stat = file.stat()
        h = hashlib.sha256()
        with file.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):
                h.update(block)
        if not stat.st_size or file.stat().st_mtime_ns != stat.st_mtime_ns:
            continue
        rows.append(dict(path=''
                         if file.parent==root else file.parent.relative_to(root).as_posix(),
                         filename=file.name,checksum=h.hexdigest(),size=stat.st_size))
    if not rows:
        raise RuntimeError('Empty source')
    return rows


def worker(action):
    import sqlite3
    import uuid
    import time
    import jwt
    import requests
    db=sqlite3.connect('file:data/webui.db?mode=ro',uri=True)
    uid,=db.execute('select user_id from knowledge where id=?',(KB,)).fetchone()
    now=int(time.time())
    token=jwt.encode(dict(id=uid,iat=now,exp=now+300,jti=str(uuid.uuid4())),
                     os.environ['WEBUI_SECRET_KEY'],algorithm='HS256')
    def post(route,**kwargs):
        r=requests.post('http://localhost:8080/api/v1/'+route,
                        headers={'Authorization':'Bearer '+token},timeout=1500,**kwargs)
        if not r.ok:
            raise RuntimeError('Knowledge HTTP '+str(r.status_code))
        return r.json()
    prefix='knowledge/'+KB+'/'
    if action=='diff':
        entries=json.load(sys.stdin)
        diff=post(prefix+'sync/diff',json={'manifest':entries})
        # Multiple revisions at a path may be listed in either order.
        known=set(db.execute("""select coalesce(k.directory_id,''),f.filename,json_extract(f.meta,'$.file_hash')
          from knowledge_file k join file f on k.file_id=f.id where k.knowledge_id=?
          and json_extract(f.data,'$.status')='completed'""",(KB,)))
        mapping=diff['directory_map']
        pending=[i for i,e in enumerate(entries) if
                 (mapping.get(e['path'],'?' if e['path'] else ''),e['filename'],e['checksum']) not in known]
        print(json.dumps(dict(pending=pending,dirs=mapping,added=len(diff['added']),
                              modified=len(diff['modified']),missing=len(diff['deleted']))))
    elif action=='upload':
        entry=json.loads(sys.stdin.buffer.readline())
        data=sys.stdin.buffer.read()
        if hashlib.sha256(data).hexdigest()!=entry['checksum']:
            raise ValueError('Source changed')
        inflight=db.execute("""select count(*) from file where user_id=? and filename=?
             and json_extract(meta,'$.file_hash')=? and json_extract(meta,'$.data.knowledge_id')=?
             and json_extract(data,'$.status') in ('pending','processing')""",
             (uid,entry['filename'],entry['checksum'],KB)).fetchone()[0]
        if inflight:
            raise RuntimeError('Upload already in progress')
        meta={'knowledge_id':KB,'file_hash':entry['checksum'],'directory_id':entry['directory_id']}
        r=post('files/?process=true&process_in_background=false',data={'metadata':json.dumps(meta)},
               files={'file':(entry['filename'],data)})
        ok=db.execute("""select 1 from knowledge_file k join file f on f.id=k.file_id
          where k.knowledge_id=? and k.file_id=? and json_extract(f.data,'$.status')='completed'""",
          (KB,r['id'])).fetchone()
        if not ok:
            raise RuntimeError('Indexing failed')
        print('true')
    elif action=='mkdir':
        print(json.dumps(post(prefix+'dirs/create',json=json.load(sys.stdin))['id']))


def run(action, payload, data=b''):
    proc=subprocess.run(['docker','exec','-i','open-webui','python','-c',
                         Path(__file__).read_text(), '--worker',action],
                        input=json.dumps(payload).encode()+b'\n'+data,capture_output=True,timeout=1600)
    if proc.returncode:
        raise RuntimeError('Knowledge operation failed: '+action)
    return json.loads(proc.stdout)


def sync(apply):
    entries=manifest(ROOT)
    state=run('diff',entries)
    # Prefer existing full presentations even if they exceed today's proxy limit.
    changed=False
    for i in state['pending']:
        e=entries[i]
        if e['filename'].lower().endswith('.pptx') and e['size']>=100*1024*1024:
            data=slide_text(ROOT/e['path']/e['filename'])
            e.update(original=e['filename'],filename=e['filename']+'.txt',
                     checksum=hashlib.sha256(data).hexdigest(),size=len(data))
            changed=True
    if changed:
        state=run('diff',entries)
    pending=state['pending']
    print(json.dumps(dict(total=len(entries),pending=len(pending),
                          **{k:state[k] for k in ('added','modified','missing')})),flush=True)
    if not apply:
        return
    dirs=state['dirs']
    failures=0
    for i in pending:
        entry=entries[i]
        parent=None
        path=Path()
        for component in Path(entry['path']).parts:
            path/=component
            if str(path) not in dirs:
                dirs[str(path)]=run('mkdir',dict(name=component,parent_id=parent))
            parent=dirs[str(path)]
        file=ROOT/entry['path']/entry.get('original',entry['filename'])
        if file.is_symlink() or not file.resolve().is_relative_to(ROOT):
            raise RuntimeError('Unexpected source')
        data=slide_text(file) if 'original' in entry else file.read_bytes()
        try:
            run('upload',dict(entry,directory_id=parent),data)
        except RuntimeError:
            failures+=1
    print('Uploaded',len(pending)-failures,'failed',failures)
    if failures:
        raise RuntimeError('Incomplete sync, inspect WebUI processing status')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--worker',choices=['diff','upload','mkdir'])
    args=parser.parse_args()
    if args.worker:
        worker(args.worker)
    else:
        sync(args.apply)
