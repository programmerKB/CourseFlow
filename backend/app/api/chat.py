"""Course assistant routes: text chat and voice chat (both answered by assistant/chat.py)."""
import asyncio
import time
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field, TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool

from ..assistant import voice
from ..core.auth import student_user
from ..core.db import get_db
from ..core.errors import DomainError
from ..core.schemas import StrictModel, UUIDStr
from .common import OptionalRequestKey, RequestKey, prefix

router = APIRouter()


class ChatInput(StrictModel):
    message: str = Field(min_length=1, max_length=1000)
    term_id: UUIDStr | None = None
    section_id: UUIDStr | None = Field(default=None, description='學生明確點選的候選班別，須附原加選指令。')
    track_code: str | None = Field(default=None, max_length=64, description='先前選定的研究方向，用於接續試排。')


class ChatSource(StrictModel):
    title: str
    url: str
    term_id: UUIDStr | None = None
    section_id: UUIDStr | None = None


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


class ChatAgent(StrictModel):
    graph: str
    model: str
    intent: str
    tools: list[str]
    llm: dict | None = Field(default=None, description='本機模型伺服器回報的模型、token 數與耗時；CHAT_STUB 時為 {"stub": true}；'
                                                       '完整句型由本機規則判讀、未呼叫模型時為 {"local_rules": true}。')


class ChatOutput(StrictModel):
    mode: Literal['simple_chat', 'sql_query', 'student_query', 'recommendation', 'clarify', 'add_course', 'drop_course']
    answer: str
    sources: list[ChatSource]
    as_of: datetime
    request_id: str
    recommendation: dict | None = None
    action: ChatEnrollment | None = None
    registration: dict | None = None
    choices: list[dict] | None = None
    choice_total: int | None = None
    choice_action: Literal['add', 'drop', 'apply', 'cancel'] | None = None
    agent: ChatAgent | None = Field(default=None, description='LangGraph 流程（英文加退選或中文查詢）的模型、執行的工具與模型伺服器證據。')
    track_choices: list[dict] | None = None
    transcript: str | None = None
    transcript_status: Literal['CLEAR', 'UNCLEAR', 'SILENT'] | None = None


# assistant.chat is imported inside the routes: it loads LangGraph, which the API does not need at startup.
@router.post(prefix + '/chat', response_model=ChatOutput, response_model_exclude_unset=True)
async def chat(body: ChatInput, request: Request, request_key: OptionalRequestKey = None,
               user=Depends(student_user), db=Depends(get_db)):
    from ..assistant.chat import handle_chat
    return await handle_chat(db, user, body.message, body.term_id, request.state.request_id, request_key=request_key,
                             selected_section=body.section_id, track_context=body.track_code)


@router.post(prefix + '/chat/voice', openapi_extra=voice.FORM_SCHEMA,
             response_model=ChatOutput, response_model_exclude_unset=True)
async def chat_voice(request: Request, request_key: RequestKey, user=Depends(student_user), db=Depends(get_db)):
    from ..assistant.chat import handle_chat, resolve_term_id
    from ..assistant.chat_enrollment import existing_response, fingerprint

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
        from ..assistant.chat import UNAVAILABLE_MESSAGES
        raise DomainError(503, 'CHAT_UNAVAILABLE', UNAVAILABLE_MESSAGES['LLAMA_TIMEOUT'] + '辨識文字已保留，可稍後重送。',
                          {'mode': 'unavailable', 'reason_code': 'LLAMA_TIMEOUT', 'transcript': transcript,
                           'transcript_status': 'CLEAR'}) from None
    except DomainError as error:
        if not transcript:
            raise
        raise DomainError(error.status, error.code, error.message,
                          {'transcript': transcript, 'transcript_status': 'CLEAR', **(error.details or {})}) from None
