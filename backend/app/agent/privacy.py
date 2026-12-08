"""Mask personal data in model requests and stored voice responses."""
# 【檔案用途】送給 Llama 或保存語音重送結果前，遮蔽帳號、姓名、學號、電子郵件、密碼與權杖等個資。
#   查詢助理（chat.py）與選課 Agent（registration_agent.py）都經過這裡，兩條路徑送出的資料範圍相同。
#   規則把關與課號比對仍使用原句；課號（CS101、NTNU-EE-005）不會被遮蔽。
# 【呼叫者】查詢與選課 Agent、chat_enrollment.py 的語音重送處理。

import re

from ..core.models import Student, User

MASK = {'zh': '[個資]', 'en': '[redacted]'}
PASSWORD_LABEL = (r'(?<![A-Za-z0-9_])(?:password|passwd|pass[ -]?phrase)(?![A-Za-z0-9_])|'
                  r'(?:登入)?密碼|(?:通關)?密語|口令')
TOKEN_LABEL = (r'(?<![A-Za-z0-9_])(?:(?:access[ \t]+|refresh[ \t]+)?token|'
               r'api[_ -]?key|session(?:[_ -]id)?)(?![A-Za-z0-9_])|權杖')
QUOTED_SECRET = r'"[^"\n]*"|“[^”\n]*”|「[^」\n]*」|『[^』\n]*』|\'[^\'\n]*\''
ASSIGNMENT = (r"[ \t]*(?:(?:is(?![A-Za-z0-9_])|['’]s\b|是|為|为)[ \t]*)?"
              r"(?:[:=][ \t]*(?:\r?\n[ \t]*)?)?")
# An unquoted passphrase can contain spaces. End it at a sentence boundary, not at the first word.
PASSPHRASE = r'[^;\r\n。、]+?(?=$|[;\r\n。、]|[.!?](?=[ \t\r\n]|$))'
PII_PATTERN = re.compile(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\bbearer\s+\S+|'
                         rf'(?:{PASSWORD_LABEL}){ASSIGNMENT}(?:{QUOTED_SECRET}|{PASSPHRASE})|'
                         rf'(?:{TOKEN_LABEL}){ASSIGNMENT}(?:{QUOTED_SECRET}|[^\s,;。；、]+)|'
                         r'(?<![A-Za-z0-9])(?:\+886[- ]?|0)9\d{2}(?:[- ]?\d{3}){2}(?![A-Za-z0-9])|'
                         r'(?<![A-Za-z0-9])(?:[A-Za-z]\d{9}|B?\d{7,})(?![A-Za-z0-9])|'
                         r'\b[A-Za-z0-9_-]{24,}\b|\b[0-9a-f]{8}-[0-9a-f-]{27,}\b', re.I)
# Translate full-width ASCII for matching only. Each character keeps its original offset.
ASCII_WIDTH = {point: point - 0xFEE0 for point in range(0xFF01, 0xFF5F)}
ASCII_WIDTH[0x3000] = 0x20
ASCII_WIDTH.update(dict.fromkeys(map(ord, '‐‑‒–—−'), ord('-')))
INTENT_TRACE_FIELDS = frozenset(('intent', 'weekday', 'has_seats', 'negated', 'other_person', 'explicit_request'))


def mask_matches(message, pattern, mask):
    parts, start = [], 0
    for match in pattern.finditer(message.translate(ASCII_WIDTH)):
        parts.extend((message[start:match.start()], mask))
        start = match.end()
    parts.append(message[start:])
    return ''.join(parts)


# 遮蔽訊息中學生本人的帳號、姓名、學號與常見的個資格式（遮蔽標記跟著訊息語言）。
def redact(db, user, message, language='zh'):
    mask = MASK.get(language, MASK['zh'])
    identifiers = [user.get('login'), user.get('display_name')]
    account = db.get(User, user['id'])
    student = db.get(Student, user['student_id']) if user.get('student_id') else None
    identifiers += [account.email if account else None, student.student_no if student else None,
                    student.name if student else None]
    message = mask_matches(message, PII_PATTERN, mask)
    # Longest first, so "王小明" is masked before a shorter name inside it. One-character values
    # (a section letter, for example) are not masked.
    normalized = {value.translate(ASCII_WIDTH).strip() for value in identifiers if value}
    names = sorted((value for value in normalized if len(value) >= 2), key=len, reverse=True)
    if names:
        pattern = re.compile('|'.join(re.escape(value) for value in (mask, *names)), re.I)
        message = mask_matches(message, pattern, mask)
    return message
