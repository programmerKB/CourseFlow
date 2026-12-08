"""Course assistant routes: text chat and voice chat (both answered by agent/chat.py)."""
# 【檔案用途】選課助理 API：文字 POST /chat、語音 POST /chat/voice（限學生）。
#   兩者最後都交給 agent/chat.py 的 handle_chat()；語音先經 agent/voice.py 轉成文字。

import asyncio
import time
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field, TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool

from ..agent import voice
from ..core.auth import student_user
from ..core.db import get_db
from ..core.errors import DomainError
from ..core.schemas import StrictModel, UUIDStr
from .common import OptionalRequestKey, RequestKey, prefix

router = APIRouter()


# 文字助理的輸入：訊息、學期、選擇的班別或研究方向（選填）。
class ChatInput(StrictModel):
    message: str = Field(min_length=1, max_length=1000)
    term_id: UUIDStr | None = None
    section_id: UUIDStr | None = Field(default=None, description='學生點選的候選班別，須附原指令與 choice_key。')
    choice_key: str | None = Field(default=None, min_length=1, max_length=200,
                                  description='顯示候選班別時由助理回傳的確認識別碼。')
    track_code: str | None = Field(default=None, max_length=64, description='先前選定的研究方向，用於接續試排。')


# 回覆底下的來源連結。
class ChatSource(StrictModel):
    title: str
    url: str
    term_id: UUIDStr | None = None
    section_id: UUIDStr | None = None


# 助理加退選的結果（選課狀態、學分、確認信 ID…）。
class ChatEnrollment(StrictModel):
    status: Literal['ENROLLED', 'DROPPED', 'PENDING', 'CANCELLED'] = Field(
        description='ENROLLED 加選、DROPPED 加退選期間退選、PENDING 初選期間登記（待分發）、CANCELLED 初選期間取消登記。')
    term_id: UUIDStr
    enrollment_id: UUIDStr | None = Field(default=None, description='加選或退選的修課 ID；取消初選登記時為空。')
    application_id: UUIDStr | None = Field(default=None, description='初選登記或取消登記的登記 ID。')
    section_id: UUIDStr
    course_code: str | None = None
    school_code: str
    school_name: str
    department_name: str
    course_title: str
    section_no: str
    total_credits: str
    remaining: int
    submitted_at: datetime
    notification_id: UUIDStr | None = Field(default=None, description='正式加選建立的確認信事件；退選為空。')


# 回覆附帶的 Agent 追蹤資訊（圖名稱、模型、意圖、使用的工具）。
class ChatAgent(StrictModel):
    graph: str
    model: str
    intent: str
    tools: list[str]
    llm: dict | None = Field(default=None, description='本機模型伺服器回報的模型、token 數與耗時；CHAT_STUB 時為 {"stub": true}；'
                                                       '完整句型由本機規則判讀、未呼叫模型時為 {"local_rules": true}。')


# 助理回覆的完整格式。
class ChatOutput(StrictModel):
    mode: Literal['simple_chat', 'sql_query', 'student_query', 'recommendation', 'clarify', 'add_course', 'drop_course']
    answer: str
    sources: list[ChatSource]
    as_of: datetime
    request_id: str
    language: Literal['en', 'zh'] | None = Field(default=None, description='助理回覆語言，用於語音朗讀。')
    recommendation: dict | None = None
    action: ChatEnrollment | None = None
    registration: dict | None = None
    choices: list[dict] | None = None
    choice_total: int | None = None
    choice_action: Literal['add', 'drop', 'apply', 'cancel'] | None = None
    choice_key: str | None = None
    agent: ChatAgent | None = Field(default=None, description='LangGraph 流程（英文加退選或中文查詢）的模型、執行的工具與模型伺服器證據。')
    track_choices: list[dict] | None = None
    transcript: str | None = None
    transcript_status: Literal['CLEAR', 'UNCLEAR', 'SILENT'] | None = None


# POST /chat：文字助理。
# 路由收到請求才載入 agent.chat 及 LangGraph。
@router.post(prefix + '/chat', response_model=ChatOutput, response_model_exclude_unset=True)
async def chat(body: ChatInput, request: Request, request_key: OptionalRequestKey = None,
               user=Depends(student_user), db=Depends(get_db)):
    from ..agent.chat import handle_chat
    return await handle_chat(db, user, body.message, body.term_id, request.state.request_id, request_key=request_key,
                             selected_section=body.section_id, choice_key=body.choice_key, track_context=body.track_code)


# POST /chat/voice：語音助理（上傳錄音 → 轉寫 → 與文字相同的處理）。
@router.post(prefix + '/chat/voice', openapi_extra=voice.FORM_SCHEMA,
             response_model=ChatOutput, response_model_exclude_unset=True)
async def chat_voice(request: Request, request_key: RequestKey, user=Depends(student_user), db=Depends(get_db)):
    from ..agent.chat import handle_chat, resolve_term_id
    from ..agent.chat_enrollment import existing_response, fingerprint

    deadline = time.monotonic() + 30
    transcript = ''
    try:
        async with asyncio.timeout(30):
            audio, media_type, term_id, track_code = await voice.receive_audio(request)
            try:
                term_id = TypeAdapter(UUIDStr | None).validate_python(term_id)
            except ValidationError:
                raise DomainError(422, 'VALIDATION_ERROR', '學期識別碼格式不正確。') from None
            term_id = resolve_term_id(term_id)
            digest = fingerprint(term_id, 'CHAT_VOICE', audio)
            replay = await run_in_threadpool(existing_response, user, term_id, request_key, digest)
            if replay is not None:
                return replay
            transcript = await voice.recognize(audio, media_type, request.state.request_id)
            del audio
            result = await handle_chat(db, user, transcript, term_id, request.state.request_id,
                                       request_key=request_key, digest=digest, channel='CHAT_VOICE',
                                       track_context=track_code, deadline=deadline)
            return {'transcript': transcript, 'transcript_status': 'CLEAR', **result}
    except TimeoutError:
        if not transcript:
            raise voice.unavailable() from None
        # Speech was recognised; the assistant (usually the local model's first load) ran out of time.
        from ..agent.chat import UNAVAILABLE_MESSAGES
        from ..agent.i18n import is_english
        message = ('The assistant timed out. Your transcript was kept so you can retry.'
                   if is_english(transcript) else UNAVAILABLE_MESSAGES['LLAMA_TIMEOUT'] + '辨識文字已保留，可稍後重送。')
        raise DomainError(503, 'CHAT_UNAVAILABLE', message,
                          {'mode': 'unavailable', 'reason_code': 'LLAMA_TIMEOUT', 'transcript': transcript,
                           'transcript_status': 'CLEAR', 'language': 'en' if is_english(transcript) else 'zh'}) from None
    except DomainError as error:
        if not transcript:
            raise
        raise DomainError(error.status, error.code, error.message,
                          {'transcript': transcript, 'transcript_status': 'CLEAR', **(error.details or {})}) from None
