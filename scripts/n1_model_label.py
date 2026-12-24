#!/usr/bin/env python3
"""
用大模型对 N1 人工判定样本（轨道B告警 + 事件）预打研判结论（作为 N1 标注参考）。

数据来源：
  · 告警: aixdr_data 导出的 es_alarms.ndjson（n1_alarm 的 30 条轨道B告警）
  · 事件: aixdr_data 导出的 es_events.ndjson + es_alarms.ndjson（关联告警）

输出：
  · data/n1_model_predictions.json   每条: {biz_id, type, model, conclusion, reason}
  · 更新 data/n1_alarm.json / data/n1_event.json 的 label（可用 --apply 写入）

用法：
  python scripts/n1_model_label.py --model glm-5.2
"""
import argparse
import concurrent.futures
import json
import os
import sys
import zipfile
from typing import Any, Dict, List

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, REPO_DIR)

from core.config_loader import ConfigLoader  # noqa: E402

AIXDR_DATA_DIR = "/Users/mengyuan/Documents/AIXDR_projects/aixdr_data"
ALARM_ZIP_1 = os.path.join(AIXDR_DATA_DIR, "aixdr_alarm_export_20261222_141803.zip")
ALARM_ZIP_2 = os.path.join(AIXDR_DATA_DIR, "aixdr_alarm_export_20261222_144019.zip")
ALARM_ZIP_3 = os.path.join(AIXDR_DATA_DIR, "aixdr_alarm_export_20261222_150902.zip")
ALARM_ZIP_4 = os.path.join(AIXDR_DATA_DIR, "aixdr_alarm_export_20261222_171058.zip")
ALARM_ZIPS = [ALARM_ZIP_1, ALARM_ZIP_2, ALARM_ZIP_3, ALARM_ZIP_4]
EVENT_ZIP = os.path.join(AIXDR_DATA_DIR, "aixdr_event_export_20261222_141941.zip")
PROMPT_PATH = os.path.join(REPO_DIR, "skills", "judge_prompts", "conclusion_judge.md")

RELATED_ALARM_FIELDS = [
    "SNOW_ID", "ALERT_NAME", "ALERT_CAT_FIRST", "ALERT_CAT_SECOND", "ALERT_DESC",
    "RESULT", "AI_RESULT", "ALERT_RESULT_FLAG",
    "ATTACKER_IP", "VICTIM_IP", "VICTIM_PORT", "PROTOCOL", "DIRECTION",
    "HTTP_METHOD", "HTTP_REQ_URI", "HTTP_REQ_LINE", "HTTP_REQ_BODY",
    "HTTP_RESP_CODE", "HTTP_RESP_BODY",
    "ATCK_PAYLOAD", "PAYLOAD2S", "PAYLOAD2C",
    "FILE_NAME", "FILE_PATH", "FILE_CHECKSUM", "FILE_SIZE",
    "MAIN_PROCESS_NAME", "MAIN_PROCESS_PATH", "MAIN_PROCESS_CMD",
    "TARGET_PROCESS_PATH", "TARGET_PROCESS_CMD", "AFFECTED_ASSET_INFO",
]
MAX_RELATED_ALARMS = 10
MAX_STR_LEN = 2000

# 平台结论类字段：喂给模型前剥离，避免模型照抄结论而非基于证据研判
VERDICT_FIELDS = {
    "RESULT", "AI_RESULT", "ALERT_RESULT_FLAG",
    "LLM_JUDGE_DESC", "LLM_JUDGE_FLAG", "LLM_JUDGE_RESULT",
    "HANDLE_RESULT", "HANDLE_STATUS",
}

# 作为“核心证据”优先展示的字段
EVIDENCE_FIELDS = [
    "HTTP_METHOD", "HTTP_REQ_URI", "HTTP_REQ_HOST", "HTTP_REQ_LINE", "HTTP_REQ_HDR", "HTTP_REQ_BODY",
    "HTTP_RESP_CODE", "HTTP_RESP_LINE", "HTTP_RESP_HDR", "HTTP_RESP_BODY",
    "ATCK_PAYLOAD", "PAYLOAD2S", "PAYLOAD2C",
    "FILE_NAME", "FILE_PATH", "FILE_CHECKSUM",
    "MAIN_PROCESS_NAME", "MAIN_PROCESS_PATH", "MAIN_PROCESS_CMD",
    "TARGET_PROCESS_PATH", "TARGET_PROCESS_CMD",
    "LOGIN_USER", "LOGIN_RESULT",
]


def load_ndjson_zip(zip_path: str, member: str) -> Dict[str, dict]:
    """加载 ES bulk 格式 ndjson（meta + source 两行一组）"""
    z = zipfile.ZipFile(zip_path)
    lines = [l for l in z.read(member).decode("utf-8").splitlines() if l.strip()]
    docs = {}
    i = 0
    while i < len(lines):
        meta = json.loads(lines[i])
        src = json.loads(lines[i + 1]) if i + 1 < len(lines) else {}
        _id = str(meta.get("index", {}).get("_id"))
        docs[_id] = src
        i += 2
    return docs


def trim_val(v: Any, maxlen: int = MAX_STR_LEN) -> Any:
    if isinstance(v, str) and len(v) > maxlen:
        return v[:maxlen] + "...(truncated)"
    return v


def sanitize(obj: Any) -> Any:
    """递归移除平台结论类字段（RESULT/AI_RESULT 等），只保留原始证据"""
    if isinstance(obj, dict):
        return {k: sanitize(v) for k, v in obj.items() if k not in VERDICT_FIELDS}
    if isinstance(obj, list):
        return [sanitize(v) for v in obj]
    return obj


def extract_evidence(src: dict) -> dict:
    """提取核心证据字段（HTTP请求/响应、载荷、进程文件等）"""
    ev = {}
    for k in EVIDENCE_FIELDS:
        v = src.get(k)
        if v not in (None, "", [], {}):
            ev[k] = trim_val(v)
    return ev


def curate_related_alarm(src: dict) -> dict:
    src = sanitize(src)
    out = extract_evidence(src)
    for k in ["SNOW_ID", "ALERT_NAME", "ALERT_CAT_FIRST", "ALERT_CAT_SECOND", "ALERT_DESC",
              "ATTACKER_IP", "VICTIM_IP", "VICTIM_PORT", "PROTOCOL", "DIRECTION", "AFFECTED_ASSET_INFO"]:
        if k in src and src[k] not in (None, "", [], {}):
            out[k] = trim_val(src[k])
    return out


def build_alarm_payload(sample_id: str, alarm_doc: dict) -> str:
    clean_doc = sanitize(alarm_doc)
    info = {
        "告警名称": alarm_doc.get("ALERT_NAME", ""),
        "一级类型": alarm_doc.get("ALERT_CAT_FIRST", ""),
        "二级类型": alarm_doc.get("ALERT_CAT_SECOND", ""),
        "告警描述": alarm_doc.get("ALERT_DESC", ""),
    }
    evidence = extract_evidence(clean_doc)
    return (
        f"【告警基本信息】\n{json.dumps(info, ensure_ascii=False)}\n\n"
        f"【核心证据（HTTP请求/响应/载荷/进程等）】\n{json.dumps(evidence, ensure_ascii=False)}\n\n"
        f"【告警原始数据（已去除平台结论字段，不得依据平台标签下结论）】\n{json.dumps(clean_doc, ensure_ascii=False)}\n\n"
        "请仅依据以上原始证据（重点分析 HTTP 请求与响应内容）独立研判本次攻击是否成功/失败，按输出格式返回 JSON。"
    )


def build_event_payload(event_id: str, event_doc: dict, related_docs: List[dict]) -> str:
    clean_event = sanitize(event_doc)
    info = {
        "事件名称": event_doc.get("ALERT_NAME", ""),
        "一级类型": event_doc.get("ALERT_CAT_FIRST", ""),
        "二级类型": event_doc.get("ALERT_CAT_SECOND", ""),
        "事件描述": event_doc.get("ALERT_DESC", ""),
        "关联告警数": len(related_docs),
    }
    evidence = extract_evidence(clean_event)
    related = [curate_related_alarm(d) for d in related_docs[:MAX_RELATED_ALARMS]]
    note = ""
    if len(related_docs) > MAX_RELATED_ALARMS:
        note = f"\n（该事件共 {len(related_docs)} 条关联告警，以下提供前 {MAX_RELATED_ALARMS} 条）"
    return (
        f"【事件基本信息】\n{json.dumps(info, ensure_ascii=False)}\n\n"
        f"【事件核心证据】\n{json.dumps(evidence, ensure_ascii=False)}\n\n"
        f"【事件原始数据（已去除平台结论字段）】\n{json.dumps(clean_event, ensure_ascii=False)}\n\n"
        f"【关联告警（已去除平台结论字段）】{note}\n{json.dumps(related, ensure_ascii=False)}\n\n"
        "请仅依据事件本体及已核验的关联告警原始证据（重点分析 HTTP 请求响应等内容），独立研判事件级攻击结果，按输出格式返回 JSON。"
    )


def parse_json_response(text: str) -> dict:
    if not text:
        return {}
    s = text.strip()
    if "```json" in s:
        s = s.split("```json", 1)[1].split("```", 1)[0]
    elif "```" in s:
        s = s.split("```", 1)[1].split("```", 1)[0]
    try:
        return json.loads(s.strip())
    except Exception:
        start, end = s.find("{"), s.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(s[start:end + 1])
            except Exception:
                pass
    return {}


def call_model(api_url: str, api_key: str, model: str, system_prompt: str, user_prompt: str,
               max_tokens: int = 4096, retries: int = 2) -> dict:
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.0,
        "max_tokens": max_tokens,
    }
    for attempt in range(retries + 1):
        try:
            r = requests.post(api_url, headers=headers, json=payload, timeout=300)
            if r.status_code != 200:
                continue
            j = r.json()
            choices = j.get("choices") or []
            if not choices:
                continue
            content = choices[0].get("message", {}).get("content") or ""
            parsed = parse_json_response(content)
            if parsed.get("conclusion"):
                return parsed
        except Exception:
            continue
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="glm-5.2")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--apply", action="store_true", help="把结论写回 n1_alarm.json / n1_event.json 的 label")
    ap.add_argument("--out", default=os.path.join(REPO_DIR, "data", "n1_model_predictions.json"))
    args = ap.parse_args()

    cfg = ConfigLoader()
    llm_cfg = cfg.llm_config
    api_url = llm_cfg.get("api_url", "https://llm.asiainfo-sec.com/v1/chat/completions")
    api_key = llm_cfg.get("api_key", "")
    if not api_key:
        print("缺少 llm.api_key")
        return
    system_prompt = open(PROMPT_PATH, encoding="utf-8").read()

    # 选中样本
    sel = json.load(open(os.path.join(REPO_DIR, "data", "selected_ids_20261222.json"), encoding="utf-8"))
    trackb_alarms = [a["id"] for a in sel["alarms"] if not a.get("ai_result")]
    event_ids = [e["id"] for e in sel["events"]]

    # 原始数据
    alarm_docs = {}
    for zp in ALARM_ZIPS:
        if os.path.exists(zp):
            alarm_docs.update(load_ndjson_zip(zp, "es_alarms_latest/es_alarms.ndjson"))
    event_docs = load_ndjson_zip(EVENT_ZIP, "es_events_latest/es_events.ndjson")
    related_alarm_docs = load_ndjson_zip(EVENT_ZIP, "es_events_latest/es_alarms.ndjson")

    tasks = []
    for aid in trackb_alarms:
        doc = alarm_docs.get(str(aid))
        if not doc:
            print(f"[warn] 缺少告警原始数据: {aid}")
            continue
        tasks.append({"biz_id": str(aid), "type": "alarm",
                      "user_prompt": build_alarm_payload(str(aid), doc)})
    for eid in event_ids:
        edoc = event_docs.get(str(eid))
        if not edoc:
            print(f"[warn] 缺少事件原始数据: {eid}")
            continue
        rel_ids = [str(x) for x in (edoc.get("PARENT_ALERT_UUID_S_ARRAY") or [])]
        rel_docs = [related_alarm_docs[x] for x in rel_ids if x in related_alarm_docs]
        tasks.append({"biz_id": str(eid), "type": "event",
                      "user_prompt": build_event_payload(str(eid), edoc, rel_docs)})

    print(f"待研判: 告警 {len(trackb_alarms)} 条, 事件 {len(event_ids)} 条, 合计 {len(tasks)} 条; 模型={args.model}")

    results = []
    def _do(task):
        parsed = call_model(api_url, api_key, args.model, system_prompt, task["user_prompt"])
        return {
            "biz_id": task["biz_id"],
            "type": task["type"],
            "model": args.model,
            "conclusion": parsed.get("conclusion", ""),
            "reason": parsed.get("reason", ""),
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        for i, res in enumerate(ex.map(_do, tasks), 1):
            results.append(res)
            print(f"[{i}/{len(tasks)}] {res['type']} {res['biz_id']} -> {res['conclusion'] or '（失败）'}")

    # 汇总分布
    from collections import Counter
    for t in ("alarm", "event"):
        c = Counter(r["conclusion"] or "(空)" for r in results if r["type"] == t)
        print(f"{t} 结论分布:", dict(c))

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("已保存:", args.out)

    if args.apply:
        pred = {r["biz_id"]: r["conclusion"] for r in results if r.get("conclusion")}
        for fname in ("n1_alarm.json", "n1_event.json"):
            p = os.path.join(REPO_DIR, "data", fname)
            if not os.path.exists(p):
                continue
            data = json.load(open(p, encoding="utf-8"))
            n = 0
            for item in data:
                c = pred.get(str(item.get("biz_id")))
                if c:
                    item["label"] = c
                    item["note"] = f"模型预判({args.model})，待人工确认"
                    n += 1
            json.dump(data, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            print(f"已写回 {fname}: {n} 条")


if __name__ == "__main__":
    main()
