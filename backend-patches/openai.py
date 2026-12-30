from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import time
import unicodedata
from typing import Optional
from urllib.parse import quote, urlparse

import aiofiles
import aiohttp
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    StreamingResponse,
)
from open_webui.config import (
    CACHE_DIR,
)
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import (
    AIOHTTP_CLIENT_SESSION_SSL,
    AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST,
    BYPASS_MODEL_ACCESS_CONTROL,
    ENABLE_FORWARD_USER_INFO_HEADERS,
    ENABLE_OPENAI_API_PASSTHROUGH,
    MODELS_CACHE_TTL,
    REDIS_KEY_PREFIX,
)
from open_webui.events import EVENTS, publish_event, publish_model_provider_request_failed
from open_webui.internal.db import get_async_session
from open_webui.models.access_grants import AccessGrants
from open_webui.models.chats import Chats
from open_webui.models.config import Config
from open_webui.models.groups import Groups
from open_webui.models.models import Models
from open_webui.utils.tether import RelayClient, get_tether_connections
from open_webui.models.users import UserModel
from open_webui.socket.utils import RedisDict
from open_webui.utils.access_control import check_model_access, get_model_info, has_connection_access, has_permission
from open_webui.utils.anthropic import ANTHROPIC_VERSION, get_anthropic_models, is_anthropic_url, strip_cache_control
from open_webui.utils.audit import set_audit_model
from open_webui.utils.auth import get_admin_user, get_verified_user
from open_webui.utils.cache import cached
from open_webui.utils.headers import bearer_auth_header, get_headers_and_cookies, include_user_info_headers


async def get_image_base64_from_url(*args, **kwargs):
    from open_webui.utils.files import get_image_base64_from_url as _get_image_base64_from_url

    return await _get_image_base64_from_url(*args, **kwargs)
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import convert_logit_bias_input_to_json, get_provider_function, merge_tool_call_batches
from open_webui.utils.model_ids import strip_provider_model_prefix
from open_webui.utils.payload import (
    apply_model_params_to_body_openai,
    apply_system_prompt_to_body,
)
from open_webui.utils.response import convert_responses_usage_to_chat_completions, get_responses_finish_reason
from open_webui.utils.session_pool import (
    cleanup_response,
    get_client_timeout,
    get_session,
    stream_wrapper,
)
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)


# Utility functions
# Let the responses returned through this gate be worth
# the question that summoned them.

# Headers that become stale after aiohttp auto-decompresses the upstream
# response body.  Forwarding them verbatim causes desktop / programmatic
# clients to attempt decompression of an already-decoded payload, resulting
# in ZlibError.  See https://github.com/aio-libs/aiohttp/issues/4462.
# Also drop server and date: uvicorn adds its own and forwarding both duplicates them.
_STRIP_PROXY_HEADERS = frozenset({'content-encoding', 'content-length', 'transfer-encoding', 'server', 'date'})
_MODEL_LIST_TIMEOUT = aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST)
_UNSUPPORTED_OPENAI_MODEL_KEYWORDS = ('babbage', 'dall-e', 'davinci', 'embedding', 'tts', 'whisper')
_GPT_IMAGE_MODEL = os.getenv('HTMP_OPENAI_IMAGE_MODEL', 'gpt-image-1.5')
_IMAGE_ACTION_PATTERN = re.compile(r'\b(?:tao|ve|sua|chinh|mo rong|doi|generate|create|draw|edit)\b', re.IGNORECASE)
_IMAGE_NOUN_PATTERN = re.compile(r'\b(?:anh|hinh|image)\b', re.IGNORECASE)
BASE_MODELS_CACHE_KEY = f'{REDIS_KEY_PREFIX}:models:base'


def _clean_proxy_headers(raw_headers) -> dict:
    """Return a copy of *raw_headers* without the encoding, server and date headers."""
    return {k: v for k, v in raw_headers.items() if k.lower() not in _STRIP_PROXY_HEADERS}


def _content_as_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(
            str(part.get('text', ''))
            for part in content
            if isinstance(part, dict) and part.get('type') in ('text', 'input_text')
        )
    return ''


def _chat_requests_image(messages: list[dict], user_prompt: str | None = None) -> bool:
    """Recognize image intent in the actual prompt, before file/RAG context."""
    if not isinstance(messages, list):
        return False
    latest_user_message = next(
        (message for message in reversed(messages) if isinstance(message, dict) and message.get('role') == 'user'),
        None,
    )
    if latest_user_message is None:
        return False
    text = user_prompt if isinstance(user_prompt, str) else _content_as_text(latest_user_message.get('content'))
    text = ''.join(char for char in unicodedata.normalize('NFD', text) if not unicodedata.combining(char))
    if _IMAGE_ACTION_PATTERN.search(text) and _IMAGE_NOUN_PATTERN.search(text):
        return True

    # A short follow-up such as "sửa cho t đi" refers to the image already in
    # this conversation. Do not let old image context hijack a new document task.
    if len(text.strip()) > 60 or not _IMAGE_ACTION_PATTERN.search(text):
        return False
    if re.search(r'\b(?:excel|word|pdf|file|bang|bao cao|tai lieu|code)\b', text, re.IGNORECASE):
        return False
    for message in reversed(messages[:-1]):
        if not isinstance(message, dict) or message.get('role') != 'user':
            continue
        previous = _content_as_text(message.get('content'))
        previous = ''.join(char for char in unicodedata.normalize('NFD', previous) if not unicodedata.combining(char))
        if _IMAGE_NOUN_PATTERN.search(previous):
            return True
    return False


def _add_gpt_image_tool(payload: dict, user: UserModel, metadata: dict | None = None) -> tuple[dict, bool]:
    """Expose GPT Image only to public GPT Responses requests, never local vLLM."""
    messages = payload.get('messages', [])
    image_requested = _chat_requests_image(messages, (metadata or {}).get('user_prompt'))
    if not image_requested:
        return payload, False

    # The image tool is intentionally scoped to an explicit request in the
    # current user message. Leaving it available in every GPT turn lets old
    # image context turn unrelated Excel/document work into a new image.
    tools = list(payload.get('tools') or [])
    if not any(isinstance(tool, dict) and tool.get('type') == 'image_generation' for tool in tools):
        tools.append({'type': 'image_generation', 'model': _GPT_IMAGE_MODEL, 'action': 'auto'})
    payload['tools'] = tools
    payload['tool_choice'] = {'type': 'image_generation'}
    identity = str(getattr(user, 'id', '') or getattr(user, 'email', ''))
    if identity:
        payload['safety_identifier'] = hashlib.sha256(identity.encode()).hexdigest()
    return payload, True


_WEB_SEARCH_INTENT_PATTERN = re.compile(
    r'\b(?:today|tonight|latest|current|currently|recent|news|breaking|this week|this month|right now|'
    r'hom nay|hien nay|hien tai|moi nhat|tin tuc|thoi su|cap nhat|dang dien ra|gia hien tai|'
    r'ty gia|thoi tiet|lich thi dau|ket qua hom nay)\b',
    re.IGNORECASE,
)


def _gpt_request_needs_web_search(payload: dict, metadata: dict | None) -> bool:
    features = (metadata or {}).get('features') or payload.get('features') or {}
    if isinstance(features, dict) and features.get('web_search'):
        return True
    messages = payload.get('messages') or []
    prompt = next((m.get('content', '') for m in reversed(messages) if m.get('role') == 'user'), '')
    if isinstance(prompt, list):
        prompt = ' '.join(str(part.get('text', '')) for part in prompt if isinstance(part, dict))
    prompt = ''.join(
        char for char in unicodedata.normalize('NFD', str(prompt)) if not unicodedata.combining(char)
    )
    return bool(_WEB_SEARCH_INTENT_PATTERN.search(prompt))


def _add_gpt_web_search_tool(payload: dict) -> dict:
    """Add hosted web search when the user asks for current information or enables search."""
    tools = list(payload.get('tools') or [])
    if not any(isinstance(tool, dict) and tool.get('type') in {'web_search', 'web_search_preview'} for tool in tools):
        tools.append({'type': 'web_search', 'search_context_size': 'medium'})
    payload['tools'] = tools
    # Responses SSE events are not Chat Completions chunks. Convert the completed
    # response so Open WebUI can render the text and the source links normally.
    payload['stream'] = False
    return payload


async def _attach_requested_image(payload: dict, metadata: dict | None, user: UserModel) -> bool:
    """Bridge current chat uploads into the final GPT image-edit request."""
    messages = payload.get('messages') or []
    current_user = next((m for m in reversed(messages) if m.get('role') == 'user'), None)
    if current_user is None:
        return False

    content = current_user.get('content', '')
    parts = [{'type': 'text', 'text': content}] if isinstance(content, str) and content else list(content) if isinstance(content, list) else []
    for part in parts:
        if not isinstance(part, dict) or part.get('type') != 'image_url':
            continue
        image_url = part.get('image_url') or {}
        url = image_url.get('url') if isinstance(image_url, dict) else image_url
        if isinstance(url, str) and url.startswith('data:image/'):
            return True
        if isinstance(url, str) and url:
            image_data = await get_image_base64_from_url(url, user=user)
            if image_data and image_data.startswith('data:image/'):
                part['image_url'] = {'url': image_data}
                current_user['content'] = parts
                return True

    async def attach_from_files(files: list) -> bool:
        for file in files:
            if not isinstance(file, dict):
                continue
            mime = file.get('content_type') or ((file.get('file') or {}).get('meta') or {}).get('content_type') or ''
            if file.get('type') != 'image' and not mime.startswith('image/'):
                continue
            file_url = file.get('url') or file.get('id') or (file.get('file') or {}).get('id')
            if not file_url:
                continue
            image_data = await get_image_base64_from_url(file_url, user=user)
            if image_data and image_data.startswith('data:image/'):
                non_image_parts = [part for part in parts if not isinstance(part, dict) or part.get('type') != 'image_url']
                current_user['content'] = [*non_image_parts, {'type': 'image_url', 'image_url': {'url': image_data}}]
                return True
        return False

    async def attach_from_assistant_message(message: dict) -> bool:
        """Reuse a generated image from an earlier assistant turn in this chat."""
        candidates = []
        for file in message.get('files') or []:
            if isinstance(file, dict):
                candidates.append(file.get('url') or file.get('id'))

        content = message.get('content')
        if isinstance(content, str):
            candidates.extend(re.findall(r'!\[[^\]]*\]\(([^)\s]+)', content))
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get('type') in ('image_url', 'input_image'):
                    image_url = part.get('image_url') or part.get('url')
                    if isinstance(image_url, dict):
                        image_url = image_url.get('url')
                    candidates.append(image_url)

        for output_item in message.get('output') or []:
            if not isinstance(output_item, dict):
                continue
            for part in output_item.get('content') or []:
                if not isinstance(part, dict):
                    continue
                if part.get('type') in ('image_url', 'input_image'):
                    image_url = part.get('image_url') or part.get('url')
                    if isinstance(image_url, dict):
                        image_url = image_url.get('url')
                    candidates.append(image_url)
                elif part.get('type') in ('text', 'output_text', 'input_text'):
                    candidates.extend(re.findall(r'!\[[^\]]*\]\(([^)\s]+)', part.get('text') or ''))

        for url in candidates:
            if not isinstance(url, str) or not url:
                continue
            if url.startswith('data:image/'):
                image_data = url
            else:
                # Only reuse images stored by Open WebUI. This avoids fetching
                # arbitrary URLs embedded in an assistant message.
                path = urlparse(url).path
                if '/api/v1/files/' not in path:
                    continue
                image_data = await get_image_base64_from_url(url, user=user)
            if image_data and image_data.startswith('data:image/'):
                current_user['content'] = [
                    *parts,
                    {'type': 'image_url', 'image_url': {'url': image_data}},
                ]
                return True
        return False

    metadata = metadata or {}
    user_message = metadata.get('user_message') or {}
    if await attach_from_files([*(user_message.get('files') or []), *(metadata.get('files') or [])]):
        return True

    # The current turn may say only "edit it". Reuse the nearest earlier image
    # on this branch, with the normal file ownership check in the resolver.
    for message in reversed(messages[:-1]):
        if isinstance(message, dict) and message.get('role') == 'assistant':
            if await attach_from_assistant_message(message):
                return True
        if not isinstance(message, dict) or message.get('role') != 'user':
            continue
        previous_parts = message.get('content')
        if isinstance(previous_parts, list):
            for part in reversed(previous_parts):
                if not isinstance(part, dict) or part.get('type') != 'image_url':
                    continue
                image_url = part.get('image_url') or {}
                url = image_url.get('url') if isinstance(image_url, dict) else image_url
                if isinstance(url, str) and url:
                    image_data = url if url.startswith('data:image/') else await get_image_base64_from_url(url, user=user)
                    if image_data and image_data.startswith('data:image/'):
                        current_user['content'] = [*parts, {'type': 'image_url', 'image_url': {'url': image_data}}]
                        return True

    chat_id = metadata.get('chat_id')
    current_id = user_message.get('id') or metadata.get('user_message_id')
    if chat_id and current_id and await Chats.is_chat_owner(chat_id, user.id):
        messages_map = await Chats.get_messages_map_by_chat_id(chat_id) or {}
        cursor = (messages_map.get(current_id) or {}).get('parentId')
        seen = set()
        while cursor and cursor not in seen:
            seen.add(cursor)
            message = messages_map.get(cursor) or {}
            if message.get('role') == 'assistant' and await attach_from_assistant_message(message):
                return True
            if message.get('role') == 'user' and await attach_from_files(message.get('files') or []):
                return True
            cursor = message.get('parentId')
    return False


async def _normalize_responses_image_inputs(payload: dict, user: UserModel) -> None:
    """Resolve Open WebUI's private file links before sending Responses input."""
    for message in payload.get('messages') or []:
        if not isinstance(message, dict) or message.get('role') != 'user':
            continue
        content = message.get('content')
        if not isinstance(content, list):
            continue

        normalized = []
        for part in content:
            if not isinstance(part, dict) or part.get('type') != 'image_url':
                normalized.append(part)
                continue

            image_ref = part.get('image_url') or {}
            url = image_ref.get('url') if isinstance(image_ref, dict) else image_ref
            if not isinstance(url, str) or not url:
                log.warning('Skipping an image input with an empty URL')
                continue

            if url.startswith('data:image/') and ';base64,' in url:
                normalized.append(part)
                continue

            parsed = urlparse(url)
            path = parsed.path or url
            file_id = None
            if '/api/v1/files/' in path:
                file_id = path.split('/api/v1/files/', 1)[1].split('/', 1)[0]
            elif parsed.scheme not in ('http', 'https') or not parsed.netloc:
                # Bare Open WebUI file IDs are also accepted by its resolver.
                file_id = url

            if file_id:
                image_data = await get_image_base64_from_url(file_id, user=user)
                if image_data and image_data.startswith('data:image/') and ';base64,' in image_data:
                    normalized.append({'type': 'image_url', 'image_url': {'url': image_data}})
                    continue
                log.warning('Skipping an unresolved Open WebUI image attachment')
                continue

            if parsed.scheme in ('http', 'https') and parsed.netloc and not any(c.isspace() for c in url):
                normalized.append(part)
                continue

            log.warning('Skipping an image input with an invalid URL format')

        message['content'] = normalized


async def send_get_request(
    request: Request = None,
    url=None,
    key=None,
    user: UserModel = None,
    config=None,
):
    try:
        session = await get_session()
        if request and config:
            headers, cookies = await get_headers_and_cookies(request, url, key, config, user=user)
        else:
            headers = {
                **({'Authorization': f'Bearer {key}'} if key else {}),
            }
            cookies = None

            if ENABLE_FORWARD_USER_INFO_HEADERS and user:
                headers = include_user_info_headers(headers, user, request=request)

        async with session.get(
            url,
            headers=headers,
            cookies=cookies,
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
            timeout=_MODEL_LIST_TIMEOUT,
        ) as response:
            return await response.json(loads=JSONCodec.loads)
    except Exception as e:
        # Handle connection error here
        log.error(f'Connection error: {e}')
        return None


async def get_models_request(
    request: Request = None,
    url=None,
    key=None,
    user: UserModel = None,
    config=None,
):
    if is_anthropic_url(url):
        return await get_anthropic_models(url, key, user=user)
    return await send_get_request(request, f'{url}/models', key, user=user, config=config)


def openai_reasoning_model_handler(payload):
    """
    Handle reasoning model specific parameters
    """
    if 'max_tokens' in payload:
        # Convert "max_tokens" to "max_completion_tokens" for all reasoning models
        payload['max_completion_tokens'] = payload['max_tokens']
        del payload['max_tokens']

    # Handle system role conversion based on model type
    if payload['messages'][0]['role'] == 'system':
        model_lower = payload['model'].lower()
        # Legacy models use "user" role instead of "system"
        if model_lower.startswith('o1-mini') or model_lower.startswith('o1-preview'):
            payload['messages'][0]['role'] = 'user'
        else:
            payload['messages'][0]['role'] = 'developer'

    return payload


# API routes

router = APIRouter()


class ERPIncidentReportForm(BaseModel):
    chat_id: Optional[str] = ''
    message_id: Optional[str] = ''
    question: Optional[str] = ''
    answer: Optional[str] = ''
    note: Optional[str] = ''


@router.post('/erp-incidents/report')
async def report_erp_incident(
    form_data: ERPIncidentReportForm,
    user=Depends(get_verified_user)
):
    from erp_ai.incident_log import record
    user_id = user.id if user else ''
    chat_id = form_data.chat_id or ''
    stage = 'user_report'
    code = 'user_flagged_wrong'
    
    chat_excerpt = json.dumps({
        'question': form_data.question or '',
        'answer': form_data.answer or '',
        'note': form_data.note or '',
        'message_id': form_data.message_id or ''
    }, ensure_ascii=False)
    
    record(user_id=user_id, chat_id=chat_id, stage=stage, code=code, chat_excerpt=chat_excerpt)
    return {'status': True, 'message': 'Đã ghi nhận báo cáo sự cố thành công.'}


@router.get('/erp-incidents')
async def erp_incidents(limit: int = 100, user=Depends(get_admin_user)):
    """Operational ERP events and user-reported issues."""
    from erp_ai.incident_log import list_incidents
    from open_webui.models.users import Users
    events = list_incidents(limit)
    for event in events:
        account = await Users.get_user_by_id(event['user_id']) if event['user_id'] else None
        event['user_name'] = account.name if account else ('Hệ thống (Kiểm thử / CLI)' if not event['user_id'] else event['user_id'])
        if not event.get('chat_id'):
            event['chat_id'] = 'Kiểm thử nội bộ'
    return {'events': events}


@router.get('/erp-incidents-page')
async def erp_incidents_page():
    # The document contains no event data. The API itself requires admin auth.
    from fastapi.responses import HTMLResponse
    import erp_ai
    from pathlib import Path
    return HTMLResponse((Path(erp_ai.__file__).parent / 'incidents_page.html').read_text(encoding='utf-8'))


LLAMACPP_LOADED_STATES = {'loaded', 'sleeping'}
LLAMACPP_UNLOADED_STATES = {'loading', 'unloaded'}
MODEL_MANAGEMENT_ENDPOINTS = {
    'llama.cpp': {
        'list': '/models',
        'download': '/models',
        'delete': '/models',
        'load': '/models/load',
        'unload': '/models/unload',
        'sse': '/models/sse',
    },
    'lmstudio': {
        'list': '/api/v1/models',
        'download': '/api/v1/models/download',
        'download_status': '/api/v1/models/download/status/{job_id}',
        'load': '/api/v1/models/load',
        'unload': '/api/v1/models/unload',
    },
}


def get_model_management_root_url(url: str, provider: str) -> str:
    root_url = url.rstrip('/')
    if provider in ('llama.cpp', 'lmstudio'):
        for suffix in ('/api/v1', '/api/v0', '/v1'):
            if root_url.endswith(suffix):
                return root_url.removesuffix(suffix)

    return root_url


def get_provider_model_loaded_state(model: dict, provider: str, manual_model_ids: bool = False) -> bool | None:
    if provider == 'lmstudio':
        if model.get('loaded_instances'):
            return True

        state = model.get('state')
        if state == 'loaded':
            return True
        if state == 'not-loaded':
            return False

        return None

    if provider != 'llama.cpp':
        return None

    status = model.get('status')
    if isinstance(status, dict):
        value = status.get('value')
        if value in LLAMACPP_LOADED_STATES:
            return True
        if value in LLAMACPP_UNLOADED_STATES:
            return False

    if not manual_model_ids and 'status' not in model:
        return True

    return None


OPENAI_CONFIG_KEYS = {
    'ENABLE_OPENAI_API': 'openai.enable',
    'OPENAI_API_BASE_URLS': 'openai.api_base_urls',
    'OPENAI_API_KEYS': 'openai.api_keys',
    'OPENAI_API_CONFIGS': 'openai.api_configs',
}


async def get_openai_config() -> dict:
    values = await Config.get_many(*OPENAI_CONFIG_KEYS.values())
    return {field: values[storage_key] for field, storage_key in OPENAI_CONFIG_KEYS.items() if storage_key in values}


async def get_openai_runtime_config() -> tuple[bool, list[str], list[str], dict]:
    values = await Config.get_many('openai.enable', 'openai.api_base_urls', 'openai.api_keys', 'openai.api_configs')
    return (
        values.get('openai.enable'),
        values.get('openai.api_base_urls') or [],
        values.get('openai.api_keys') or [],
        values.get('openai.api_configs') or {},
    )


async def normalize_openai_api_keys(api_base_urls: list[str], api_keys: list[str]) -> list[str]:
    if len(api_keys) > len(api_base_urls):
        api_keys = api_keys[: len(api_base_urls)]
    elif len(api_keys) < len(api_base_urls):
        api_keys = [*api_keys, *([''] * (len(api_base_urls) - len(api_keys)))]

    await Config.upsert({'openai.api_keys': api_keys})
    return api_keys


async def get_openai_connection(idx: int) -> tuple[str, str, dict]:
    _, api_base_urls, api_keys, api_configs = await get_openai_runtime_config()
    url = api_base_urls[idx]
    key = api_keys[idx]
    api_config = api_configs.get(str(idx), api_configs.get(url, {}))
    return url, key, api_config


def _is_openai_public_endpoint(url: str) -> bool:
    """Return true only for the public OpenAI API, never local providers."""
    try:
        return (urlparse(url).hostname or '').lower() == 'api.openai.com'
    except (TypeError, ValueError):
        return False


def _get_user_openai_api_key(url: str, user: UserModel | None) -> str | None:
    """Resolve a server-side OpenAI key for an authenticated WebUI user.

    ``HTMP_OPENAI_USER_KEY_MAP`` is a JSON object keyed by user email address,
    employee code (mã nhân viên, e.g. HP0001, HP4729), or user ID.
    Lookup is case-insensitive and matches username, email, or user ID.
    It remains in the container environment, rather than in WebUI's
    client-visible connection configuration or SQLite settings.
    """
    if user is None or not _is_openai_public_endpoint(url):
        return None

    try:
        raw_map = json.loads(os.getenv('HTMP_OPENAI_USER_KEY_MAP', '{}'))
    except json.JSONDecodeError:
        log.error('HTMP_OPENAI_USER_KEY_MAP is invalid JSON; denying public OpenAI access')
        return None

    if not isinstance(raw_map, dict):
        log.error('HTMP_OPENAI_USER_KEY_MAP must be a JSON object; denying public OpenAI access')
        return None

    key_map = {
        str(k).strip().lower(): str(v).strip()
        for k, v in raw_map.items()
        if isinstance(v, str) and v.strip()
    }

    candidates = []
    username = getattr(user, 'username', None)
    if isinstance(username, str) and username.strip():
        candidates.append(username.strip().lower())

    email = getattr(user, 'email', None)
    if isinstance(email, str) and email.strip():
        candidates.append(email.strip().lower())

    user_id = getattr(user, 'id', None)
    if isinstance(user_id, str) and user_id.strip():
        candidates.append(user_id.strip().lower())

    for candidate in candidates:
        if candidate in key_map:
            return key_map[candidate]

    return None


def openai_key_for_user(url: str, key: str, user: UserModel | None) -> str:
    """Share the same public-provider policy across chat, images and passthrough."""
    if not _is_openai_public_endpoint(url):
        return key

    user_key = _get_user_openai_api_key(url, user)
    if not user_key:
        # Never fall back to the connection's bootstrap key: doing so would
        # make an unmapped user consume another project's budget.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='This user is not configured for the OpenAI provider.',
        )
    return user_key


async def get_openai_connection_for_user(idx: int, user: UserModel | None) -> tuple[str, str, dict]:
    """Get an upstream connection, enforcing a mapped key for public OpenAI."""
    url, key, api_config = await get_openai_connection(idx)
    return url, openai_key_for_user(url, key, user), api_config


@cached(ttl=MODELS_CACHE_TTL, key_builder=lambda _func, user: f'openai_tether_models_{user.id}')
async def get_tether_models(user) -> dict[str, dict]:
    """Models of the OpenAI-compatible connections the user added in Tether, listed through it."""

    async def fetch(presence, item) -> list[dict]:
        base_url = f'tether://{presence["connection_id"]}'
        async with RelayClient(user.id, item['service'], timeout=10) as client:
            async with client.get(f'{base_url}/models') as response:
                if response.status >= 400:
                    raise RuntimeError(f'HTTP {response.status}')
                ids = [model['id'] for model in (await response.json()).get('data', []) if model.get('id')]
        return [
            {
                'id': model_id,
                'name': model_id,
                'object': 'model',
                'created': int(time.time()),
                'owned_by': 'openai',
                'connection_type': 'local',
                'tags': [{'name': f'{presence["name"]} · {item["name"]}'}],
                'owner_id': user.id,
                'base_url': base_url,
                'service': item['service'],
            }
            for model_id in ids
        ]

    sources = await get_tether_connections(user.id, 'openai')
    results = await asyncio.gather(*(fetch(*source) for source in sources), return_exceptions=True)
    models = {}
    for (presence, item), result in zip(sources, results):
        if isinstance(result, BaseException):
            log.info('Could not list models from %s on %s: %s', item['name'], presence['name'], result)
            continue
        for model in result:
            models.setdefault(model['id'], model)
    return models


async def get_tether_model(request: Request, user, model_id) -> dict | None:
    """The user's own model with this id, unless a shared model already has it."""
    if not user or not isinstance(model_id, str) or request.app.state.MODELS.get(model_id) is not None:
        return None
    return (await get_tether_models(user)).get(model_id)


async def clear_models_cache(request: Request):
    await get_all_models.cache.clear()
    await get_tether_models.cache.clear()
    redis = getattr(request.app.state, 'redis', None)
    if redis is not None:
        await redis.delete(BASE_MODELS_CACHE_KEY)
    request.app.state.BASE_MODELS = []
    request.app.state.OPENAI_MODELS.clear()
    models = getattr(request.app.state, 'MODELS', None)
    if hasattr(models, 'clear'):
        models.clear()
    else:
        request.app.state.MODELS = {}


async def get_model_management_connection(url_idx: int) -> tuple[str, str, dict, str]:
    if not await Config.get('openai.enable'):
        raise HTTPException(status_code=503, detail='OpenAI API is disabled')

    try:
        url, key, api_config = await get_openai_connection(url_idx)
    except IndexError:
        raise HTTPException(status_code=404, detail='Connection not found')

    provider = api_config.get('provider', '')
    if provider not in MODEL_MANAGEMENT_ENDPOINTS:
        raise HTTPException(
            status_code=400,
            detail=f'Provider "{provider or "default"}" does not support model management',
        )

    return get_model_management_root_url(url, provider), key, api_config, provider


def get_model_management_path(provider: str, operation: str, path_params: dict | None = None) -> str:
    try:
        path = MODEL_MANAGEMENT_ENDPOINTS[provider][operation]
    except KeyError:
        raise HTTPException(status_code=400, detail=f'Provider "{provider}" does not support {operation}')

    return path.format(**(path_params or {}))


def get_model_management_payload(provider: str, operation: str, payload: dict | None) -> dict | None:
    if provider == 'lmstudio' and operation == 'unload' and payload:
        return {'instance_id': payload.get('instance_id') or payload.get('model')}

    return payload


async def send_model_management_request(
    request: Request,
    url_idx: int,
    operation: str,
    method: str = 'GET',
    payload: dict | None = None,
    query: dict | None = None,
    path_params: dict | None = None,
    stream: bool = False,
    user: UserModel | None = None,
):
    root_url, key, api_config, provider = await get_model_management_connection(url_idx)
    path = get_model_management_path(provider, operation, path_params=path_params)
    payload = get_model_management_payload(provider, operation, payload)
    headers, cookies = await get_headers_and_cookies(request, root_url, key, api_config, user=user)

    response = None
    streaming = False
    try:
        session = await get_session()
        response = await session.request(
            method,
            f'{root_url}{path}',
            json=payload,
            params=query,
            headers=headers,
            cookies=cookies,
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
            timeout=get_client_timeout(stream=stream),
        )

        if not response.ok:
            try:
                error = await response.json(loads=JSONCodec.loads)
            except Exception:
                error = await response.text()
            raise HTTPException(status_code=response.status, detail=error)

        if stream:
            streaming = True
            return StreamingResponse(
                stream_wrapper(response, passthrough=True),
                status_code=response.status,
                headers=_clean_proxy_headers(response.headers),
            )

        try:
            return await response.json(loads=JSONCodec.loads)
        except Exception:
            return {'success': True}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=response.status if response else 500, detail=str(e))
    finally:
        if not streaming:
            await cleanup_response(response)


async def get_anthropic_request_target(request: Request, form_data: dict, user: UserModel):
    """Resolve the upstream connection, payload and auth headers for a native Anthropic request."""
    requested_model = form_data.get('model')
    if not requested_model:
        raise HTTPException(status_code=400, detail='model is required')

    payload = {**form_data}
    model_id = requested_model
    model_info = await get_model_info(request, model_id)
    await check_model_access(user, model_info, BYPASS_MODEL_ACCESS_CONTROL)

    if model_info and model_info.base_model_id:
        model_id = model_info.base_model_id
        payload['model'] = model_id

    models = request.app.state.OPENAI_MODELS
    if not models or model_id not in models:
        await get_all_models(request, user=user)
        models = request.app.state.OPENAI_MODELS

    model = models.get(model_id)
    if not model or 'urlIdx' not in model:
        raise HTTPException(status_code=404, detail=ERROR_MESSAGES.MODEL_NOT_FOUND())

    url, key, api_config = await get_openai_connection_for_user(model['urlIdx'], user)
    prefix_id = api_config.get('prefix_id')
    payload['model'] = strip_provider_model_prefix(payload['model'], prefix_id)

    headers, cookies = await get_headers_and_cookies(request, url, key, api_config, user=user)

    # Anthropic's native endpoints reject bearer auth, the key belongs in x-api-key.
    if is_anthropic_url(url):
        headers.setdefault('anthropic-version', ANTHROPIC_VERSION)
        if api_config.get('auth_type') in (None, 'bearer'):
            headers.pop('Authorization', None)
            headers.setdefault('x-api-key', key)

    return requested_model, payload, url, key, headers, cookies


async def count_anthropic_tokens(request: Request, form_data: dict, user: UserModel) -> int:
    """Forward an Anthropic token-count request through an OpenAI-compatible connection."""
    requested_model, payload, url, key, headers, cookies = await get_anthropic_request_target(request, form_data, user)
    request_url = f'{url.rstrip("/")}/messages/count_tokens'
    response = None

    try:
        session = await get_session()
        response = await session.request(
            method='POST',
            url=request_url,
            data=JSONCodec.dumps(payload),
            headers=headers,
            cookies=cookies,
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
            timeout=get_client_timeout(),
        )

        try:
            response_data = await response.json(loads=JSONCodec.loads)
        except Exception:
            response_data = await response.text()

        if response.status >= 400:
            await publish_model_provider_request_failed(
                request,
                actor=user,
                provider='openai-compatible',
                base_url=url,
                api_key=key,
                status=response.status,
                requested_model=requested_model,
                upstream_error=response_data,
            )
            raise HTTPException(status_code=response.status, detail=response_data)

        input_tokens = response_data.get('input_tokens') if isinstance(response_data, dict) else None
        if isinstance(input_tokens, bool) or not isinstance(input_tokens, int) or input_tokens < 0:
            raise HTTPException(status_code=502, detail='Invalid token-count response from upstream provider')

        return input_tokens
    except HTTPException:
        raise
    except Exception:
        log.exception('Failed to count Anthropic tokens for model %s', requested_model)
        raise HTTPException(status_code=502, detail=ERROR_MESSAGES.SERVER_CONNECTION_ERROR)
    finally:
        await cleanup_response(response)


@router.get('/config')
async def get_config(request: Request, user=Depends(get_admin_user)):
    return await get_openai_config()


class OpenAIConfigForm(BaseModel):
    ENABLE_OPENAI_API: bool | None = None
    OPENAI_API_BASE_URLS: list[str]
    OPENAI_API_KEYS: list[str]
    OPENAI_API_CONFIGS: dict


@router.post('/config/update')
async def update_config(request: Request, form_data: OpenAIConfigForm, user=Depends(get_admin_user)):
    api_keys = form_data.OPENAI_API_KEYS

    if len(api_keys) > len(form_data.OPENAI_API_BASE_URLS):
        api_keys = api_keys[: len(form_data.OPENAI_API_BASE_URLS)]
    elif len(api_keys) < len(form_data.OPENAI_API_BASE_URLS):
        api_keys = [*api_keys, *([''] * (len(form_data.OPENAI_API_BASE_URLS) - len(api_keys)))]

    valid_keys = set(map(str, range(len(form_data.OPENAI_API_BASE_URLS))))
    api_configs = {key: value for key, value in form_data.OPENAI_API_CONFIGS.items() if key in valid_keys}

    await Config.upsert(
        {
            'openai.enable': form_data.ENABLE_OPENAI_API,
            'openai.api_base_urls': form_data.OPENAI_API_BASE_URLS,
            'openai.api_keys': api_keys,
            'openai.api_configs': api_configs,
        }
    )

    await clear_models_cache(request)

    await publish_event(
        request,
        EVENTS.MODEL_PROVIDER_CONFIG_UPDATED,
        actor=user,
        subject_id='openai',
        subject_type='model.provider_config',
        data={
            'provider': 'openai',
            'enabled': form_data.ENABLE_OPENAI_API,
            'base_url_count': len(form_data.OPENAI_API_BASE_URLS),
        },
    )

    return {
        'ENABLE_OPENAI_API': form_data.ENABLE_OPENAI_API,
        'OPENAI_API_BASE_URLS': form_data.OPENAI_API_BASE_URLS,
        'OPENAI_API_KEYS': api_keys,
        'OPENAI_API_CONFIGS': api_configs,
    }


@router.post('/audio/speech')
async def speech(request: Request, user=Depends(get_verified_user)):
    if user.role != 'admin' and not await has_permission(user.id, 'chat.tts', await Config.get('user.permissions')):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    idx = None
    try:
        enable_openai_api, api_base_urls, _, _ = await get_openai_runtime_config()
        if not enable_openai_api:
            raise HTTPException(status_code=503, detail='OpenAI API is disabled')
        idx = api_base_urls.index('https://api.openai.com/v1')

        body = await request.body()
        name = hashlib.sha256(body).hexdigest()

        SPEECH_CACHE_DIR = CACHE_DIR / 'audio' / 'speech'
        SPEECH_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        file_path = SPEECH_CACHE_DIR.joinpath(f'{name}.mp3')
        file_body_path = SPEECH_CACHE_DIR.joinpath(f'{name}.json')

        # Check if the file already exists in the cache
        if file_path.is_file():
            return FileResponse(file_path)

        url, key, api_config = await get_openai_connection_for_user(idx, user)
        if not api_config.get('enable', True):
            raise HTTPException(status_code=503, detail='Connection is disabled')

        headers, cookies = await get_headers_and_cookies(request, url, key, api_config, user=user)

        r = None
        try:
            session = await get_session()
            r = await session.post(
                url=f'{url}/audio/speech',
                data=body,
                headers=headers,
                cookies=cookies,
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
            )

            r.raise_for_status()

            async with aiofiles.open(file_path, 'wb') as f:
                async for chunk in r.content.iter_chunked(8192):
                    await f.write(chunk)

            async with aiofiles.open(file_body_path, 'w', encoding='utf-8') as f:
                await f.write(JSONCodec.dumps(JSONCodec.loads(body.decode('utf-8'))))

            # Return the saved file
            return FileResponse(file_path)

        except Exception as e:
            log.exception(e)

            detail = None
            if r is not None:
                try:
                    res = await r.json(loads=JSONCodec.loads)
                    if 'error' in res:
                        detail = f'External: {res["error"]}'
                except Exception:
                    detail = f'External: {e}'

            # LICENSE covers this Open WebUI error identifier.
            # Do not alter, remove, obscure, or replace it except as LICENSE permits:
            # https://docs.openwebui.com/license.
            raise HTTPException(
                status_code=r.status if r else 500,
                detail=detail if detail else 'Open WebUI: Server Connection Error',
            )

    except ValueError:
        raise HTTPException(status_code=401, detail=ERROR_MESSAGES.OPENAI_NOT_FOUND)


async def get_all_models_responses(request: Request, user: UserModel) -> list:
    enable_openai_api, api_base_urls, api_keys, api_configs = await get_openai_runtime_config()
    if not enable_openai_api:
        return []

    num_urls = len(api_base_urls)
    num_keys = len(api_keys)

    if num_keys != num_urls:
        api_keys = await normalize_openai_api_keys(api_base_urls, api_keys)

    request_tasks = []
    for idx, url in enumerate(api_base_urls):
        key = api_keys[idx]
        if _is_openai_public_endpoint(url):
            # Model discovery must use the same per-user key as chat requests.
            # The configured connection key is only a bootstrap placeholder
            # and may not be authorized for this user or project.
            key = _get_user_openai_api_key(url, user)
            if not key:
                log.info('Skipping public OpenAI model discovery for an unmapped user')
                request_tasks.append(asyncio.ensure_future(asyncio.sleep(0, None)))
                continue

        if (str(idx) not in api_configs) and (url not in api_configs):  # Legacy support
            request_tasks.append(get_models_request(request, url, key, user=user))
        else:
            api_config = api_configs.get(
                str(idx),
                api_configs.get(url, {}),  # Legacy support
            )

            enable = api_config.get('enable', True)
            model_ids = api_config.get('model_ids', [])

            if enable:
                if len(model_ids) == 0:
                    request_tasks.append(get_models_request(request, url, key, user=user, config=api_config))
                else:
                    model_list = {
                        'object': 'list',
                        'data': [
                            {
                                'id': model_id,
                                'name': model_id,
                                'owned_by': 'openai',
                                'urlIdx': idx,
                            }
                            for model_id in model_ids
                        ],
                    }

                    request_tasks.append(asyncio.ensure_future(asyncio.sleep(0, model_list)))
            else:
                request_tasks.append(asyncio.ensure_future(asyncio.sleep(0, None)))

    responses = await asyncio.gather(*request_tasks)

    for idx, response in enumerate(responses):
        if response:
            url = api_base_urls[idx]
            api_config = api_configs.get(
                str(idx),
                api_configs.get(url, {}),  # Legacy support
            )

            connection_type = api_config.get('connection_type', 'external')
            prefix_id = api_config.get('prefix_id', None)
            tags = api_config.get('tags', [])
            provider = api_config.get('provider', '')

            model_list = response if isinstance(response, list) else response.get('data', [])
            if not isinstance(model_list, list):
                # Catch non-list responses
                model_list = []

            for model in model_list:
                # Remove name key if its value is None #16689
                if 'name' in model and model['name'] is None:
                    del model['name']

                if prefix_id:
                    model['id'] = f'{prefix_id}.{model.get("id", model.get("name", ""))}'
                    if model.get('name'):
                        model['name'] = f'{prefix_id}.{model["name"]}'

                if tags:
                    model['tags'] = tags

                if connection_type:
                    model['connection_type'] = connection_type

                if provider:
                    model['provider'] = provider

    log.debug('get_all_models:responses() %s', responses)
    return responses


async def get_filtered_models(models, user, db=None):
    # Filter models based on user access control
    model_ids = [model['id'] for model in models.get('data', [])]
    model_infos = {
        model_info.id: model_info
        for model_info in await Models.get_models_by_ids(model_ids, db=db)
        if not model_info.base_model_id
    }
    user_group_ids = {
        group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
    }

    # Batch-fetch accessible resource IDs in a single query instead of N has_access calls
    accessible_model_ids = await AccessGrants.get_accessible_resource_ids(
        user_id=user.id,
        resource_type='model',
        resource_ids=list(model_infos.keys()),
        permission='read',
        user_group_ids=user_group_ids,
        db=db,
    )

    user_has_openai_key = bool(_get_user_openai_api_key('https://api.openai.com', user))

    filtered_models = []
    for model in models.get('data', []):
        model_info = model_infos.get(model['id'])
        if model_info:
            is_gpt = model_info.id in {'gpt-5.6-luna'}
            if (
                user.id == model_info.user_id
                or model_info.id in accessible_model_ids
                or (is_gpt and user_has_openai_key)
            ):
                filtered_models.append(model)
    return filtered_models


@cached(
    ttl=MODELS_CACHE_TTL,
    key_builder=lambda _func, request, user=None: f'openai_all_models_{user.id}' if user else 'openai_all_models',
)
async def get_all_models(request: Request, user: UserModel) -> dict[str, list]:
    log.debug('get_all_models()')

    enable_openai_api, api_base_urls, _, api_configs = await get_openai_runtime_config()
    if not enable_openai_api:
        request.app.state.OPENAI_MODELS.clear()
        return {'data': []}

    responses = await get_all_models_responses(request, user=user)

    def extract_data(response):
        if response and 'data' in response:
            return response['data']
        if isinstance(response, list):
            return response
        return None

    def is_supported_openai_models(model_id):
        return not any(name in model_id for name in _UNSUPPORTED_OPENAI_MODEL_KEYWORDS)

    def get_merged_models(model_lists):
        log.debug('merge_models_lists %s', model_lists)
        models = {}

        for idx, model_list in enumerate(model_lists):
            if model_list is not None and 'error' not in model_list:
                base_url = api_base_urls[idx]
                hostname = urlparse(base_url).hostname if base_url else None
                api_config = api_configs.get(str(idx), api_configs.get(base_url, {}))

                for model in model_list:
                    model_id = model.get('id') or model.get('name')

                    if hostname == 'api.openai.com' and not is_supported_openai_models(model_id):
                        # Skip unwanted OpenAI models
                        continue

                    if model_id and model_id not in models:
                        provider = model.get('provider', '')
                        merged = {
                            **model,
                            'name': model.get('name', model_id),
                            'owned_by': 'openai',
                            'connection_type': model.get('connection_type', 'external'),
                            'provider': provider,
                            'urlIdx': idx,
                        }

                        loaded = get_provider_model_loaded_state(
                            model,
                            provider,
                            manual_model_ids=bool(api_config.get('model_ids')),
                        )
                        if loaded is not None:
                            merged['loaded'] = loaded

                        models[model_id] = merged

        public_openai_idx = next(
            (i for i, u in enumerate(api_base_urls) if _is_openai_public_endpoint(u)),
            None,
        )
        if public_openai_idx is not None and 'gpt-5.6-luna' not in models:
            models['gpt-5.6-luna'] = {
                'id': 'gpt-5.6-luna',
                'name': 'gpt-5.6-luna',
                'owned_by': 'openai',
                'openai': {'id': 'gpt-5.6-luna'},
                'connection_type': 'external',
                'provider': '',
                'urlIdx': public_openai_idx,
            }

        return models

    models = get_merged_models(map(extract_data, responses))
    log.debug('models: %s', models)

    if isinstance(request.app.state.OPENAI_MODELS, RedisDict):
        request.app.state.OPENAI_MODELS.set(models)
    else:
        request.app.state.OPENAI_MODELS = models
    return {'data': list(models.values())}


@router.get('/models')
@router.get('/models/{url_idx}')
async def get_models(request: Request, url_idx: int | None = None, user=Depends(get_verified_user)):
    if url_idx is not None and user.role != 'admin':
        raise HTTPException(status_code=401, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

    if not await Config.get('openai.enable'):
        raise HTTPException(status_code=503, detail='OpenAI API is disabled')

    models = {
        'data': [],
    }

    if url_idx is None:
        models = await get_all_models(request, user=user)
    else:
        url, key, api_config = await get_openai_connection_for_user(url_idx, user)

        r = None
        try:
            headers, cookies = await get_headers_and_cookies(request, url, key, api_config, user=user)

            if api_config.get('azure') or api_config.get('provider') == 'azure':
                models = {
                    'data': api_config.get('model_ids', []) or [],
                    'object': 'list',
                }
            elif is_anthropic_url(url):
                models = await get_anthropic_models(url, key, user=user)
                if models is None:
                    raise Exception('Failed to connect to Anthropic API')
            else:
                session = await get_session()
                async with session.get(
                    f'{url}/models',
                    headers=headers,
                    cookies=cookies,
                    ssl=AIOHTTP_CLIENT_SESSION_SSL,
                    timeout=_MODEL_LIST_TIMEOUT,
                ) as r:
                    if r.status != 200:
                        error_detail = f'HTTP Error: {r.status}'
                        try:
                            res = await r.json(loads=JSONCodec.loads)
                            if 'error' in res:
                                error_detail = f'External Error: {res["error"]}'
                        except Exception:
                            pass
                        raise Exception(error_detail)

                    response_data = await r.json(loads=JSONCodec.loads)

                    if 'api.openai.com' in url:
                        response_data['data'] = [
                            model
                            for model in response_data.get('data', [])
                            if not any(name in model['id'] for name in _UNSUPPORTED_OPENAI_MODEL_KEYWORDS)
                        ]

                    models = response_data
        except aiohttp.ClientError as e:
            # ClientError covers all aiohttp requests issues
            log.exception(f'Client error: {str(e)}')
            # LICENSE covers this Open WebUI error identifier.
            # Do not alter, remove, obscure, or replace it except as LICENSE permits:
            # https://docs.openwebui.com/license.
            raise HTTPException(status_code=500, detail='Open WebUI: Server Connection Error')
        except Exception as e:
            log.exception(f'Unexpected error: {e}')
            error_detail = f'Unexpected error: {str(e)}'
            raise HTTPException(status_code=500, detail=error_detail)

    if user.role == 'user' and not BYPASS_MODEL_ACCESS_CONTROL:
        models['data'] = await get_filtered_models(models, user)

    return models


class ProviderModelOperationForm(BaseModel):
    model: str
    model_config = ConfigDict(extra='allow')


@router.get('/models/{url_idx}/catalog')
async def get_provider_model_catalog(request: Request, url_idx: int, user=Depends(get_admin_user)):
    return await send_model_management_request(request, url_idx, 'list', user=user)


@router.post('/models/{url_idx}/download')
async def download_provider_model(
    request: Request,
    url_idx: int,
    form_data: ProviderModelOperationForm,
    user=Depends(get_admin_user),
):
    root_url, _, api_config, provider = await get_model_management_connection(url_idx)
    payload = form_data.model_dump(exclude_none=True)
    payload['model'] = strip_provider_model_prefix(payload['model'], api_config.get('prefix_id'))

    result = await send_model_management_request(request, url_idx, 'download', 'POST', payload, user=user)
    await clear_models_cache(request)
    await publish_event(
        request,
        EVENTS.MODEL_PROVIDER_MODEL_CREATED,
        actor=user,
        subject_id=payload['model'],
        data={'provider': provider, 'url_idx': url_idx, 'base_url': root_url},
    )
    return result


@router.get('/models/{url_idx}/download/status/{job_id}')
async def get_provider_model_download_status(
    request: Request,
    url_idx: int,
    job_id: str,
    user=Depends(get_admin_user),
):
    return await send_model_management_request(
        request,
        url_idx,
        'download_status',
        path_params={'job_id': job_id},
        user=user,
    )


@router.post('/models/{url_idx}/load')
async def load_provider_model(
    request: Request,
    url_idx: int,
    form_data: ProviderModelOperationForm,
    user=Depends(get_admin_user),
):
    _, _, api_config, _ = await get_model_management_connection(url_idx)
    payload = form_data.model_dump(exclude_none=True)
    payload['model'] = strip_provider_model_prefix(payload['model'], api_config.get('prefix_id'))

    result = await send_model_management_request(request, url_idx, 'load', 'POST', payload, user=user)
    await clear_models_cache(request)
    return result


@router.post('/models/{url_idx}/unload')
async def unload_provider_model(
    request: Request,
    url_idx: int,
    form_data: ProviderModelOperationForm,
    user=Depends(get_admin_user),
):
    _, _, api_config, _ = await get_model_management_connection(url_idx)
    payload = form_data.model_dump(exclude_none=True)
    payload['model'] = strip_provider_model_prefix(payload['model'], api_config.get('prefix_id'))

    result = await send_model_management_request(request, url_idx, 'unload', 'POST', payload, user=user)
    await clear_models_cache(request)
    return result


@router.get('/models/{url_idx}/sse')
async def stream_provider_model_events(request: Request, url_idx: int, user=Depends(get_admin_user)):
    return await send_model_management_request(request, url_idx, 'sse', stream=True, user=user)


@router.delete('/models/{url_idx}')
async def delete_provider_model(
    request: Request,
    url_idx: int,
    model: str,
    user=Depends(get_admin_user),
):
    root_url, _, api_config, provider = await get_model_management_connection(url_idx)
    actual_model = strip_provider_model_prefix(model, api_config.get('prefix_id'))

    result = await send_model_management_request(
        request,
        url_idx,
        'delete',
        'DELETE',
        query={'model': actual_model},
        user=user,
    )
    await clear_models_cache(request)
    await publish_event(
        request,
        EVENTS.MODEL_PROVIDER_MODEL_DELETED,
        actor=user,
        subject_id=actual_model,
        data={'provider': provider, 'url_idx': url_idx, 'base_url': root_url},
    )
    return result


class ConnectionVerificationForm(BaseModel):
    url: str
    key: str

    config: dict | None = None


@router.post('/verify')
async def verify_connection(
    request: Request,
    form_data: ConnectionVerificationForm,
    user=Depends(get_admin_user),
):
    url = form_data.url
    key = form_data.key

    api_config = form_data.config or {}

    try:
        session = await get_session()
        headers, cookies = await get_headers_and_cookies(request, url, key, api_config, user=user)

        if api_config.get('azure') or api_config.get('provider') == 'azure':
            # Only set api-key header if not using Azure Entra ID authentication
            auth_type = api_config.get('auth_type', 'bearer')
            if auth_type not in ('azure_ad', 'microsoft_entra_id'):
                headers['api-key'] = key

            # Azure v1 format: base URL already ends with /openai/v1,
            # use standard /models endpoint without api-version.
            is_azure_v1 = bool(re.search(r'/openai/v1(?:/|$)', url))

            if is_azure_v1:
                verify_url = f'{url.rstrip("/")}/models'
            else:
                api_version = api_config.get('api_version', '') or '2023-03-15-preview'
                verify_url = f'{url}/openai/models?api-version={api_version}'

            async with session.get(
                url=verify_url,
                headers=headers,
                cookies=cookies,
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
                timeout=_MODEL_LIST_TIMEOUT,
            ) as r:
                try:
                    response_data = await r.json(loads=JSONCodec.loads)
                except Exception:
                    response_data = await r.text()

                if r.status != 200:
                    if isinstance(response_data, (dict, list)):
                        return JSONResponse(status_code=r.status, content=response_data)
                    else:
                        return PlainTextResponse(status_code=r.status, content=response_data)

                return response_data
        elif is_anthropic_url(url):
            result = await get_anthropic_models(url, key)
            if result is None:
                raise HTTPException(status_code=500, detail=ERROR_MESSAGES.SERVER_CONNECTION_ERROR)
            if 'error' in result:
                raise HTTPException(status_code=500, detail=result['error'])
            return result
        else:
            async with session.get(
                f'{url}/models',
                headers=headers,
                cookies=cookies,
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
                timeout=_MODEL_LIST_TIMEOUT,
            ) as r:
                try:
                    response_data = await r.json(loads=JSONCodec.loads)
                except Exception:
                    response_data = await r.text()

                if r.status != 200:
                    if isinstance(response_data, (dict, list)):
                        return JSONResponse(status_code=r.status, content=response_data)
                    else:
                        return PlainTextResponse(status_code=r.status, content=response_data)

                return response_data

    except aiohttp.ClientError as e:
        # ClientError covers all aiohttp requests issues
        log.exception(f'Client error: {str(e)}')
        raise HTTPException(status_code=500, detail=ERROR_MESSAGES.SERVER_CONNECTION_ERROR)
    except HTTPException:
        raise
    except Exception as e:
        log.exception(f'Unexpected error: {e}')
        raise HTTPException(status_code=500, detail=ERROR_MESSAGES.SERVER_CONNECTION_ERROR)


def get_azure_allowed_params(api_version: str) -> set[str]:
    allowed_params = {
        'messages',
        'temperature',
        'role',
        'content',
        'contentPart',
        'contentPartImage',
        'enhancements',
        'dataSources',
        'n',
        'stream',
        'stop',
        'max_tokens',
        'presence_penalty',
        'frequency_penalty',
        'logit_bias',
        'user',
        'function_call',
        'functions',
        'tools',
        'tool_choice',
        'top_p',
        'log_probs',
        'top_logprobs',
        'response_format',
        'seed',
        'max_completion_tokens',
        'reasoning_effort',
    }

    try:
        if api_version >= '2024-09-01-preview':
            allowed_params.add('stream_options')
    except ValueError:
        log.debug('Invalid API version %s for Azure OpenAI. Defaulting to allowed parameters.', api_version)

    return allowed_params


def is_openai_new_model(model: str) -> bool:
    # Amazon Bedrock ids carry a provider prefix, e.g. us.openai.gpt-6-sol
    model_lower = re.sub(r'^(?:[a-z-]+\.)?openai\.', '', model.lower())
    # o-series models (o1, o3, o4, o5, ...)
    if re.match(r'^o\d+', model_lower):
        return True
    # gpt-N where N >= 5 (gpt-5, gpt-5.2, gpt-6, ...)
    m = re.match(r'^gpt-(\d+)', model_lower)
    if m and int(m.group(1)) >= 5:
        return True
    return False


def _sanitize_model_for_url(model: str) -> str:
    """Sanitize a model name before interpolating it into a URL path.

    Rejects path traversal attempts (../, /, \\) and percent-encodes
    the name so it is safe to use as a single URL path segment
    (e.g. Azure deployment name).
    """
    if not model or '..' in model or '/' in model or '\\' in model:
        raise HTTPException(
            status_code=400,
            detail='Invalid model name: must not be empty or contain path separators or traversal sequences',
        )
    return quote(model, safe='')


def convert_to_azure_payload(url, payload: dict, api_version: str):
    model = payload.get('model', '')

    # Filter allowed parameters based on Azure OpenAI API
    allowed_params = get_azure_allowed_params(api_version)

    # Special handling for o-series models
    if is_openai_new_model(model):
        # Convert max_tokens to max_completion_tokens for o-series models
        if 'max_tokens' in payload:
            payload['max_completion_tokens'] = payload['max_tokens']
            del payload['max_tokens']

        # Remove temperature if not 1 for o-series models
        if 'temperature' in payload and payload['temperature'] != 1:
            log.debug(
                'Removing temperature parameter for o-series model %s as only default value (1) is supported', model
            )
            del payload['temperature']

    # Filter out unsupported parameters
    payload = {k: v for k, v in payload.items() if k in allowed_params}

    # Sanitize model name to prevent path traversal in the deployment URL
    model = _sanitize_model_for_url(model)

    url = f'{url}/openai/deployments/{model}'
    return url, payload


# Fields accepted by the Responses API for each input item type.
RESPONSES_ALLOWED_FIELDS: dict[str, set[str]] = {
    'message': {'type', 'role', 'content'},
    'function_call': {'type', 'call_id', 'name', 'arguments', 'id'},
    'function_call_output': {'type', 'call_id', 'output'},
    'reasoning': {'type', 'id', 'summary', 'encrypted_content', 'content'},
}


def _normalize_stored_item(item: dict) -> dict:
    """Keep replayable fields for known output item types.

    Stored items also contain UI bookkeeping and output-only metadata.
    In particular, Azure rejects ``status`` on reasoning input items.
    """
    item_type = item.get('type', '')
    allowed = RESPONSES_ALLOWED_FIELDS.get(item_type)
    if allowed is None:
        # Unknown type — pass through as-is for provider extensions.
        return item
    if item_type == 'function_call':
        item = {**item, **get_provider_function(item)}
    return {k: v for k, v in item.items() if k in allowed}


def convert_to_responses_payload(payload: dict) -> dict:
    """
    Convert Chat Completions payload to Responses API format.

    Chat Completions: { messages: [{role, content}], ... }
    Responses API: { input: [{type: "message", role, content: [...]}] }
    """
    messages = payload.pop('messages', [])

    input_items = []

    for msg in messages:
        role = msg.get('role', 'user')
        content = msg.get('content', '')

        # Check for stored output items (from previous Responses API turn)
        stored_output = msg.get('output')
        if stored_output and isinstance(stored_output, list):
            input_items.extend(_normalize_stored_item(item) for item in merge_tool_call_batches(stored_output))
            continue

        # Newer OpenAI models never prompt-cache top-level instructions.
        if role == 'system':
            role = 'developer'

        # Reasoning items go back in front of the message or tool calls they led to.
        if role == 'assistant':
            input_items.extend(_normalize_stored_item(item) for item in msg.get('reasoning_items') or [])

        # Handle assistant messages with tool_calls (from convert_output_to_messages)
        if role == 'assistant' and msg.get('tool_calls'):
            # Add text content as message if present
            if content:
                if isinstance(content, list):
                    text_parts = [
                        {
                            'type': 'output_text',
                            'text': part.get('text', ''),
                            **({'cache_control': part['cache_control']} if part.get('cache_control') else {}),
                        }
                        for part in content
                        if part.get('type') == 'text' and (part.get('text') or '').strip()
                    ]
                else:
                    text_parts = [{'type': 'output_text', 'text': content}] if content.strip() else []
                if text_parts:
                    input_items.append({'type': 'message', 'role': 'assistant', 'content': text_parts})
            # Convert each tool_call to a function_call input item
            for tool_call in msg['tool_calls']:
                func = tool_call.get('function', {})
                item = {
                    'type': 'function_call',
                    'call_id': tool_call.get('id', ''),
                    'name': func.get('name', ''),
                    'arguments': func.get('arguments', '{}'),
                }
                if tool_call.get('cache_control'):
                    item['cache_control'] = tool_call['cache_control']
                input_items.append(item)
            if msg.get('cache_control') and not input_items[-1].get('cache_control'):
                input_items[-1]['cache_control'] = msg['cache_control']
            continue

        # Handle tool result messages
        if role == 'tool':
            item = {
                'type': 'function_call_output',
                'call_id': msg.get('tool_call_id', ''),
                'output': msg.get('content', ''),
            }
            cache_control = msg.get('cache_control') or (
                next((part['cache_control'] for part in reversed(content) if part.get('cache_control')), None)
                if isinstance(content, list)
                else None
            )
            if cache_control:
                item['cache_control'] = cache_control
            input_items.append(item)
            continue

        # Convert content format
        text_type = 'output_text' if role == 'assistant' else 'input_text'

        if isinstance(content, str):
            content_parts = [{'type': text_type, 'text': content}]
        elif isinstance(content, list):
            content_parts = []
            for part in content:
                cache_control = {'cache_control': part['cache_control']} if part.get('cache_control') else {}
                if part.get('type') == 'text':
                    content_parts.append({'type': text_type, 'text': part.get('text', ''), **cache_control})
                elif part.get('type') == 'image_url':
                    # Assistant-side image attachments are outputs, not input images.
                    # Re-attached images for an explicit edit are added to the latest
                    # user message by _attach_requested_image().
                    if role != 'user':
                        continue
                    url_data = part.get('image_url', {})
                    if isinstance(url_data, dict):
                        url = url_data.get('url', '')
                        detail = url_data.get('detail') or 'auto'
                    else:
                        url = url_data if isinstance(url_data, str) else ''
                        detail = 'auto'
                    content_parts.append({'type': 'input_image', 'image_url': url, 'detail': detail, **cache_control})
                elif part.get('type') == 'input_audio':
                    content_parts.append(part)
                elif part.get('type') == 'file':
                    # OpenAI-compatible proxy path only. Open WebUI attachments are handled
                    # separately via metadata.files/RAG and must not be converted here.
                    file = part.get('file')
                    if isinstance(file, dict):
                        file_part = {k: file[k] for k in ('file_id', 'file_data', 'filename') if k in file}
                        if 'file_id' in file_part or 'file_data' in file_part:
                            content_parts.append({'type': 'input_file', **file_part, **cache_control})
        else:
            content_parts = [{'type': text_type, 'text': str(content)}]

        if content_parts:
            item = {'type': 'message', 'role': role, 'content': content_parts}
            if msg.get('cache_control'):
                item['cache_control'] = msg['cache_control']
            input_items.append(item)

    responses_payload = {**payload, 'input': input_items}

    # Forward previous_response_id when the middleware has set it
    # (only used when ENABLE_RESPONSES_API_STATEFUL is enabled).
    previous_response_id = responses_payload.pop('previous_response_id', None)
    if previous_response_id:
        responses_payload['previous_response_id'] = previous_response_id

    if 'max_tokens' in responses_payload:
        responses_payload['max_output_tokens'] = responses_payload.pop('max_tokens')

    if 'max_completion_tokens' in responses_payload:
        responses_payload['max_output_tokens'] = responses_payload.pop('max_completion_tokens')

    # Remove Chat Completions-only parameters not supported by the Responses API
    for unsupported_key in (
        'stream_options',
        'logit_bias',
        'frequency_penalty',
        'presence_penalty',
        'stop',
    ):
        responses_payload.pop(unsupported_key, None)

    # Responses moved response_format to text.format, with json_schema's fields inlined.
    response_format = responses_payload.pop('response_format', None)
    if isinstance(response_format, dict):
        text_format = {'type': response_format.get('type')}
        if response_format.get('type') == 'json_schema':
            text_format.update(response_format.get('json_schema') or {})
        responses_payload['text'] = {**(responses_payload.get('text') or {}), 'format': text_format}

    # Convert Chat Completions tools format to Responses API format
    # Chat Completions: {"type": "function", "function": {"name": ..., "description": ..., "parameters": ...}}
    # Responses API:    {"type": "function", "name": ..., "description": ..., "parameters": ...}
    if 'tools' in responses_payload and isinstance(responses_payload['tools'], list):
        converted_tools = []
        for tool in responses_payload['tools']:
            if isinstance(tool, dict) and 'function' in tool:
                func = tool['function']
                converted_tool = {'type': tool.get('type', 'function')}
                if tool.get('cache_control'):
                    converted_tool['cache_control'] = tool['cache_control']
                if isinstance(func, dict):
                    converted_tool['name'] = func.get('name', '')
                    if 'description' in func:
                        converted_tool['description'] = func['description']
                    if 'parameters' in func:
                        converted_tool['parameters'] = func['parameters']
                    # Responses defaults strict to true, Chat Completions to false
                    converted_tool['strict'] = func.get('strict', False)
                converted_tools.append(converted_tool)
            else:
                # Already in correct format or unknown format, pass through
                converted_tools.append(tool)
        responses_payload['tools'] = converted_tools

    # Responses API expects a forced function choice as {"type": "function", "name": ...}
    tool_choice = responses_payload.get('tool_choice')
    if isinstance(tool_choice, dict) and isinstance(tool_choice.get('function'), dict):
        responses_payload['tool_choice'] = {'type': 'function', 'name': tool_choice['function'].get('name', '')}

    return responses_payload


async def convert_responses_result(request: Request, user: UserModel, response: dict) -> dict:
    """
    Convert non-streaming Responses API result to Chat Completions format.

    Extracts text and function calls from output items so all downstream consumers
    (frontend tasks, get_content_from_response) work without modification.
    """
    output_items = response.get('output', [])

    content = ''
    citations = []
    refusal = ''
    tool_calls = []
    for item in output_items:
        if item.get('type') == 'message':
            for part in item.get('content', []):
                if part.get('type') == 'output_text':
                    content += part.get('text', '')
                    for annotation in part.get('annotations', []):
                        if annotation.get('type') == 'url_citation' and annotation.get('url'):
                            citation = (annotation.get('title') or annotation['url'], annotation['url'])
                            if citation not in citations:
                                citations.append(citation)
                elif part.get('type') == 'refusal':
                    refusal += part.get('refusal', '')
        elif item.get('type') == 'function_call':
            arguments = item.get('arguments', '{}')
            if not isinstance(arguments, str):
                arguments = JSONCodec.dumps(arguments)
            tool_calls.append(
                {
                    'id': item.get('call_id', ''),
                    'type': 'function',
                    'function': {
                        'name': item.get('name', ''),
                        'arguments': arguments,
                    },
                }
            )
        elif item.get('type') == 'image_generation_call' and item.get('result'):
            # Persist the generated image in the user's Open WebUI file store.
            # A local URL, rather than a large data URL in chat JSON, preserves
            # normal attachment permissions and keeps chat records manageable.
            try:
                from open_webui.routers.images import upload_image

                image_data = base64.b64decode(item['result'])
                _, image_url = await upload_image(
                    request,
                    image_data,
                    'image/png',
                    {'source': 'openai-image-generation', 'response_id': response.get('id', '')},
                    user,
                )
                content += f'\n\n![Ảnh đã tạo]({image_url})'
            except Exception:
                log.exception('Could not save image generation result for response %s', response.get('id', ''))
                content += '\n\nĐã tạo ảnh nhưng không thể lưu ảnh vào cuộc trò chuyện.'

    if citations:
        content += '\n\nNguồn tham khảo:\n' + '\n'.join(
            f'- [{title}]({url})' for title, url in citations
        )

    return {
        'id': response.get('id', ''),
        'object': 'chat.completion',
        'created': response.get('created_at') or int(time.time()),
        'model': response.get('model', ''),
        **({'error': response['error']} if response.get('error') else {}),
        'choices': [
            {
                'index': 0,
                'message': {
                    'role': 'assistant',
                    'content': content,
                    **({'refusal': refusal} if refusal else {}),
                    **({'tool_calls': tool_calls} if tool_calls else {}),
                },
                'finish_reason': get_responses_finish_reason(response, bool(tool_calls)),
            }
        ],
        'usage': convert_responses_usage_to_chat_completions(response.get('usage')) or None,
    }


@router.post('/chat/completions')
async def generate_chat_completion(
    request: Request,
    form_data: dict,
    user=Depends(get_verified_user),
):
    if not await Config.get('openai.enable'):
        raise HTTPException(status_code=503, detail='OpenAI API is disabled')

    # Let DB helpers own short-lived sessions so remote calls and streams do not hold pool connections.

    # bypass_filter and bypass_system_prompt are read from request.state to prevent
    # external clients from setting them via query parameter. Only internal
    # server-side callers (e.g. utils/chat.py) should set
    # request.state.bypass_filter / request.state.bypass_system_prompt = True.
    bypass_filter = getattr(request.state, 'bypass_filter', False)
    if BYPASS_MODEL_ACCESS_CONTROL:
        bypass_filter = True
    bypass_system_prompt = getattr(request.state, 'bypass_system_prompt', False)

    idx = 0

    payload = {**form_data}
    metadata = payload.pop('metadata', None)

    model_id = form_data.get('model')
    set_audit_model(model_id)
    model_info = await get_model_info(request, model_id)
    # The user's own connection, reached through their Tether. Only they can resolve it.
    tether_model = None if model_info else await get_tether_model(request, user, model_id)

    # Check model info and override the payload
    if model_info:
        if model_info.base_model_id:
            base_model_id = (
                request.base_model_id if hasattr(request, 'base_model_id') else model_info.base_model_id
            )  # Use request's base_model_id if available
            payload['model'] = base_model_id
            model_id = base_model_id

        params = model_info.params.model_dump()

        if params:
            system = params.pop('system', None)

            payload = apply_model_params_to_body_openai(params, payload)
            if not bypass_system_prompt:
                payload = await apply_system_prompt_to_body(system, payload, metadata, user)

        # Allow GPT access if user has mapped OpenAI key even if access_grant row is missing
        is_gpt_model = model_info.id in {'gpt-5.6-luna'}
        user_has_openai_key = bool(_get_user_openai_api_key('https://api.openai.com', user))
        model_bypass = bypass_filter or (is_gpt_model and user_has_openai_key)

        await check_model_access(user, model_info, model_bypass)
    elif tether_model is None:
        await check_model_access(user, None, bypass_filter)

    # `relay` is closed with the response; the shared pool session never is.
    session = relay = None
    if tether_model is not None:
        # Tether adds the key; the URL and key never reach this server.
        model, url, key, api_config = tether_model, tether_model['base_url'], '', {}
        session = relay = RelayClient(user.id, tether_model['service'])
    else:
        # Check if model is already in app state cache to avoid expensive get_all_models() call
        models = request.app.state.OPENAI_MODELS
        if not models or model_id not in models:
            await get_all_models(request, user=user)
            models = request.app.state.OPENAI_MODELS
        model = models.get(model_id)

        if not model and model_id == 'gpt-5.6-luna':
            _, api_base_urls, _, _ = await get_openai_runtime_config()
            public_openai_idx = next(
                (i for i, u in enumerate(api_base_urls) if _is_openai_public_endpoint(u)),
                None,
            )
            if public_openai_idx is not None:
                model = {
                    'id': 'gpt-5.6-luna',
                    'name': 'gpt-5.6-luna',
                    'owned_by': 'openai',
                    'openai': {'id': 'gpt-5.6-luna'},
                    'connection_type': 'external',
                    'provider': '',
                    'urlIdx': public_openai_idx,
                }

        if model:
            idx = model['urlIdx']
        else:
            raise HTTPException(
                status_code=404,
                detail=ERROR_MESSAGES.MODEL_NOT_FOUND(),
            )

        url, key, api_config = await get_openai_connection_for_user(idx, user)

    prefix_id = api_config.get('prefix_id', None)
    payload['model'] = strip_provider_model_prefix(payload['model'], prefix_id)

    # Add user info to the payload if the model is a pipeline
    if 'pipeline' in model and model.get('pipeline'):
        payload['user'] = {
            'name': user.name,
            'id': user.id,
            'email': user.email,
            'role': user.role,
        }

    # Check if model is a reasoning model that needs special handling
    if is_openai_new_model(payload['model']):
        payload = openai_reasoning_model_handler(payload)
    elif 'api.openai.com' not in url:
        # Remove "max_completion_tokens" from the payload for backward compatibility
        if 'max_completion_tokens' in payload:
            payload['max_tokens'] = payload['max_completion_tokens']
            del payload['max_completion_tokens']

    if 'max_tokens' in payload and 'max_completion_tokens' in payload:
        del payload['max_tokens']

    # Convert the modified body back to JSON
    if 'logit_bias' in payload and payload['logit_bias']:
        logit_bias = convert_logit_bias_input_to_json(payload['logit_bias'])

        if logit_bias:
            payload['logit_bias'] = JSONCodec.loads(logit_bias)

    headers, cookies = await get_headers_and_cookies(request, url, key, api_config, metadata, user=user)

    is_responses = api_config.get('api_type') == 'responses'
    image_requested = False
    if is_responses and _is_openai_public_endpoint(url) and payload.get('model', '').lower().startswith('gpt-'):
        payload, image_requested = _add_gpt_image_tool(payload, user, metadata)
        if not image_requested and _gpt_request_needs_web_search(payload, metadata):
            payload = _add_gpt_web_search_tool(payload)
        if image_requested:
            image_attached = await _attach_requested_image(payload, metadata, user)
            if not image_attached and ((metadata or {}).get('user_message') or {}).get('files'):
                log.warning('Image requested but the current chat attachment could not be resolved')
            # Open WebUI expects chat-completion chunks, while the Responses
            # image events are a different SSE schema. Request one completed
            # response so it can be converted to a normal chat attachment.
            payload['stream'] = False
        # Older turns in the same conversation may carry Open WebUI file paths
        # in image_url parts. The Responses API accepts public URLs or data URLs,
        # so resolve private attachments even on ordinary text questions.
        await _normalize_responses_image_inputs(payload, user)

    # Explicit continuation keeps llama.cpp from echoing the prefill in streamed replies.
    if (
        api_config.get('provider') == 'llama.cpp'
        # These flags apply to Chat Completions, not the Responses API.
        and not is_responses
        # The frontend sends this ID when the user clicks Continue.
        and (metadata or {}).get('assistant_message_id')
        # Tool follow-ups retain the metadata but must start a new assistant turn.
        and payload.get('messages')
        and payload['messages'][-1].get('role') == 'assistant'
    ):
        payload['continue_final_message'] = True
        payload['add_generation_prompt'] = False

    is_azure = api_config.get('azure') or api_config.get('provider') == 'azure'

    # OpenAI caches prompts on its own and rejects prompt-cache markers
    if is_azure or 'api.openai.com' in url:
        strip_cache_control(payload)

    if is_azure:
        # Only set api-key header if not using Azure Entra ID authentication
        auth_type = api_config.get('auth_type', 'bearer')
        if auth_type not in ('azure_ad', 'microsoft_entra_id'):
            headers['api-key'] = key

        # Azure v1 format: base URL already ends with /openai/v1,
        # model stays in the payload, no deployment URL rewriting.
        is_azure_v1 = bool(re.search(r'/openai/v1(?:/|$)', url))

        if is_azure_v1:
            if is_responses:
                payload = convert_to_responses_payload(payload)
                request_url = f'{url.rstrip("/")}/responses'
            else:
                request_url = f'{url.rstrip("/")}/chat/completions'
        else:
            api_version = api_config.get('api_version', '2023-03-15-preview')
            request_url, payload = convert_to_azure_payload(url, payload, api_version)
            headers['api-version'] = api_version

            if is_responses:
                payload = convert_to_responses_payload(payload)
                request_url = f'{request_url}/responses?api-version={api_version}'
            else:
                request_url = f'{request_url}/chat/completions?api-version={api_version}'
    else:
        if is_responses:
            payload = convert_to_responses_payload(payload)
            request_url = f'{url}/responses'
        else:
            request_url = f'{url}/chat/completions'
    requested_model = payload.get('model')
    # For Chat Completions, strip image parts from multimodal tool messages
    # (Chat Completions doesn't support images in tool content).
    if not is_responses and 'messages' in payload:
        for message in payload['messages']:
            # Responses reasoning items mean nothing to a Chat Completions provider.
            message.pop('reasoning_items', None)
            if message.get('role') == 'tool' and isinstance(message.get('content'), list):
                parts = message['content']
                text = ''.join(part.get('text', '') for part in parts if part.get('type') in ('input_text', 'text'))
                cache_control = next(
                    (part['cache_control'] for part in reversed(parts) if part.get('cache_control')), None
                )
                # Prompt-cache markers only work on a content block, so keep the text as one
                message['content'] = (
                    [{'type': 'text', 'text': text, 'cache_control': cache_control}] if cache_control and text else text
                )

    is_streaming_request = bool(payload.get('stream', False))
    if not is_streaming_request:
        payload.pop('stream_options', None)

    if requested_model == 'qwen4-35b-a3b' and not is_responses and payload.get('messages'):
        from qwen_chat.budget import ContextTooLong, apply_default_thinking_budget, fit_payload, max_model_len
        from qwen_chat.language import should_block_cjk_in_vllm

        apply_default_thinking_budget(payload)
        if should_block_cjk_in_vllm(payload.get('messages')):
            xargs = payload.get('vllm_xargs')
            if not isinstance(xargs, dict):
                xargs = {}
            xargs.setdefault('block_cjk', 1)
            payload['vllm_xargs'] = xargs

        tokenize_url = re.sub(r'/v1/?$', '', str(url or 'http://vllm:8000/v1').rstrip('/')) + '/tokenize'
        tokenize_headers = {'Authorization': f'Bearer {key}'} if key else {}
        fast_threshold = 0 if os.getenv('QWEN_FAST_TOKEN_ESTIMATE', '1').strip().lower() in ('0', 'false', 'off') else 14000

        async def measure_qwen(body):
            keys = ('model', 'messages', 'tools', 'chat_template_kwargs', 'add_generation_prompt',
                    'continue_final_message', 'mm_processor_kwargs', 'chat_template', 'add_special_tokens')
            inputs = {k: body[k] for k in keys if body.get(k) is not None}
            session = await get_session()
            async with session.post(tokenize_url, json=inputs, headers=tokenize_headers,
                                    timeout=aiohttp.ClientTimeout(total=15)) as token_response:
                if token_response.status == 400:
                    # Even /tokenize rejects inputs above the native model window.
                    error = (await token_response.json()).get('error', {})
                    if isinstance(error, dict) and 'maximum context length' in str(error.get('message')):
                        return max_model_len() + 1  # Over budget. Recount after compaction.
                token_response.raise_for_status()
                return int((await token_response.json())['count'])

        try:
            count, stopped = await fit_payload(payload, measure_qwen, fast_threshold=fast_threshold)
            log.info('qwen_context tokens=%s tools=%s', count, len(payload.get('tools') or []))
            if stopped:
                log.info('qwen_tool_stop reason=prompt tokens_after=%s', count)
        except ContextTooLong as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc

    payload = JSONCodec.dumps(payload)

    r = None
    streaming = False
    response = None

    try:
        session = session or await get_session()

        r = await session.request(
            method='POST',
            url=request_url,
            data=payload,
            headers=headers,
            cookies=cookies,
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
            timeout=get_client_timeout(stream=is_streaming_request),
        )

        # Check if response is SSE
        if 'text/event-stream' in r.headers.get('Content-Type', ''):
            # If the provider returned an error status with SSE content-type,
            # read the body and return a proper error response instead of
            # streaming the error back (which hides the error from logs).
            if r.status >= 400:
                retry_headers = {k: v for k, v in r.headers.items() if k.lower() in ('retry-after', 'retry-after-ms')}
                error_body = await r.text()
                log.error(
                    'Provider returned HTTP %d with SSE content-type: %s',
                    r.status,
                    error_body[:1000],
                )
                try:
                    error_json = JSONCodec.loads(error_body)
                    await publish_model_provider_request_failed(
                        request,
                        actor=user,
                        provider='openai-compatible',
                        base_url=url,
                        api_key=key,
                        status=r.status,
                        requested_model=requested_model,
                        upstream_error=error_json,
                    )
                    return JSONResponse(status_code=r.status, content=error_json, headers=retry_headers)
                except JSONCodec.JSONDecodeError:
                    await publish_model_provider_request_failed(
                        request,
                        actor=user,
                        provider='openai-compatible',
                        base_url=url,
                        api_key=key,
                        status=r.status,
                        requested_model=requested_model,
                        upstream_error=error_body,
                    )
                    return JSONResponse(
                        status_code=r.status,
                        content={'error': {'message': error_body, 'code': r.status}},
                        headers=retry_headers,
                    )

            streaming = True
            return StreamingResponse(
                stream_wrapper(r, relay),
                status_code=r.status,
                headers=_clean_proxy_headers(r.headers),
            )
        else:
            try:
                response = await r.json(loads=JSONCodec.loads)
            except Exception as e:
                log.error(e)
                response = await r.text()

            if r.status >= 400:
                retry_headers = {k: v for k, v in r.headers.items() if k.lower() in ('retry-after', 'retry-after-ms')}
                await publish_model_provider_request_failed(
                    request,
                    actor=user,
                    provider='openai-compatible',
                    base_url=url,
                    api_key=key,
                    status=r.status,
                    requested_model=requested_model,
                    upstream_error=response,
                )
                if isinstance(response, (dict, list)):
                    return JSONResponse(status_code=r.status, content=response, headers=retry_headers)
                else:
                    return PlainTextResponse(status_code=r.status, content=response, headers=retry_headers)

            # Convert Responses API result to simple format
            if is_responses and isinstance(response, dict):
                response = await convert_responses_result(request, user, response)

            return response
    except Exception as e:
        log.exception(e)

        raise HTTPException(
            status_code=r.status if r else 500,
            detail=ERROR_MESSAGES.SERVER_CONNECTION_ERROR,
        )
    finally:
        if not streaming:
            await cleanup_response(r, relay)


async def embeddings(request: Request, form_data: dict, user):
    """
    Calls the embeddings endpoint for OpenAI-compatible providers.

    Args:
        request (Request): The FastAPI request context.
        form_data (dict): OpenAI-compatible embeddings payload.
        user (UserModel): The authenticated user.

    Returns:
        dict: OpenAI-compatible embeddings response.
    """
    # Find correct backend url/key based on model
    model_id = form_data.get('model')
    # Check if model is already in app state cache to avoid expensive get_all_models() call
    models = request.app.state.OPENAI_MODELS
    if not models or model_id not in models:
        await get_all_models(request, user=user)
        models = request.app.state.OPENAI_MODELS
    if model_id not in models:
        raise HTTPException(status_code=404, detail=ERROR_MESSAGES.MODEL_NOT_FOUND(model_id))
    idx = models[model_id]['urlIdx']

    url, key, api_config = await get_openai_connection_for_user(idx, user)

    form_data['model'] = strip_provider_model_prefix(form_data['model'], api_config.get('prefix_id'))
    # Prepare payload/body
    body = JSONCodec.dumps(form_data)

    r = None
    streaming = False

    headers, cookies = await get_headers_and_cookies(request, url, key, api_config, user=user)

    if api_config.get('azure') or api_config.get('provider') == 'azure':
        # Only set api-key header if not using Azure Entra ID authentication
        auth_type = api_config.get('auth_type', 'bearer')
        if auth_type not in ('azure_ad', 'microsoft_entra_id'):
            headers['api-key'] = key

        # Azure v1 format: base URL already ends with /openai/v1,
        # model stays in the payload, no deployment URL rewriting.
        is_azure_v1 = bool(re.search(r'/openai/v1(?:/|$)', url))

        if is_azure_v1:
            embeddings_url = f'{url.rstrip("/")}/embeddings'
        else:
            api_version = api_config.get('api_version', '2023-03-15-preview')
            model = _sanitize_model_for_url(form_data.get('model', ''))
            embeddings_url = f'{url}/openai/deployments/{model}/embeddings?api-version={api_version}'
            headers['api-version'] = api_version
    else:
        embeddings_url = f'{url}/embeddings'
    requested_model = form_data.get('model')

    try:
        session = await get_session()
        r = await session.request(
            method='POST',
            url=embeddings_url,
            data=body,
            headers=headers,
            cookies=cookies,
            timeout=get_client_timeout(),
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
        )

        if 'text/event-stream' in r.headers.get('Content-Type', ''):
            streaming = True
            return StreamingResponse(
                stream_wrapper(r, passthrough=True),
                status_code=r.status,
                headers=_clean_proxy_headers(r.headers),
            )
        else:
            try:
                response_data = await r.json(loads=JSONCodec.loads)
            except Exception:
                response_data = await r.text()

            if r.status >= 400:
                retry_headers = {k: v for k, v in r.headers.items() if k.lower() in ('retry-after', 'retry-after-ms')}
                await publish_model_provider_request_failed(
                    request,
                    actor=user,
                    provider='openai-compatible',
                    base_url=url,
                    api_key=key,
                    status=r.status,
                    requested_model=requested_model,
                    upstream_error=response_data,
                )
                if isinstance(response_data, (dict, list)):
                    return JSONResponse(status_code=r.status, content=response_data, headers=retry_headers)
                else:
                    return PlainTextResponse(status_code=r.status, content=response_data, headers=retry_headers)

            return response_data
    except Exception as e:
        log.exception(e)
        raise HTTPException(
            status_code=r.status if r else 500,
            detail=ERROR_MESSAGES.SERVER_CONNECTION_ERROR,
        )
    finally:
        if not streaming:
            await cleanup_response(r)


class ResponsesForm(BaseModel):
    model_config = ConfigDict(extra='allow')

    model: str
    input: list | str | None = None
    instructions: str | None = None
    stream: bool | None = None
    temperature: float | None = None
    max_output_tokens: int | None = None
    top_p: float | None = None
    tools: list | None = None
    tool_choice: str | dict | None = None
    text: dict | None = None
    truncation: str | None = None
    metadata: dict | None = None
    store: bool | None = None
    reasoning: dict | None = None
    previous_response_id: str | None = None


@router.post('/responses')
async def responses(
    request: Request,
    form_data: ResponsesForm,
    user=Depends(get_verified_user),
):
    """
    Forward requests to the OpenAI Responses API endpoint.
    Routes to the correct upstream backend based on the model field.
    """
    payload = form_data.model_dump(exclude_none=True)
    is_streaming_request = bool(payload.get('stream', False))

    model_id = form_data.model
    set_audit_model(model_id)

    # Enforce per-model access control
    await check_model_access(user, await get_model_info(request, model_id), BYPASS_MODEL_ACCESS_CONTROL)

    models = request.app.state.OPENAI_MODELS
    if not models or model_id not in models:
        await get_all_models(request, user=user)
        models = request.app.state.OPENAI_MODELS
    if model_id not in models:
        raise HTTPException(status_code=404, detail=ERROR_MESSAGES.MODEL_NOT_FOUND(model_id))
    idx = models[model_id]['urlIdx']

    url, key, api_config = await get_openai_connection_for_user(idx, user)

    payload['model'] = strip_provider_model_prefix(payload['model'], api_config.get('prefix_id'))
    body = JSONCodec.dumps(payload)

    r = None
    streaming = False

    try:
        headers, cookies = await get_headers_and_cookies(request, url, key, api_config, user=user)

        if api_config.get('azure') or api_config.get('provider') == 'azure':
            auth_type = api_config.get('auth_type', 'bearer')
            if auth_type not in ('azure_ad', 'microsoft_entra_id'):
                headers['api-key'] = key

            is_azure_v1 = bool(re.search(r'/openai/v1(?:/|$)', url))

            if is_azure_v1:
                request_url = f'{url.rstrip("/")}/responses'
            else:
                api_version = api_config.get('api_version', '2023-03-15-preview')
                headers['api-version'] = api_version
                model = _sanitize_model_for_url(payload.get('model', ''))
                request_url = f'{url}/openai/deployments/{model}/responses?api-version={api_version}'
        else:
            request_url = f'{url}/responses'

        session = await get_session()
        r = await session.request(
            method='POST',
            url=request_url,
            data=body,
            headers=headers,
            cookies=cookies,
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
            timeout=get_client_timeout(stream=is_streaming_request),
        )

        # Check if response is SSE
        if 'text/event-stream' in r.headers.get('Content-Type', ''):
            streaming = True
            return StreamingResponse(
                stream_wrapper(r, passthrough=True),
                status_code=r.status,
                headers=_clean_proxy_headers(r.headers),
            )
        else:
            try:
                response_data = await r.json(loads=JSONCodec.loads)
            except Exception:
                response_data = await r.text()

            if r.status >= 400:
                retry_headers = {k: v for k, v in r.headers.items() if k.lower() in ('retry-after', 'retry-after-ms')}
                await publish_model_provider_request_failed(
                    request,
                    actor=user,
                    provider='openai-compatible',
                    base_url=url,
                    api_key=key,
                    status=r.status,
                    requested_model=payload.get('model'),
                    upstream_error=response_data,
                )
                if isinstance(response_data, (dict, list)):
                    return JSONResponse(status_code=r.status, content=response_data, headers=retry_headers)
                else:
                    return PlainTextResponse(status_code=r.status, content=response_data, headers=retry_headers)

            return response_data

    except HTTPException:
        raise
    except Exception as e:
        log.exception(e)
        raise HTTPException(
            status_code=r.status if r else 500,
            detail=ERROR_MESSAGES.SERVER_CONNECTION_ERROR,
        )
    finally:
        if not streaming:
            await cleanup_response(r)


@router.api_route('/{path:path}', methods=['GET', 'POST', 'PUT', 'DELETE'])
async def proxy(path: str, request: Request, user=Depends(get_verified_user)):
    """
    Deprecated: proxy all requests to OpenAI API.
    Disabled by default. Set ENABLE_OPENAI_API_PASSTHROUGH=True to enable.
    """

    if not ENABLE_OPENAI_API_PASSTHROUGH:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='Direct API passthrough is disabled. Set ENABLE_OPENAI_API_PASSTHROUGH=True to enable.',
        )

    body = await request.body()

    # Parse JSON body to resolve model-based routing
    payload = None
    if body:
        try:
            payload = JSONCodec.loads(body)
        except (JSONCodec.JSONDecodeError, ValueError):
            payload = None
    is_streaming_request = bool(payload.get('stream', False)) if isinstance(payload, dict) else False

    idx = 0
    model_id = payload.get('model') if isinstance(payload, dict) else None
    set_audit_model(model_id)
    if model_id:
        models = request.app.state.OPENAI_MODELS
        if not models or model_id not in models:
            await get_all_models(request, user=user)
            models = request.app.state.OPENAI_MODELS
        if model_id in models:
            idx = models[model_id]['urlIdx']

    url, key, api_config = await get_openai_connection_for_user(idx, user)
    base_url = url

    r = None
    streaming = False

    try:
        headers, cookies = await get_headers_and_cookies(request, url, key, api_config, user=user)

        if api_config.get('azure') or api_config.get('provider') == 'azure':
            # Only set api-key header if not using Azure Entra ID authentication
            auth_type = api_config.get('auth_type', 'bearer')
            if auth_type not in ('azure_ad', 'microsoft_entra_id'):
                headers['api-key'] = key

            is_azure_v1 = bool(re.search(r'/openai/v1(?:/|$)', url))

            if is_azure_v1:
                qs = request.url.query
                request_url = f'{url.rstrip("/")}/{path}' + (f'?{qs}' if qs else '')
            else:
                api_version = api_config.get('api_version', '2023-03-15-preview')
                headers['api-version'] = api_version

                payload = JSONCodec.loads(body)
                url, payload = convert_to_azure_payload(url, payload, api_version)
                body = JSONCodec.dumps(payload).encode()

                request_url = f'{url}/{path}?api-version={api_version}'
        else:
            request_url = f'{url}/{path}'

        session = await get_session()
        r = await session.request(
            method=request.method,
            url=request_url,
            data=body,
            headers=headers,
            cookies=cookies,
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
            timeout=get_client_timeout(stream=is_streaming_request),
        )

        # Check if response is SSE
        if 'text/event-stream' in r.headers.get('Content-Type', ''):
            streaming = True
            return StreamingResponse(
                stream_wrapper(r, passthrough=True),
                status_code=r.status,
                headers=_clean_proxy_headers(r.headers),
            )
        else:
            try:
                response_data = await r.json(loads=JSONCodec.loads)
            except Exception:
                response_data = await r.text()

            if r.status >= 400:
                retry_headers = {k: v for k, v in r.headers.items() if k.lower() in ('retry-after', 'retry-after-ms')}
                await publish_model_provider_request_failed(
                    request,
                    actor=user,
                    provider='openai-compatible',
                    base_url=base_url,
                    api_key=key,
                    status=r.status,
                    requested_model=model_id,
                    upstream_error=response_data,
                )
                if isinstance(response_data, (dict, list)):
                    return JSONResponse(status_code=r.status, content=response_data, headers=retry_headers)
                else:
                    return PlainTextResponse(status_code=r.status, content=response_data, headers=retry_headers)

            return response_data

    except HTTPException:
        raise
    except Exception as e:
        log.exception(e)
        # LICENSE covers this Open WebUI error identifier.
        # Do not alter, remove, obscure, or replace it except as LICENSE permits:
        # https://docs.openwebui.com/license.
        raise HTTPException(
            status_code=r.status if r else 500,
            detail='Open WebUI: Server Connection Error',
        )
    finally:
        if not streaming:
            await cleanup_response(r)
