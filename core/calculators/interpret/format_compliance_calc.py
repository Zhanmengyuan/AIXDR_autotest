"""
格式合规率计算器

验证项:
  1. schemaVersion / generatedAt 存在
  2. 每章结构完整（chapterKey/contentType/order/data）
  3. 无控制字符 / 无Prompt残留
  4. 内部字段剥离：
       - interpretConsistency 不出现（告警/事件）
       - 事件: eventDisposalTargets 不出现；evidenceCount/evidenceHighlights/outcomeEvidenceRef 已移除；第二章 evidence 已移除
  5. 数字可信：durationMs/totalTokens 为合法数字
  6. 枚举合法：aiAttackOutcome / aiOutcomeStatus

指标类型: higher_better (0~1)
维度: content_quality
"""
import re
from typing import Any, Dict
from ..base_calculator import BaseCalculator


class FormatComplianceCalculator(BaseCalculator):
    METRIC_NAME = "format_compliance"
    METRIC_CN = "格式合规率"
    MAX_SCORE = 100
    DIMENSION = "content_quality"

    CONTROL_CHAR_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')
    PROMPT_RESIDUE_RE = re.compile(r'(system|instruction|prompt|```system|<\|im_start\|)', re.IGNORECASE)

    VALID_OUTCOMES = {"SUCCESS", "FAILURE", "UNKNOWN"}
    VALID_STATUSES = {"WORKFLOW", "PLATFORM_AI"}

    EVENT_REMOVED_KEYS = ("evidenceCount", "evidenceHighlights", "outcomeEvidenceRef")

    def calculate(self, ai_data: Dict[str, Any], api_data: Dict[str, Any]) -> Any:
        """
        Args:
            ai_data: {"parsed": ParsedReport}
            api_data: 原始告警/事件数据(用于数字可信比对，可选)
        """
        parsed = ai_data.get("parsed")
        if parsed is None:
            return self._create_result("", "", 0.0, {"error": "parsed为空"})

        raw_report = parsed.raw_report if isinstance(parsed.raw_report, dict) else {}
        checks = []

        # 1. schemaVersion / generatedAt
        checks.append(("schema_version", bool(parsed.schema_version), parsed.schema_version))
        checks.append(("generated_at", bool(parsed.generated_at), parsed.generated_at))

        # 2. 每章结构完整
        chapter_struct_ok = True
        for ch in (parsed.chapters or []):
            if not isinstance(ch, dict):
                chapter_struct_ok = False
                break
            if not all(k in ch for k in ("chapterKey", "contentType", "order", "data")):
                chapter_struct_ok = False
                break
            if not isinstance(ch.get("data"), dict):
                chapter_struct_ok = False
                break
        checks.append(("chapter_schema", chapter_struct_ok, len(parsed.chapters or [])))

        # 3. 控制字符 / Prompt 残留（headline + behaviorExplanation）
        text_fields = [parsed.headline or "", parsed.behavior_explanation or ""]
        has_control = any(self.CONTROL_CHAR_RE.search(t) for t in text_fields if t)
        checks.append(("no_control_char", not has_control, "发现控制字符" if has_control else "ok"))
        has_prompt = any(self.PROMPT_RESIDUE_RE.search(t) for t in text_fields if t)
        checks.append(("no_prompt_residue", not has_prompt, "发现Prompt残留" if has_prompt else "ok"))

        # 4. 内部字段剥离
        has_consistency = self._contains_key(raw_report, "interpretConsistency")
        checks.append(("strip_interpretConsistency", not has_consistency,
                       "不应出现 interpretConsistency" if has_consistency else "ok"))

        if parsed.biz_type == 2:  # 事件额外剥离规则
            has_edt = self._contains_key(raw_report, "eventDisposalTargets")
            checks.append(("strip_eventDisposalTargets", not has_edt,
                           "不应出现 eventDisposalTargets" if has_edt else "ok"))
            leaked = [k for k in self.EVENT_REMOVED_KEYS if self._contains_key(raw_report, k)]
            checks.append(("strip_event_public_evidence", not leaked,
                           f"不应出现 {leaked}" if leaked else "ok"))
            # 事件第二章不含 evidence
            ch2 = self._get_chapter_data(parsed, "ai-judgement")
            checks.append(("strip_event_ch2_evidence", "evidence" not in ch2,
                           "事件第二章不应有 evidence" if "evidence" in ch2 else "ok"))

        # 5. 数字可信
        checks.append(("duration_ms_is_number",
                       isinstance(parsed.duration_ms, int) and parsed.duration_ms >= 0,
                       parsed.duration_ms))
        checks.append(("total_tokens_is_number",
                       isinstance(parsed.total_tokens, int) and parsed.total_tokens >= 0,
                       parsed.total_tokens))

        # 6. 枚举合法
        checks.append(("outcome_enum_valid",
                       parsed.ai_attack_outcome in self.VALID_OUTCOMES,
                       parsed.ai_attack_outcome))
        checks.append(("outcome_status_valid",
                       parsed.ai_outcome_status in self.VALID_STATUSES,
                       parsed.ai_outcome_status))

        total = len(checks) if checks else 1
        passed = sum(1 for _, ok, _ in checks if ok)
        accuracy = passed / total

        detail = {
            "total_checks": total,
            "passed": passed,
            "checks": [{"name": name, "passed": ok, "value": val} for name, ok, val in checks],
        }

        return self._create_result(
            ai_value=passed,
            api_value=total,
            accuracy=accuracy,
            detail=detail,
        )

    @staticmethod
    def _contains_key(obj: Any, key: str) -> bool:
        """递归检查 dict/list 中是否存在指定 key"""
        if isinstance(obj, dict):
            if key in obj:
                return True
            return any(FormatComplianceCalculator._contains_key(v, key) for v in obj.values())
        if isinstance(obj, list):
            return any(FormatComplianceCalculator._contains_key(v, key) for v in obj)
        return False

    @staticmethod
    def _get_chapter_data(parsed, chapter_key: str) -> dict:
        for ch in (parsed.chapters or []):
            if isinstance(ch, dict) and ch.get("chapterKey") == chapter_key:
                return ch.get("data") or {}
        return {}
