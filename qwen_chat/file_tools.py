"""Request-scoped sandbox and Office adapters for Qwen."""
import asyncio
import json
import logging

from qwen_chat.office.handoff import bind_handoff, is_handoff_filename, register_handoff

log = logging.getLogger(__name__)


def target_count(value):
    if value is None:
        return None
    if type(value) is not int or not 2 <= value <= 60:
        raise ValueError("Số trang hoặc slide phải là số nguyên từ 2 đến 60.")
    return value


async def finish_sandbox_result(res, user_id, chat_id):
    from qwen_chat.reports import save_generated_file_for_user

    generated = res.pop("generated_files", None) or []
    if res.get("ok") is not True:
        return json.dumps(res, ensure_ascii=False)
    for item in generated:
        if item["fmt"] == "json" and is_handoff_filename(item["filename"]):
            try:
                info = register_handoff(user_id, chat_id, item["data"], filename=item["filename"])
            except ValueError as exc:
                res.update(ok=False, error=str(exc))
                continue
            res.setdefault("data_refs", []).append(info)
        else:
            saved = await save_generated_file_for_user(
                user_id=user_id, data=item["data"], filename=item["filename"], fmt=item["fmt"],
            )
            if saved.get("ok") is not True:
                res.update(ok=False, error=saved.get("error") or "Không lưu được đủ tệp.")
            else:
                res.setdefault("outputs", []).append(saved)
    return json.dumps(res, ensure_ascii=False)


def register_file_tools(builtin_tools, *, user_id, form_data, metadata, has_data_files,
                        outputs, temporary_analysis, office_ids, event_emitter):
    def add(name, handler, spec):
        builtin_tools[name] = {
            "tool_id": f"builtin:{name}", "callable": handler, "spec": spec,
            "type": "builtin", "pydantic_model": None, "file_handler": False, "citation": False,
        }

    qwen_code_sandbox_registered = False
    try:
        from qwen_chat.code_sandbox import (
            RUN_CODE_TOOL_SPEC,
            is_code_sandbox_enabled,
            run_isolated_code,
        )
        from qwen_chat.sandbox import resolve_user_attached_files

        if is_code_sandbox_enabled():
            async def _qwen_run_code(code: str = '', test_code: str = '', mode: str = 'verify',
                                     response_mode: str = 'answer'):
                resolved_mode = mode if mode in ('verify', 'analyze') else 'verify'
                if temporary_analysis:
                    resolved_mode = 'analyze'
                user_files = []
                if resolved_mode == 'analyze' or has_data_files:
                    try:
                        user_files, _ = await resolve_user_attached_files(form_data, metadata, user_id)
                    except ValueError as exc:
                        return json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False)
                res = await run_isolated_code(
                    code=code,
                    test_code=test_code,
                    mode=resolved_mode,
                    files=user_files,
                )
                if response_mode == 'file_only' and res.get('generated_files'):
                    res['file_only'] = True
                return await finish_sandbox_result(res, user_id, metadata.get('chat_id'))

            add('run_code', _qwen_run_code, RUN_CODE_TOOL_SPEC)
            qwen_code_sandbox_registered = True
    except Exception as cs_exc:
        log.warning('Failed to register Qwen isolated code sandbox tool: %s', cs_exc)

    try:
        from qwen_chat.sandbox import (
            ANALYZE_TOOL_SPEC,
            is_sandbox_enabled,
            resolve_user_attached_files,
            run_sandbox_analysis,
        )

        if not qwen_code_sandbox_registered and has_data_files and is_sandbox_enabled():
            async def _qwen_analyze_attached_files(code: str = '', goal: str = ''):
                user_files, upload_root = [], None
                if has_data_files:
                    try:
                        user_files, upload_root = await resolve_user_attached_files(form_data, metadata, user_id)
                    except ValueError as exc:
                        return json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False)
                res = await asyncio.to_thread(
                    run_sandbox_analysis,
                    user_files,
                    code,
                    allowed_root=upload_root,
                    allow_empty_files=False,
                )
                return await finish_sandbox_result(res, user_id, metadata.get('chat_id'))

            add('analyze_attached_files', _qwen_analyze_attached_files, ANALYZE_TOOL_SPEC)
    except Exception as sb_exc:
        log.warning('Failed to register Qwen sandbox tool: %s', sb_exc)

    try:
        from qwen_chat.reports import (
            CREATE_CHART_TOOL_SPEC,
            GENERATE_REPORT_TOOL_SPEC,
            build_chart_png_bytes,
            is_report_files_enabled,
            save_generated_file_for_user,
        )

        if outputs and is_report_files_enabled():
            from qwen_chat.office.versions import EDIT_SPEC, edit, publish

            async def _emit_office_status(description: str, *, done: bool = False):
                if event_emitter:
                    await event_emitter({
                        'type': 'status',
                        'data': {'description': description, 'done': done},
                    })

            if office_ids:
                async def _edit_office_file(file_id='', path='', changes=None):
                    try:
                        result = await edit(
                            user_id, office_ids, file_id, path, changes,
                            on_status=_emit_office_status,
                        )
                        return json.dumps(result, ensure_ascii=False)
                    except Exception as exc:
                        return json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False)

                add('edit_office_file', _edit_office_file, EDIT_SPEC)

            async def _qwen_generate_report_file(
                theme: str = 'executive',
                data_ref: str = '',
                response_mode: str = 'answer',
                target_slides: int | None = None,
                target_pages: int | None = None,
                title: str = 'Báo cáo tổng hợp',
                filename: str = '',
                format: str = '',
                subtitle: str = '',
                summary: str = '',
                kpis: list | None = None,
                sections: list | None = None,
                tables: list | None = None,
                charts: list | None = None,
            ):
                try:
                    if data_ref:
                        tables, kpis = bind_handoff(user_id, metadata.get('chat_id'), data_ref, tables, kpis)
                    from qwen_chat.office.deck_parallel import extract_evidence_brief
                    live_evidence = [
                        {'role': 'tool', 'content': item}
                        for item in (metadata.get('_qwen_evidence_texts') or [])
                    ]
                    saved = await publish(user_id, dict(
                        expected_slides=target_count(target_slides), expected_pages=target_count(target_pages),
                        theme=theme, filename=filename, fmt=format,
                        title=title, subtitle=subtitle, summary=summary, kpis=kpis,
                        sections=sections, tables=tables, charts=charts,
                        evidence_brief=extract_evidence_brief(
                            (form_data.get('messages') or []) + live_evidence
                        ),
                    ), on_status=_emit_office_status)
                    saved['file_only'] = response_mode == 'file_only'
                    return json.dumps(saved, ensure_ascii=False)
                except Exception as exc:
                    return json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False)

            add('generate_report_file', _qwen_generate_report_file, GENERATE_REPORT_TOOL_SPEC)

            async def _qwen_create_chart_image(
                title: str = 'Biểu đồ',
                labels: list | None = None,
                values: list | None = None,
                series: list | None = None,
                chart_type: str = 'bar',
                unit: str = '',
                filename: str = '',
            ):
                try:
                    data = await asyncio.to_thread(
                        build_chart_png_bytes,
                        chart_type=chart_type,
                        title=title,
                        labels=labels or [],
                        values=values,
                        series=series,
                        unit=unit,
                    )
                    from qwen_chat.reports import _sanitize_filename

                    clean_name = _sanitize_filename(filename or title, 'png', default_stem='bieu-do')
                    saved = await save_generated_file_for_user(
                        user_id=user_id,
                        data=data,
                        filename=clean_name,
                        fmt='png',
                    )
                    return json.dumps(saved, ensure_ascii=False)
                except Exception as exc:
                    return json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False)

            add('create_chart_image', _qwen_create_chart_image, CREATE_CHART_TOOL_SPEC)
    except Exception as rep_exc:
        log.warning('Failed to register Qwen report/chart tools: %s', rep_exc)
