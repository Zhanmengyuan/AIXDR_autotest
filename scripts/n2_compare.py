#!/usr/bin/env python3
"""
离线对比：N2(LLM-judge) 结论 vs N1 人工确认结论
- 数据来源：aixdr_data 导出的 ES 原始数据（告警/事件/关联告警）
- N1：data/n1_alarm.json (40) / data/n1_event.json (30)
- N2：config llm.model（默认 kimi-k2.6） + skills/judge_prompts/conclusion_judge.md
- 输入处理：剥离平台结论字段 + 突出 HTTP 证据（core/interpret_prompt_utils）

用法:
  python scripts/n2_compare.py --model kimi-k2.6
输出:
  data/n2_vs_n1_compare.json
"""
import argparse
import concurrent.futures
import json
import os
import sys
import zipfile
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config_loader import ConfigLoader  # noqa: E402
from core.llm_client import LLMClient  # noqa: E402
from core.interpret_prompt_utils import build_conclusion_user_prompt  # noqa: E402

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AIXDR_DATA_DIR = "/Users/mengyuan/Documents/AIXDR_projects/aixdr_data"
ALARM_ZIPS = [
    os.path.join(AIXDR_DATA_DIR, f)
    for f in [
        "aixdr_alarm_export_20261222_141803.zip",
        "aixdr_alarm_export_20261222_144019.zip",
        "aixdr_alarm_export_20261222_150902.zip",
        "aixdr_alarm_export_20261222_171058.zip",
    ]
]
EVENT_ZIP = os.path.join(AIXDR_DATA_DIR, "aixdr_event_export_20261222_141941.zip")
PROMPT_PATH = os.path.join(REPO_DIR, "skills", "judge_prompts", "conclusion_judge.md")


def load_ndjson_zip(zip_path: str, member: str) -> dict:
    z = zipfile.ZipFile(zip_path)
    lines = [l for l in z.read(member).decode("utf-8").splitlines() if l.strip()]
    docs = {}
    i = 0
    while i < len(lines):
        meta = json.loads(lines[i])
        src = json.loads(lines[i + 1]) if i + 1 < len(lines) else {}
        docs[str(meta.get("index", {}).get("_id"))] = src
        i += 2
    return docs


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
        a, b = s.find("{"), s.rfind("}")
        if a != -1 and b > a:
            try:
                return json.loads(s[a:b + 1])
            except Exception:
                pass
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="", help="N2 judge 模型（默认取 config llm.model）")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out", default=os.path.join(REPO_DIR, "data", "n2_vs_n1_compare.json"))
    args = ap.parse_args()

    cfg = ConfigLoader()
    llm = LLMClient(cfg)
    model_name = args.model or cfg.llm_config.get("model", "")
    print(f"N2 judge 模型: {model_name}")

    system_prompt = open(PROMPT_PATH, encoding="utf-8").read()
    n1_alarm = json.load(open(os.path.join(REPO_DIR, "data", "n1_alarm.json"), encoding="utf-8"))
    n1_event = json.load(open(os.path.join(REPO_DIR, "data", "n1_event.json"), encoding="utf-8"))
    # 样本元数据（类别/名称）来自 config/test_ids_*_by_category.json
    alarm_meta = {}
    alarm_cat = json.load(open(os.path.join(REPO_DIR, "config", "test_ids_alarm_by_category.json"), encoding="utf-8"))
    for cat, items in alarm_cat.items():
        if str(cat).startswith("_") or not isinstance(items, list):
            continue
        for it in items:
            if isinstance(it, dict) and it.get("biz_id"):
                it["_cat1"] = cat
                alarm_meta[str(it["biz_id"])] = it
    event_meta = {}
    event_cat = json.load(open(os.path.join(REPO_DIR, "config", "test_ids_event_by_category.json"), encoding="utf-8"))
    for cat, items in event_cat.items():
        if str(cat).startswith("_") or not isinstance(items, list):
            continue
        for it in items:
            if isinstance(it, dict) and it.get("biz_id"):
                it["_cat1"] = cat
                event_meta[str(it["biz_id"])] = it

    # 原始数据
    alarm_docs = {}
    for zp in ALARM_ZIPS:
        if os.path.exists(zp):
            alarm_docs.update(load_ndjson_zip(zp, "es_alarms_latest/es_alarms.ndjson"))
    event_docs = load_ndjson_zip(EVENT_ZIP, "es_events_latest/es_events.ndjson")
    related_docs = load_ndjson_zip(EVENT_ZIP, "es_events_latest/es_alarms.ndjson")

    tasks = []
    for item in n1_alarm:
        bid = str(item["biz_id"])
        doc = alarm_docs.get(bid)
        if not doc:
            print(f"[warn] 缺少告警原始数据: {bid}")
            continue
        meta = alarm_meta.get(bid, {})
        prompt = build_conclusion_user_prompt(meta.get("alert_name", ""), "", doc)
        tasks.append({"biz_id": bid, "type": "alarm", "n1": item["label"], "prompt": prompt})
    for item in n1_event:
        bid = str(item["biz_id"])
        edoc = event_docs.get(bid)
        if not edoc:
            print(f"[warn] 缺少事件原始数据: {bid}")
            continue
        rel_ids = [str(x) for x in (edoc.get("PARENT_ALERT_UUID_S_ARRAY") or [])]
        rel_docs = [related_docs[x] for x in rel_ids if x in related_docs]
        raw = {"event_info": edoc, "parent_alarm_details": [{"SNOW_ID": rid, "detail": d} for rid, d in zip(rel_ids, rel_docs)]}
        meta = event_meta.get(bid, {})
        prompt = build_conclusion_user_prompt(meta.get("event_name", ""), meta.get("_cat1", ""), raw)
        tasks.append({"biz_id": bid, "type": "event", "n1": item["label"], "prompt": prompt})

    print(f"待对比: 告警 {sum(1 for t in tasks if t['type']=='alarm')} 条, 事件 {sum(1 for t in tasks if t['type']=='event')} 条")

    def _do(task):
        resp = llm.call_llm(system_prompt, task["prompt"], model=model_name or None, max_tokens=4096)
        parsed = parse_json_response(resp or "")
        n2 = parsed.get("conclusion", "")
        return {
            "biz_id": task["biz_id"],
            "type": task["type"],
            "n1": task["n1"],
            "n2": n2,
            "match": n1_norm(task["n1"]) == n1_norm(n2),
            "n2_reason": parsed.get("reason", ""),
        }

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        for i, r in enumerate(ex.map(_do, tasks), 1):
            results.append(r)
            flag = "OK" if r["match"] else "DIFF"
            print(f"[{i}/{len(tasks)}] {r['type']} {r['biz_id']} N1={r['n1']} N2={r['n2'] or '(空)'} [{flag}]")

    # 汇总
    for t in ("alarm", "event"):
        rs = [r for r in results if r["type"] == t]
        if not rs:
            continue
        agree = sum(1 for r in rs if r["match"]) / len(rs)
        print(f"\n== {t}: {len(rs)} 条 | N2 vs N1 一致率 = {agree:.2%} ==")
        print(f"  N1 分布: {dict(Counter(r['n1'] for r in rs))}")
        print(f"  N2 分布: {dict(Counter(r['n2'] or '(空)' for r in rs))}")
        diffs = [r for r in rs if not r["match"]]
        if diffs:
            print(f"  不一致 {len(diffs)} 条:")
            for d in diffs:
                print(f"    {d['biz_id']}: N1={d['n1']} vs N2={d['n2']} | {d['n2_reason'][:120]}")

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"model": model_name, "results": results}, f, ensure_ascii=False, indent=2)
    print("\n已保存:", args.out)


def n1_norm(label: str) -> str:
    """标准化结论（中文/枚举兼容）"""
    m = {
        "攻击成功": "攻击成功", "SUCCESS": "攻击成功",
        "攻击失败": "攻击失败", "FAILURE": "攻击失败",
        "无法研判": "无法研判", "UNKNOWN": "无法研判",
    }
    return m.get(str(label).strip(), str(label).strip())


if __name__ == "__main__":
    main()
