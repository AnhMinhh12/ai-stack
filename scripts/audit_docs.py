"""Read-only local inventory. Emit aggregate counts, never document contents."""
import collections
import hashlib
import json
import os
import sqlite3
import requests

db = sqlite3.connect('file:data/webui.db?mode=ro', uri=True)
files = {(kid, fid): (body or '', path, digest, status, name)
         for kid, fid, body, path, digest, status, name in db.execute("""
         select knowledge_id,file_id,json_extract(data,'$.content'),path,hash,
         json_extract(data,'$.status'),filename from knowledge_file left join file on file.id=file_id""")}
counts = collections.Counter()
indexed = set()
legacy = set()
verified = set()
normalized = {k: ''.join(v[0].split()) for k,v in files.items()}
folded = set()

session = requests.Session()
session.headers.update({'api-key': os.getenv('QDRANT_API_KEY', '')})
for collection in ('open-webui', 'open-webui_knowledge'):
    offset = None
    while True:
        response = session.post('http://qdrant:6333/collections/'+collection+'/points/scroll',
            json=dict(limit=512, offset=offset, with_payload=True, with_vector=False), timeout=30)
        response.raise_for_status()
        result = response.json()['result']
        for point in result['points']:
            payload = point['payload']
            meta = payload['metadata']
            key = (payload['tenant_id'], meta.get('file_id'))
            if key not in files:
                counts['unmatched_points'] += 1
                continue
            (legacy if collection == 'open-webui' else indexed).add(key)
            counts[collection] += 1
            if meta.get('page') is not None:
                counts['page_points'] += 1
            text = payload['text']
            if collection == 'open-webui_knowledge' and text and ''.join(text.split()) in normalized[key]:
                folded.add(key)
                counts['whitespace_match'] += 1
            if text and text in files[key][0]:
                counts['matched_text'] += 1
                if collection == 'open-webui_knowledge':
                    verified.add(key)
            else:
                counts['text_mismatch'] += 1
        offset = result.get('next_page_offset')
        if offset is None:
            break
bodies = collections.Counter()
for body, path, digest, status, name in files.values():
    bodies[hashlib.sha256(body.encode()).digest()] += 1
    counts['empty'] += not body.strip()
    counts['short_under_100'] += len(body.strip()) < 100
    counts['missing_disk'] += not path or not os.path.isfile(path)
    counts['incomplete'] += status != 'completed'
    counts['replacement_char'] += '\ufffd' in body
    counts['ext_'+name.rsplit('.',1)[-1].lower()] += 1
counts.update(files=len(files), unique_text=len(bodies), duplicate_groups=sum(n>1 for n in bodies.values()),
              normalized_files=len(folded), active_files=len(indexed), legacy_only=len(legacy-indexed), verified_files=len(verified),
              no_index=len(files.keys()-indexed-legacy))
print(json.dumps(counts, indent=2))
print('No normalized match by extension', dict(collections.Counter(
    files[key][-1].rsplit('.',1)[-1].lower() for key in indexed-folded)))

# Verify byte identity only within groups sharing identical extracted text.
groups = collections.defaultdict(list)
for key, (body, path, *_) in files.items():
    groups[hashlib.sha256(body.encode()).digest()].append(path)
variants = collections.Counter()
for paths in groups.values():
    if len(paths) > 1:
        hashes = set()
        for path in paths:
            with open(path, 'rb') as f:
                digest = hashlib.sha256()
                for block in iter(lambda: f.read(1024*1024), b''):
                    digest.update(block)
                hashes.add(digest.digest())
        variants['identical' if len(hashes)==1 else 'different'] += 1
        variants['extra_identical_copies'] += len(paths)-len(hashes)
print('Duplicate byte audit', dict(variants))
for key in sorted(indexed-folded):
    body,path,_,_,name = files[key]
    print('Unmatched', name.rsplit('.',1)[-1], 'chars', len(body), 'words',len(body.split()),
          'replacement_chars',body.count('\ufffd'), 'bytes',os.path.getsize(path))
