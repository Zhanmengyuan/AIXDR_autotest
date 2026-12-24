"""判定类 LLM-judge 的输入处理：
- 剥离平台结论字段（RESULT/AI_RESULT/ALERT_RESULT_FLAG 等），避免 judge 照抄平台标签
- 提取核心证据字段（HTTP 请求/响应、载荷、进程/文件/登录等）并优先展示
- 组装结论研判的 user prompt
"""
import json
from typing import Any, Dict

# 平台结论类字段（喂给 judge 前剥离）
VERDICT_FIELDS = {
    "RESULT", "AI_RESULT", "ALERT_RESULT_FLAG",
    "LLM_JUDGE_DESC", "LLM_JUDGE_FLAG", "LLM_JUDGE_RESULT",
    "HANDLE_RESULT", "HANDLE_STATUS",
}
_VERDICT_LOWER = {k.lower() for k in VERDICT_FIELDS}

# 核心证据字段（优先展示）
EVIDENCE_FIELDS = [
    "HTTP_METHOD", "HTTP_REQ_URI", "HTTP_REQ_HOST", "HTTP_REQ_LINE", "HTTP_REQ_HDR", "HTTP_REQ_BODY",
    "HTTP_RESP_CODE", "HTTP_RESP_LINE", "HTTP_RESP_HDR", "HTTP_RESP_BODY",
    "ATCK_PAYLOAD", "PAYLOAD2S", "PAYLOAD2C",
    "FILE_NAME", "FILE_PATH", "FILE_CHECKSUM",
    "MAIN_PROCESS_NAME", "MAIN_PROCESS_PATH", "MAIN_PROCESS_CMD",
    "TARGET_PROCESS_PATH", "TARGET_PROCESS_CMD",
    "LOGIN_USER", "LOGIN_RESULT",
]
_EVIDENCE_SET = set(EVIDENCE_FIELDS)
MAX_STR_LEN = 2000


def _is_verdict_field(key: Any) -> bool:
    k = str(key)
    return k in VERDICT_FIELDS or k.lower() in _VERDICT_LOWER


def sanitize(obj: Any) -> Any:
    """递归移除平台结论字段"""
    if isinstance(obj, dict):
        return {k: sanitize(v) for k, v in obj.items() if not _is_verdict_field(k)}
    if isinstance(obj, list):
        return [sanitize(v) for v in obj]
    return obj


def _trim(v: Any) -> Any:
    if isinstance(v, str) and len(v) > MAX_STR_LEN:
        return v[:MAX_STR_LEN] + "...(truncated)"
    return v


def extract_evidence(obj: Any, out: Dict[str, Any] = None) -> Dict[str, Any]:
    """递归收集核心证据字段（HTTP 请求/响应/载荷/进程/登录等）"""
    if out is None:
        out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _is_verdict_field(k):
                continue
            if k in _EVIDENCE_SET and v not in (None, "", [], {}):
                out[k] = _trim(v)
            elif isinstance(v, (dict, list)):
                extract_evidence(v, out)
    elif isinstance(obj, list):
        for it in obj:
            if isinstance(it, (dict, list)):
                extract_evidence(it, out)
    return out


def build_conclusion_user_prompt(name: str, judgement_category: str, raw_data: Any,
                                  max_raw_len: int = 12000) -> str:
    """组装结论研判的 user prompt（已去平台结论字段 + 突出核心证据）"""
    clean = sanitize(raw_data)
    evidence = extract_evidence(clean)
    raw_str = json.dumps(clean, ensure_ascii=False)[:max_raw_len]
    return (
        f"【告警/事件名称】{name or ''}\n"
        f"【专项类型/通用研判】{judgement_category or ''}\n\n"
        f"【核心证据（HTTP请求/响应/载荷/进程等）】\n{json.dumps(evidence, ensure_ascii=False)}\n\n"
        f"【原始数据（已去除平台结论字段，不得依据平台标签下结论）】\n{raw_str}\n\n"
        "请仅依据以上原始证据（重点分析 HTTP 请求与响应内容）独立研判本次攻击是否成功/失败，"
        "按输出格式返回 JSON。"
    )
