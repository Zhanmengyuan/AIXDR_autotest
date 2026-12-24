"""
解读任务 API 客户端（对齐开发提供的 interpret_benchmark.py 接口）

接口（均在 {base_url}/maxs/szr 下）:
  POST /interpret/task/start    body {bizType, bizId, clientRequestId, rerun}
       -> data.task {taskId, state, ...}
  GET  /interpret/task/{taskId}
       -> data.task {taskId, state, reportId?, errorCode?, errorMessage?}
  GET  /interpret/report?bizType=&bizId=&reportId=
       -> data {report, ...}（报告获取由 ReportClient 负责计时采集）

任务状态: QUEUED / RUNNING / COMPLETED / FAILED
"""
import os
import time
import uuid
from typing import Any, Dict, Optional

from .base_client import BaseAPIClient


class InterpretClient(BaseAPIClient):
    """解读任务接口客户端"""

    START_ENDPOINT = "/maxs/szr/interpret/task/start"
    TASK_ENDPOINT = "/maxs/szr/interpret/task/{task_id}"

    def __init__(self, config=None):
        # 支持 env 覆盖（INTERPRET_COOKIE / INTERPRET_TOKEN）；有 env 时跳过自动登录
        cookie_env = os.environ.get("INTERPRET_COOKIE")
        token_env = os.environ.get("INTERPRET_TOKEN")
        super().__init__(config, auto_auth=not (cookie_env or token_env))
        if cookie_env:
            self.headers["Cookie"] = cookie_env
        elif token_env:
            self.headers["Authorization"] = token_env
            self.headers["Cookie"] = "ssa_jwt=" + token_env

    @staticmethod
    def _unwrap(result: Any, path: str) -> Dict[str, Any]:
        """解包 {code, data} 统一响应；失败返回 {"error": ...}"""
        if not isinstance(result, dict):
            return {"error": f"{path} 返回非对象"}
        if "error" in result:
            return result
        code = result.get("code")
        if str(code) != "200":
            return {"error": f"接口返回 code={code}: {result.get('message', '')}"}
        data = result.get("data")
        if data is None:
            return {"error": f"{path} 未返回 data: {result.get('message', '')}"}
        return data

    def start_task(self, biz_type: int, biz_id: str, request_id: str = None,
                   rerun: bool = True) -> Dict[str, Any]:
        """发起解读任务（rerun=true 表示重新解读）"""
        body = {
            "bizType": biz_type,
            "bizId": str(biz_id),
            "clientRequestId": request_id or ("test-" + uuid.uuid4().hex),
            "rerun": bool(rerun),
        }
        result = self.post(self.START_ENDPOINT, body)
        data = self._unwrap(result, self.START_ENDPOINT)
        if "error" in data:
            return data
        task = data.get("task") or {}
        if not task.get("taskId"):
            return {"error": "task/start 未返回 taskId"}
        return task

    def get_task(self, task_id: str) -> Dict[str, Any]:
        """查询任务状态"""
        path = self.TASK_ENDPOINT.format(task_id=task_id)
        result = self.get(path)
        data = self._unwrap(result, path)
        if "error" in data:
            return data
        return data.get("task") or {"error": f"{path} 未返回 task"}

    def wait_task(self, task_id: str, poll: float = 2.0, timeout: float = 900.0) -> Dict[str, Any]:
        """轮询任务直到 COMPLETED / FAILED（超时返回 error）"""
        deadline = time.monotonic() + timeout
        while True:
            task = self.get_task(task_id)
            if "error" in task:
                return task
            state = task.get("state")
            if state in ("COMPLETED", "FAILED"):
                return task
            if state not in ("QUEUED", "RUNNING"):
                return {"error": f"未知任务状态 {state}: {task_id}"}
            if time.monotonic() >= deadline:
                return {"error": f"任务 {task_id} 超时({timeout}s, state={state})"}
            time.sleep(poll)

    def run_task(self, biz_type: int, biz_id: str, poll: float = 2.0,
                 timeout: float = 900.0, rerun: bool = True) -> Dict[str, Any]:
        """发起并等待任务完成，返回最终 task（含 reportId / 或 FAILED 信息）"""
        task = self.start_task(biz_type, biz_id, rerun=rerun)
        if "error" in task:
            return task
        task_id = str(task["taskId"])
        final = self.wait_task(task_id, poll=poll, timeout=timeout)
        return final
