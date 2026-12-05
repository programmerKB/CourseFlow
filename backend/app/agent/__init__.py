"""Course assistant: Chinese LangGraph assistant (chat), English add/drop agent, explicit Chinese
commands (chat_enrollment), voice transcription, research recommendations and roadmaps."""
# 【資料夾用途】選課助理（Agent）：學生用中文或英文、文字或語音跟系統對話。
#   chat.py            中文助理（LangGraph：intent → read_tools），也是所有對話的總入口
#   english_agent.py   英文加退選 Agent（老師需求 T-01、T-09、T-10、T-11）
#   chat_enrollment.py 中文明確指令「我要加選 CS101 A 班」直接送出
#   voice.py           語音轉文字（faster-whisper）；recommendation.py / roadmap.py 推薦與研究路徑
