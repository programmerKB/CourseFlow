"""Mask personal data before a message is sent to the language model (both assistants)."""
# 【檔案用途】送給 Llama 之前遮蔽學生本人的帳號、姓名、學號、電子郵件、密碼與權杖等個資。
#   查詢助理（chat.py）與選課 Agent（registration_agent.py）都經過這裡，兩條路徑送出的資料範圍相同。
#   規則把關與課號比對仍使用原句；課號（CS101、NTNU-EE-005）不會被遮蔽。
# 【呼叫者】agent/chat.py 的 classify()、agent/registration_agent.py 的 model_input()

import re

from ..core.models import Student, User

MASK = {'zh': '[個資]', 'en': '[redacted]'}
PATTERNS = (r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', r'(?i)bearer\s+\S+',
            r'(?i)(?:password|密碼|token|api[_ -]?key|session)\s*[:=：]?\s*\S+',
            r'\b[A-Za-z]\d{9}\b', r'\b\d{7,}\b', r'\b[A-Za-z0-9_-]{24,}\b',
            r'\b[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}\b', r'\b09\d{2}[- ]?\d{3}[- ]?\d{3}\b',
            r'(?<![A-Za-z0-9])[Bb]\d{7,}(?![A-Za-z0-9])')


# 遮蔽訊息中學生本人的帳號、姓名、學號與常見的個資格式（遮蔽標記跟著訊息語言）。
def redact(db, user, message, language='zh'):
    mask = MASK.get(language, MASK['zh'])
    identifiers = [user.get('login'), user.get('display_name')]
    account = db.get(User, user['id'])
    student = db.get(Student, user['student_id']) if user.get('student_id') else None
    identifiers += [account.email if account else None, student.student_no if student else None,
                    student.name if student else None]
    # Longest first, so "王小明" is masked before a shorter name inside it. One-character values
    # (a section letter, for example) are not masked.
    for value in sorted({value.strip() for value in identifiers if value and len(value.strip()) >= 2},
                        key=len, reverse=True):
        message = re.sub(re.escape(value), mask, message, flags=re.I)
    for pattern in PATTERNS:
        message = re.sub(pattern, mask, message)
    return message
