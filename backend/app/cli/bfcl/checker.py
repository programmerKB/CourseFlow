"""BFCL AST substring matching (Patil et al., ICML 2025, Section 4.1 and Appendix H).

* Prompting-mode output is decoded with Python's ``ast`` module into keyword-argument calls,
  e.g. ``[add_course(course="CS101", section="A")]``.
* A call is correct when the function name matches exactly, every required parameter is present,
  no parameter outside the possible answer is given (parameter hallucination), each value has the
  documented type, and each value is one of the possible answers. Strings are compared
  case-insensitively after removing whitespace and the punctuation , . / - _ * ^.
* An optional parameter may be omitted only when its possible answers include "".
* Parallel calls are matched without regard to order and all-or-nothing: every ground-truth call
  must be matched and no call may be left over.
"""
# 【檔案用途】BFCL 的 AST 比對評分：模型輸出的函式呼叫，與標準答案逐一比對函式名稱、參數型別與值。

import ast
import re

STRIP = re.compile(r'[\s,./\-_*^]')


# 模型輸出無法解析成函式呼叫清單。
class DecodeError(ValueError):
    pass


# 字串比對前的正規化（去標點、轉小寫）。
def standardize(value):
    return STRIP.sub('', str(value)).lower()


# 取出 AST 節點的函式名稱（含 a.b 形式）。
def call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return call_name(node.value) + '.' + node.attr
    raise DecodeError('unsupported function name')


# 模型文字 → 函式呼叫清單；格式不對拋出 DecodeError。
def decode(text):
    """Model text -> [{name: {param: value}}]. Raises DecodeError when it is not a call list."""
    if not isinstance(text, str) or not text.strip():
        raise DecodeError('empty output')
    body = text.strip()
    fenced = re.search(r'```(?:python|json|tool_code)?\s*(.*?)```', body, re.S)
    if fenced:
        body = fenced.group(1).strip()
    start = body.find('[')
    if start >= 0 and body.rfind(']') > start:
        body = body[start:body.rfind(']') + 1]
    elif not re.match(r'^[A-Za-z_][\w.]*\s*\(.*\)\s*$', body, re.S):
        raise DecodeError('no function call found')
    try:
        tree = ast.parse(body, mode='eval').body
    except SyntaxError:
        raise DecodeError('not valid Python call syntax') from None
    nodes = tree.elts if isinstance(tree, (ast.List, ast.Tuple)) else [tree]
    calls = []
    for node in nodes:
        if not isinstance(node, ast.Call):
            raise DecodeError('list item is not a call')
        if node.args:
            raise DecodeError('positional arguments')
        args = {}
        for keyword in node.keywords:
            if keyword.arg is None:
                raise DecodeError('**kwargs')
            args[keyword.arg] = resolve(keyword.value)
        calls.append({call_name(node.func): args})
    return calls


# 把 AST 參數值轉成 Python 值（規則與 BFCL 相同）。
def resolve(node):
    """Argument value as BFCL's resolve_ast_by_type: a bare name such as ``true`` stays the string
    "true", so it later fails the type check instead of the decode step."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        return -node.operand.value
    if isinstance(node, (ast.List, ast.Tuple)):
        return [resolve(item) for item in node.elts]
    if isinstance(node, ast.Dict):
        return {resolve(key): resolve(value) for key, value in zip(node.keys, node.values)}
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, (ast.Call, ast.Attribute, ast.BinOp)):
        return ast.unparse(node)
    raise DecodeError('unsupported argument')


# 參數值型別是否符合函式文件。
def type_ok(value, expected):
    if expected == 'string':
        return isinstance(value, str)
    if expected == 'integer':
        return isinstance(value, int) and not isinstance(value, bool)
    if expected in ('float', 'number'):
        # Python only: an int may be given where a float is expected; a float is never an int.
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == 'boolean':
        return isinstance(value, bool)
    if expected in ('array', 'tuple'):
        return isinstance(value, (list, tuple))
    if expected == 'dict':
        return isinstance(value, dict)
    return True


# 參數值是否在可接受答案之中。
def value_ok(value, possible):
    if value == '' and '' in possible:
        return True  # an explicitly empty optional parameter counts as omitted
    for answer in possible:
        if answer == '':
            continue
        if isinstance(answer, str) and isinstance(value, str):
            if standardize(answer) == standardize(value):
                return True
        elif isinstance(answer, bool) or isinstance(value, bool):
            if answer is value:
                return True
        elif answer == value:
            return True
    return False


# 比對一個模型呼叫與一個標準答案，回傳（是否正確, 錯誤類型, 細節）。
def check_call(call, doc, possible):
    """One model call against one ground-truth call. Returns (ok, error_type, detail)."""
    name, args = next(iter(call.items()))
    expected_name, answers = next(iter(possible.items()))
    if name != expected_name:
        return False, 'function_mismatch', f'{name} != {expected_name}'
    properties = doc['parameters'].get('properties', {})
    for param in doc['parameters'].get('required', []):
        if param not in args:
            return False, 'missing_required', param
    for param, value in args.items():
        if param not in properties or param not in answers:
            return False, 'parameter_hallucination', param
        if not (value == '' and '' in answers[param]) and not type_ok(value, properties[param].get('type')):
            return False, 'type_mismatch', f'{param}={value!r}'
        if not value_ok(value, answers[param]):
            return False, 'value_mismatch', f'{param}={value!r}'
    for param, values in answers.items():
        if param not in args and '' not in values:
            return False, 'missing_required', param
    return True, None, None


# 全部呼叫都要配對成功（不限順序）才算對。
def match_all(calls, docs, ground_truth):
    """All-or-nothing, order-agnostic matching of model calls to ground-truth calls."""
    if len(calls) != len(ground_truth):
        return False, 'wrong_count', f'{len(calls)} calls, expected {len(ground_truth)}'
    first_error = None

    # 回溯搜尋：嘗試各種配對方式。
    def solve(remaining_calls, remaining_truth):
        nonlocal first_error
        if not remaining_truth:
            return True
        truth, rest = remaining_truth[0], remaining_truth[1:]
        doc = docs.get(next(iter(truth)))
        for index, call in enumerate(remaining_calls):
            if doc is None:
                break
            ok, error, detail = check_call(call, doc, truth)
            if ok and solve(remaining_calls[:index] + remaining_calls[index + 1:], rest):
                return True
            if not ok and first_error is None:
                first_error = (error, detail)
        return False

    if solve(list(calls), list(ground_truth)):
        return True, None, None
    error, detail = first_error or ('function_mismatch', 'no matching call')
    return False, error, detail


# 為一題評分（解析失敗也算錯）。
def evaluate(category, calls, docs, ground_truth):
    """Score decoded calls (or None when decoding failed) for one BFCL entry.

    Irrelevance passes when the model makes no call; relevance passes when it makes at least one
    (BFCL hallucination measure). Other categories use AST matching.
    """
    if category == 'irrelevance':
        return (True, None, None) if not calls else (False, 'irrelevance_call', f'{len(calls)} call(s)')
    if category == 'relevance':
        return (True, None, None) if calls else (False, 'relevance_no_call', 'no call')
    if calls is None:
        return False, 'decode_error', 'output is not a function call list'
    return match_all(calls, docs, ground_truth)
