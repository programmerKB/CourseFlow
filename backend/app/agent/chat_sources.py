# 【檔案用途】產生助理回覆底下的「來源連結」（例如課程查詢、我的課表），讓學生能點進網頁核對。

from urllib.parse import urlencode


# 組一個來源連結：標題 + 網址；有學期 / 班別時把它們放進網址參數。
def source(term_id=None, section_id=None, title='課程查詢', url=None):
    params = {}
    if term_id:
        params['term'] = str(term_id)
    if section_id:
        params['section'] = str(section_id)
    return {
        'title': title, 'url': url or ('/courses?' + urlencode(params) if params else '/courses'),
        **({'term_id': params['term']} if term_id else {}),
        **({'section_id': params['section']} if section_id else {}),
    }
