"""Registration business rules and transactions used by the web routes and the assistants:
admission (eligibility rules), registration (locks, transactions, allocation), catalog (term and section
queries), admin, instructor (rosters and grades), gmail (email)."""
# 【資料夾用途】選課業務邏輯，網頁 API 與助理（Agent）都呼叫這裡，所以兩邊規則一定相同（老師需求：兩入口一致）。
#   admission.py     選課資格 7 項檢查：衝堂、18 學分、先修、名額…（純規則，最先讀）
#   registration.py  加退選、初選登記、分發的交易：加鎖、重送檢查、排入確認信（最重要）
#   catalog.py       學期、課程、班別查詢（只讀）
#   instructor.py    教師名單與成績；admin.py 教務管理；gmail.py 確認信與 Gmail API
