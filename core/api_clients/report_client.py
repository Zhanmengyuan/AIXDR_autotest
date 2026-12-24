"""
解读报告 API 客户端
通过 GET /maxs/szr/interpret/report 获取结构化报告 JSON
"""
from typing import Any, Dict, Optional

from .base_client import BaseAPIClient


class ReportClient(BaseAPIClient):
    """解读报告获取客户端"""

    REPORT_ENDPOINT = "/maxs/szr/interpret/report"

    def get_report(
        self,
        biz_type: int,
        biz_id: str,
        report_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """获取解读报告结构化 JSON

        Args:
            biz_type: 1=告警, 2=事件
            biz_id: 告警ID或事件ID
            report_id: 报告ID（省略取最新）

        Returns:
            完整报告对象（data.report），失败返回 {"error": ...}
        """
        params: Dict[str, Any] = {"bizType": biz_type, "bizId": str(biz_id)}
        if report_id:
            params["reportId"] = report_id

        result = self.get(self.REPORT_ENDPOINT, params=params)

        if "error" in result:
            return result

        code = result.get("code")
        if code != 200:
            return {"error": f"接口返回 code={code}: {result.get('message', '')}"}

        data = result.get("data", {})
        report = data.get("report")
        if report is None:
            return {"error": "data.report 为空"}

        return report
