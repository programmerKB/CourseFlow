"""API entry point (``uvicorn app.main:app``): creates the FastAPI app and mounts the routers.

The routes live in ``app/api/``, one module per area:

  health.py      /health/live, /health/ready
  auth.py        /auth/login, /auth/me, /auth/logout
  catalog.py     public terms, schools, departments, topics and sections
  student.py     /me/...: initial applications, add/drop, plan confirmation, timetable
  admin.py       /admin/...: terms, sections, publishing, allocation, notifications, LLM metrics
  chat.py        /chat and /chat/voice (the course assistant)
  instructor.py  /instructor/...: own sections, rosters and grades
  middleware.py  request IDs, same-origin check, security headers and JSON error bodies
"""
import logging
import threading

from fastapi import FastAPI

from .api import admin, auth, catalog, chat, health, instructor, middleware, student
from .assistant import voice
from .core.config import settings

log = logging.getLogger('courses')
logging.basicConfig(level=logging.INFO, format='%(message)s')
if settings.chat_stub:
    log.warning('CHAT_STUB=true: the assistants use fixed test rules and do not call the local Llama model.')
app = FastAPI(title='大學選課與課程推薦系統', version='3.3.1')


@app.on_event('startup')
def preload_speech_model():
    # Load Whisper in the background so the first recording does not wait for it.
    if settings.whisper_preload:
        threading.Thread(target=voice.preload, name='whisper-preload', daemon=True).start()


middleware.install(app)
# The order below is the route order (and the order of the OpenAPI document).
for routes in (health, auth, catalog, student, admin, chat, instructor):
    app.include_router(routes.router)
