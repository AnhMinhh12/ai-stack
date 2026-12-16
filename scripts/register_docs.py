"""Run in open-webui, with functions/htmp_docs_pipe.py on stdin."""
import json
import sqlite3
import sys
import time
import uuid

source = sys.stdin.read()
assert "class Pipe:" in source
compile(source, "htmp_docs_pipe.py", "exec")
now = int(time.time())
name = "Tài liệu nội bộ"
meta = {"description": "Chỉ trích dẫn kho Knowledge được cấp quyền. Nhập câu hỏi bằng văn bản.",
        "capabilities": dict.fromkeys(("vision", "file_upload", "web_search", "image_generation",
                                      "code_interpreter", "builtin_tools", "usage", "citations"), False),
        "defaultFeatureIds": []}
with sqlite3.connect("file:data/webui.db?mode=rw", uri=True, timeout=15) as db:
    owner, = db.execute("select user_id from model where id='qwen4-35b-a3b'").fetchone()
    db.execute("""insert into function(id,user_id,name,type,content,meta,valves,is_active,is_global,updated_at,created_at)
        values ('htmp_docs_pipe',?,?,'pipe',?,'{}','{}',1,0,?,?)
        on conflict(id) do update set content=excluded.content,updated_at=excluded.updated_at,is_active=1""",
        (owner, name, source, now, now))
    db.execute("""insert into model(id,user_id,base_model_id,name,params,meta,updated_at,created_at,is_active)
        values ('htmp-docs',?,'htmp_docs_pipe',?,'{}',?,?,?,1)
        on conflict(id) do update set meta=excluded.meta,updated_at=excluded.updated_at,is_active=1""",
        (owner, name, json.dumps(meta), now, now))
    # Copy only picker visibility. Knowledge permissions remain independent.
    rows = db.execute("""select principal_type,principal_id from access_grant
        where resource_type='model' and resource_id='qwen4-35b-a3b' and permission='read'""").fetchall()
    db.executemany("""insert or ignore into access_grant
        (id,resource_type,resource_id,principal_type,principal_id,permission,created_at)
        values (?,'model','htmp-docs',?,?,'read',?)""",
        [(str(uuid.uuid4()), kind, uid, now) for kind, uid in rows])
    print("Model audience", len(rows))
    db.execute("""insert or ignore into model(id,user_id,base_model_id,name,params,meta,updated_at,created_at,is_active)
        values ('htmp_docs_pipe',?,NULL,?,'{}',?,?,?,1)""",
        (owner, name, json.dumps(meta), now, now))
    db.executemany("""insert or ignore into access_grant
        (id,resource_type,resource_id,principal_type,principal_id,permission,created_at)
        values (?,'model','htmp_docs_pipe',?,?,'read',?)""",
        [(str(uuid.uuid4()), kind, uid, now) for kind, uid in rows])
