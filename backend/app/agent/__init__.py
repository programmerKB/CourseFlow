"""Course assistant: the query assistant (chat), the Chinese/English registration agent, local rules for
complete Chinese commands (chat_enrollment), reply language (i18n), voice, recommendations and roadmaps."""
# 【資料夾用途】選課助理（Agent）：學生用中文或英文、文字或語音跟系統對話。
#   chat.py               查詢助理（LangGraph：intent → read_tools），也是所有對話的總入口
#   registration_agent.py 選課 Agent：中英文自然語言加退選（老師需求 T-01、T-09、T-10、T-11）
#   chat_enrollment.py    中文完整指令「我要加選 CS101 A 班」的本機規則（不必呼叫模型）
#   i18n.py               回覆語言：中英文文字與課名、學校、系所的英文名稱
#   voice.py           語音轉文字（faster-whisper）；recommendation.py / roadmap.py 推薦與研究路徑
