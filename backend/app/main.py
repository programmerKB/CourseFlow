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
# 【檔案用途】後端程式的起點：建立 FastAPI 應用程式，把 api/ 資料夾內各領域的路由掛上去。
#   啟動方式：uvicorn app.main:app（Docker 的 api 容器就是執行這一行）。

import logging
import threading

from fastapi import FastAPI

from .api import admin, auth, catalog, chat, health, instructor, middleware, student
from .agent import voice
from .core.config import settings

log = logging.getLogger('courses')
logging.basicConfig(level=logging.INFO, format='%(message)s')
if settings.chat_stub:
    log.warning('CHAT_STUB=true: the assistants use fixed test rules and do not call the local Llama model.')
# 建立 FastAPI 應用程式（/docs 會顯示這裡的標題與版本）
app = FastAPI(title='大學選課與課程推薦系統', version='3.6.10')


# 啟動時在背景執行緒預先載入語音模型（faster-whisper），第一次語音輸入就不用等。
@app.on_event('startup')
def preload_speech_model():
    # Load Whisper in the background so the first recording does not wait for it.
    if settings.whisper_preload:
        threading.Thread(target=voice.preload, name='whisper-preload', daemon=True).start()


middleware.install(app)
# The order below is the route order (and the order of the OpenAPI document).
for routes in (health, auth, catalog, student, admin, chat, instructor):
    app.include_router(routes.router)
