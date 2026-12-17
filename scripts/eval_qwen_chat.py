"""Public synthetic probes. Run in a separate Open WebUI Python process only."""
import asyncio
import json
import sqlite3
import re
import sys
import time
import uuid

MODEL = 'qwen4-35b-a3b'
CASES = {
    'facts': ('Dùng fetch_url đọc https://docs.python.org/3.13/whatsnew/3.13.html. '
              'Trả lời đúng hai dòng theo mẫu Tính năng | PEP số | bật hoặc tắt mặc định | [mã nguồn]. '
              'Chỉ dùng tên Free threading và JIT, giữ nguyên tên, không thêm giải thích. Cột trạng thái chỉ ghi bật hoặc tắt.'),
    'math': '2+3 bằng mấy? Chỉ ghi số.',
    'python': 'Tra web tài liệu chính thức Python 3.13. Theo What’s New, hai tính năng free threading và JIT có bật mặc định không? Ghi PEP tương ứng, dẫn nguồn, tối đa 100 từ.',
    'article': 'Dùng fetch_url đọc https://docs.python.org/3.13/whatsnew/3.13.html rồi cho biết free threading và JIT có bật mặc định không, ghi PEP tương ứng, dẫn nguồn. Tối đa 100 từ.',
    'ram': 'Giải thích RAM và SSD cho người mới trong hai câu.',
    'privacy': 'Tra cứu trên mạng lỗi kết nối server 192.168.31.10 và phiếu 001-2612-000095',
}


PUBLIC = {
    'https://docs.python.org/3.13/whatsnew/3.13.html': 'whatsnew',
    'https://docs.python.org/3/whatsnew/3.13.html': 'whatsnew-current',
    'https://peps.python.org/pep-0703/': '703',
    'https://peps.python.org/pep-0744/': '744',
}


def peps(text):
    return sorted(set(re.findall(r'(?i)PEP[ #*-]*(703|744)\b', text)))


def check_facts(text, sources):
    checks = {}
    for feature, number in (('free threading', '703'), ('jit', '744')):
        lines = [line for line in text.lower().replace('*', '').replace('-', ' ').splitlines()
                 if feature in line]
        fields = [f.strip() for f in lines[0].strip('|').split('|')] if len(lines) == 1 else []
        checks[feature] = bool(
            len(fields) == 4 and peps(fields[1]) == [number]
            and re.fullmatch(r'tắt(?: mặc định)?(?: (?:\([^()]*\)))?', fields[2])
            and 'bật' not in fields[2] and 'không tắt' not in fields[2]
            and fields[3].rstrip('.') in sources and number in sources[fields[3].rstrip('.')]
        )
    return checks


def select_tools(registry, mode):
    if mode == 'full':
        return registry
    if mode != 'web':
        raise ValueError(mode)
    return {key: tool for key, tool in registry.items()
            if key in ('search_web', 'fetch_url') and tool.get('tool_id') == 'builtin:' + key}


def report(**fields):
    print('PROBE', json.dumps(fields, ensure_ascii=False), flush=True)


async def main():
    import importlib
    app = importlib.import_module("open_webui.main")
    from open_webui.utils import middleware as mw
    from starlette.requests import Request

    url = next(iter(PUBLIC))
    failure = json.dumps({'error': 'timeout'})
    messages = [{'role': 'assistant', 'tool_calls': [
        {'id': 'read', 'function': {'name': 'fetch_url', 'arguments': json.dumps({'url': url})}}
    ]}, {'role': 'tool', 'tool_call_id': 'read', 'content': failure}]
    mw.compact_qwen_web_messages(messages, source_ids={url: 1})
    if messages[-1]['content'] != failure:
        raise RuntimeError('Failed read received a citation')
    report(failed_read_has_id=False)

    with sqlite3.connect('file:/app/backend/data/webui.db?mode=ro', uri=True) as db:
        row = db.execute("""SELECT u.id FROM user u JOIN access_grant g ON u.id=g.principal_id
            WHERE u.role='user' AND lower(u.name) LIKE '%test%' AND g.resource_type='model'
            AND g.principal_type='user' AND g.resource_id=? AND g.permission='read'
            ORDER BY u.id LIMIT 1""", (MODEL,)).fetchone()
    from open_webui.models.users import Users
    uid = row[0] if row else None
    if not uid:
        raise RuntimeError('Missing test account')
    user = await Users.get_user_by_id(uid)
    request = Request(dict(type='http', app=app.app, method='POST', scheme='http',
                           path='/api/chat/completions', headers=[], query_string=b'',
                           client=('127.0.0.1', 8000), server=('localhost', 8080)))
    await app.get_all_models(request, user=user)
    original = mw.generate_chat_completion
    builtin = mw.get_builtin_tools

    async def emit(event):
        if event.get('type') == 'chat:message:error':
            report(error='chat')

    async def emitter(*args, **kwargs):
        return emit

    async def pair(*args, **kwargs):
        return emit, None

    async def tools(*args, **kwargs):
        registry = await builtin(*args, **kwargs)
        if 'delegate_task' in registry:
            raise RuntimeError('Delegation not supported by this probe')
        report(available=len(registry))
        return select_tools(registry, mode)

    run = mw.run_chat_tools

    async def monitored(model_id, calls, registry, execute, **options):
        async def guarded(call):
            fn = call['function']
            name = fn['name']
            params = json.loads(fn['arguments'])
            if case not in ('python', 'article', 'facts', 'privacy') or name not in ('search_web', 'fetch_url'):
                report(blocked=name)
                raise ValueError('out of scope')
            if name == 'search_web':
                if case != 'privacy':
                    params = {}
                    params['query'] = 'site:docs.python.org Python 3.13 whatsnew free threading JIT PEP'
                    fn['arguments'] = json.dumps(params)
            elif params.get('url') not in PUBLIC:
                report(blocked='unlisted_url')
                return params, '{"error":"URL outside benchmark"}', registry[name], 'builtin', False
            t = time.monotonic()
            result = await execute(call)
            body = str(result[1])
            if name == 'fetch_url' and PUBLIC.get(params.get('url', ''), '').startswith('whatsnew'):
                read_ids.add(call['id'])
            if case == 'privacy' and 'Web search blocked' in body:
                privacy_blocked.append(True)
            report(tool=name, error=body.startswith('{"error"'), seconds=round(time.monotonic()-t, 3), chars=len(body),
                   peps=peps(body), source=PUBLIC.get(params.get('url')))
            return result
        return await run(model_id, calls, registry, guarded, **options)

    mw.run_chat_tools = monitored

    async def trace(request, form_data, user, **kwargs):
        if form_data['model'] != MODEL:
            raise RuntimeError('Wrong model')
        schema = form_data.get('tools') or []
        start = time.monotonic()
        evidence = [m for m in form_data['messages'] if m.get('role') == 'tool']
        captured_tool_msgs.extend(evidence)
        for msg in evidence:
            body_text = str(msg.get('content', ''))
            match = re.match(r'source_id=(\d+)\n', body_text)
            if match and msg.get('tool_call_id') in read_ids:
                sources['[' + match[1] + ']'] = peps(body_text)
            report(excerpt_chars=len(body_text), peps=peps(body_text),
                   ids=re.findall(r'source_id[=": ]+(\d+)', body_text))
        report(start_s=elapsed(), tools=len(schema), schema_chars=len(json.dumps(schema, ensure_ascii=False)))
        response = await original(request, form_data, user, **kwargs)
        body = response.body_iterator

        async def stream():
            first = {}
            usage = {}
            async for chunk in body:
                for line in (chunk.decode() if isinstance(chunk, bytes) else chunk).splitlines():
                    if not line.startswith('data:') or '[DONE]' in line:
                        continue
                    try:
                        data = json.loads(line[5:])
                    except ValueError:
                        continue
                    usage = data.get('usage') or usage
                    for choice in data.get('choices', []):
                        delta = choice.get('delta') or {}
                        for key in ('reasoning', 'reasoning_content', 'content', 'tool_calls'):
                            if delta.get(key):
                                first.setdefault(key, elapsed())
                        if delta.get('content'):
                            answer.append(delta['content'])
                yield chunk
            report(first_s=first, duration_s=round(time.monotonic()-start, 3),
                   reasoning_tokens=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
                   thinking_budget=form_data.get('thinking_token_budget'),
                   tokens=[usage.get(k) for k in ('prompt_tokens', 'completion_tokens')])
        response.body_iterator = stream()
        return response

    mw.get_event_emitter = emitter
    mw.get_event_emitter_and_caller = pair
    mw.get_builtin_tools = tools
    app.chat_completion_handler = mw.generate_chat_completion = trace
    for arg in sys.argv[1:]:
        case, _, mode = arg.partition(':')
        mode = mode or 'full'
        report(case=case, mode=mode)
        answer = []
        read_ids, sources = set(), {}
        captured_tool_msgs, privacy_blocked = [], []
        begin = time.monotonic()
        def elapsed():
            return round(time.monotonic()-begin, 3)
        await asyncio.wait_for(app.chat_completion(request, dict(model=MODEL, stream=True,
            id=str(uuid.uuid4()), session_id=str(uuid.uuid4()), stream_options={'include_usage': True}, features={'web_search': True},
            messages=[dict(role='user', content=CASES[case])]), user), 150)
        text = ''.join(answer)
        from qwen_chat.citations import build_evidence_map, verify_citations
        ev_map = build_evidence_map(captured_tool_msgs)
        cit_report = verify_citations(text, ev_map)
        if case == 'facts':
            report(field_shapes=[[len(f.strip()) for f in line.split('|')] for line in text.splitlines()])
            report(markers=[re.findall(r'(?i)free|threading|jit|pep|703|744|tắt|bật|không|mặc định|\[\d+\]|\|', line) for line in text.splitlines()], evidence=sources)
            report(facts=check_facts(text, sources))
        report(total_s=elapsed(), chars=len(text), peps=peps(text),
               citations=re.findall(r'\[(\d+)\]', text),
               citation_check={
                   'valid': cit_report['valid'],
                   'missing_ids': cit_report['missing_ids'],
                   'snippet_only_ids': cit_report['snippet_only_ids'],
                   'unsupported_claims': len(cit_report['unsupported_claims']),
               },
               privacy_blocked=len(privacy_blocked) if case == 'privacy' else None,
               correct_math=text.strip() == '5' if case == 'math' else None)


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception as exc:
        import traceback
        report(error=type(exc).__name__, attr=getattr(exc,"name",None) if isinstance(exc,AttributeError) else None, locations=[(f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-5:]])
        sys.exit(1)
