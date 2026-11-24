"""
HTTP 接收端 (FastAPI)

接收各智能体团队上传的测试结果JSON，校验后存储到 outputs/results/{run_id}/{agent_id}.json

启动方式：
    python run_server.py                    # 默认端口8080
    python run_server.py --port 9090        # 指定端口
"""
import os
import re
import sys
import json
import argparse
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Windows GBK 控制台下避免 emoji 打印报错
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from fastapi import Depends, FastAPI, Request, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from core.validator import ManifestRegistry, validate_result
from app.db.session import get_db
from app.models.models import AgentResult, Batch
from app.services.db_report_service import (
    DuplicateUploadError,
    build_batch_report_db,
    compare_runs_db,
    delete_upload_event_db,
    get_agent_detail_db,
    get_scoring_config_db,
    list_agents_db,
    list_batches_db,
    list_upload_events_db,
    save_upload_to_db,
    trend_agent_db,
)


app = FastAPI(title="AI 智能体统一测试框架", version="1.0")

# 本地前端开发（Vite 5173）跨域
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(BASE_DIR, "outputs", "results")

# run_id 白名单：防止路径穿越
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def _validate_run_id(run_id: str) -> None:
    if not RUN_ID_RE.match(run_id or ""):
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "INVALID_RUN_ID",
            "message": "run_id 只能包含字母、数字、下划线、点和短横线",
        })


# ── 启动时加载声明文件 ──
registry = ManifestRegistry.get_instance()


# ── 接口1：上传测试结果 ──

@app.post("/api/v1/results")
async def upload_results(
    request: Request,
    agent_id: str = Query(..., description="智能体标识"),
    run_id: str = Query(..., description="批次标识"),
    model: str = Query(..., description="大模型标识：180/190/cloud/第三方模型名(minimax/kimi等)"),
    file_name: str = Query("", description="可选：上传的原始文件名"),
    db: Session = Depends(get_db),
):
    """上传智能体测试结果

    agent_id/run_id/model 均通过 query 参数传递，请求体只含测试数据（不含 model 字段）
    model 取值：180 / 190 / cloud / 第三方模型名（如 minimax、kimi、deepseek 等）
    """
    # 校验 model 非空
    if not model or not model.strip():
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "INVALID_MODEL",
            "message": "model 参数不能为空"
        })
    model = model.strip()
    _validate_run_id(run_id)

    # 校验 run_id 与 model 匹配：run_id 的批次前缀（第一个 _ 之前）必须为 v{model}
    # 例如 model=190 要求 run_id 形如 v190_xxx，防止数据混批
    batch_prefix = run_id.split("_", 1)[0]
    if batch_prefix.lower() != f"v{model.lower()}":
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "MODEL_BATCH_MISMATCH",
            "message": "模型和批次不符，请保证模型和批次吻合"
        })

    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "INVALID_JSON",
            "message": "请求体不是有效的JSON"
        })

    # 检查 agent_id 是否在声明文件中
    manifest = registry.get_manifest(agent_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "AGENT_NOT_FOUND",
            "message": f"agent_id '{agent_id}' 不在声明文件中，可用：{registry.list_agents()}"
        })

    # 校验数据
    ok, msg = validate_result(agent_id, data, manifest)
    if not ok:
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "VALIDATION_ERROR",
            "message": msg
        })

    # 写入 MySQL：插入上传事件 + 判重 + 按有效事件重放聚合
    try:
        data.pop("model", None)
        summary = await run_in_threadpool(
            save_upload_to_db,
            db,
            agent_id,
            run_id,
            model,
            data,
            None,
            file_name or None,
        )
    except DuplicateUploadError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail={
            "status": "error",
            "code": "DUPLICATE_UPLOAD",
            "message": (
                f"该文件已于 {exc.existing.get('uploaded_at') or '之前'} 上传过"
                f"（记录 #{exc.existing.get('upload_id')}），请勿重复上传"
            ),
            "existing": exc.existing,
        })
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail={
            "status": "error",
            "code": "DB_ERROR",
            "message": f"写库失败: {exc}",
        })

    return {
        "status": "ok",
        "agent_id": summary["agent_id"],
        "run_id": summary["run_id"],
        "model": summary["model"],
        "saved_to": summary["saved_to"],
        "upload_id": summary.get("upload_id"),
        "payload_hash": summary.get("payload_hash"),
        "result_id": summary.get("result_id"),
        "agent_score": summary.get("agent_score"),
        "rating": summary.get("rating"),
    }


# ── 接口2：查询某智能体上传结果 ──

@app.get("/api/v1/results/{agent_id}")
def get_results(
    agent_id: str,
    run_id: str = Query(..., description="批次标识"),
    db: Session = Depends(get_db),
):
    """查询某智能体在某批次的上传结果"""
    _validate_run_id(run_id)
    batch = db.query(Batch).filter_by(run_id=run_id).one_or_none()
    if batch is not None:
        result = db.query(AgentResult).filter_by(batch_id=batch.id, agent_id=agent_id).one_or_none()
    else:
        result = None
    if result is None:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "NOT_FOUND",
            "message": f"未找到 {agent_id} 在 {run_id} 批次的结果"
        })

    return {
        "status": "ok",
        "agent_id": agent_id,
        "run_id": run_id,
        "data": result.raw_json,
    }


# ── 接口3：查询批次上传状态 ──

@app.get("/api/v1/batch/{run_id}/status")
def get_batch_status(run_id: str, db: Session = Depends(get_db)):
    """查询某批次的各智能体上传状态"""
    _validate_run_id(run_id)
    batch = db.query(Batch).filter_by(run_id=run_id).one_or_none()
    all_agents = registry.list_agents()

    results_by_agent = {}
    if batch is not None:
        rows = db.query(AgentResult).filter_by(batch_id=batch.id).all()
        results_by_agent = {row.agent_id: row for row in rows}

    uploaded = []
    pending = []

    for agent_id in all_agents:
        result = results_by_agent.get(agent_id)
        if result is not None:
            uploaded.append({
                "agent_id": agent_id,
                "status": "uploaded",
                "uploaded_at": result.uploaded_at.strftime("%Y-%m-%d %H:%M:%S") if result.uploaded_at else "unknown",
            })
        else:
            pending.append({
                "agent_id": agent_id,
                "status": "pending"
            })

    return {
        "status": "ok",
        "run_id": run_id,
        "model": batch.model if batch else None,
        "model_display": batch.model_display if batch else None,
        "total_agents": len(all_agents),
        "uploaded": len(uploaded),
        "pending": len(pending),
        "agents": uploaded + pending
    }


# ── 接口3.1：评分配置（分类权重 + 评级规则）──

@app.get("/api/v1/scoring-config")
def get_scoring_config(db: Session = Depends(get_db)):
    data = get_scoring_config_db(db)
    if data is None:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "SCORING_CONFIG_NOT_FOUND",
            "message": "没有可用的评分配置",
        })
    return {"status": "ok", "data": data}


# ── 接口4：健康检查 ──

@app.get("/api/v1/health")
async def health():
    """健康检查"""
    return {
        "status": "ok",
        "service": "AI 智能体统一测试框架",
        "version": "1.0",
        "registered_agents": len(registry.list_agents()),
        "agents": registry.list_agents()
    }


# ── 接口5：智能体列表（空分类返回全部）──

@app.get("/api/v1/agents")
def get_agents(
    category: str = Query("", description="智能体分类，空表示全部"),
    db: Session = Depends(get_db),
):
    return {"status": "ok", "data": list_agents_db(db, category or None)}


# ── 接口6：批次列表 ──

@app.get("/api/v1/batches")
def get_batches(
    category: str = Query("", description="智能体分类，空表示全部"),
    model: str = Query("", description="模型，如 180/190/cloud"),
    rating: str = Query("", description="评级 S/A/B/C/D"),
    start_date: str = Query("", description="测试开始日期 YYYY-MM-DD"),
    end_date: str = Query("", description="测试结束日期 YYYY-MM-DD"),
    keyword: str = Query("", description="批次名/描述关键字"),
    db: Session = Depends(get_db),
):
    def parse_date(value: str, field: str):
        value = (value or "").strip()
        if not value:
            return None
        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail={
                "status": "error",
                "code": "INVALID_DATE",
                "message": f"{field} 必须是 YYYY-MM-DD 格式",
            })

    rating_value = (rating or "").strip().upper()
    if rating_value and rating_value not in {"S", "A", "B", "C", "D"}:
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "INVALID_RATING",
            "message": "rating 只能是 S/A/B/C/D",
        })

    parsed_start = parse_date(start_date, "start_date")
    parsed_end = parse_date(end_date, "end_date")
    if parsed_start and parsed_end and parsed_start > parsed_end:
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "INVALID_DATE_RANGE",
            "message": "start_date 不能晚于 end_date",
        })

    return {
        "status": "ok",
        "data": list_batches_db(
            db,
            category or None,
            (model or "").strip() or None,
            rating_value or None,
            parsed_start,
            parsed_end,
            (keyword or "").strip() or None,
        ),
    }


# ── 接口6.1：历史上传记录 ──

@app.get("/api/v1/uploads")
def get_uploads(
    run_id: str = Query("", description="批次，留空表示跨批次历史"),
    agent_id: str = Query("", description="智能体，留空表示全部"),
    limit: int = Query(50, description="每页条数，1-200"),
    offset: int = Query(0, description="偏移量，从 0 开始"),
    db: Session = Depends(get_db),
):
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "INVALID_PAGINATION",
            "message": "limit 必须在 1-200 之间",
        })
    if offset < 0:
        raise HTTPException(status_code=400, detail={
            "status": "error",
            "code": "INVALID_PAGINATION",
            "message": "offset 不能小于 0",
        })

    run_id_value = (run_id or "").strip()
    if run_id_value:
        _validate_run_id(run_id_value)
        batch = db.query(Batch).filter_by(run_id=run_id_value).one_or_none()
        if batch is None:
            raise HTTPException(status_code=404, detail={
                "status": "error",
                "code": "BATCH_NOT_FOUND",
                "message": f"批次 {run_id_value} 不存在",
            })

    data = list_upload_events_db(
        db,
        run_id_value or None,
        (agent_id or "").strip() or None,
        limit,
        offset,
    )
    return {"status": "ok", "data": data}


@app.delete("/api/v1/uploads/{upload_id}")
def delete_upload(upload_id: int, db: Session = Depends(get_db)):
    data = delete_upload_event_db(db, upload_id)
    if data is None:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "UPLOAD_NOT_FOUND",
            "message": f"上传记录 {upload_id} 不存在",
        })
    return {"status": "ok", "data": data}


# ── 接口7：批次报告（前端直接消费）──

@app.get("/api/v1/batches/{run_id}/report")
def get_batch_report(
    run_id: str,
    category: str = Query("", description="智能体分类，空表示全部"),
    db: Session = Depends(get_db),
):
    _validate_run_id(run_id)
    report = build_batch_report_db(db, run_id, category or None)
    if report is None:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "BATCH_NOT_FOUND",
            "message": f"批次 {run_id} 没有可用的报告数据",
        })
    return {"status": "ok", "data": report}


# ── 接口8：智能体详情 ──

@app.get("/api/v1/batches/{run_id}/agents/{agent_id}")
def get_agent_detail(
    run_id: str,
    agent_id: str,
    db: Session = Depends(get_db),
):
    _validate_run_id(run_id)
    detail = get_agent_detail_db(db, run_id, agent_id)
    if detail is None:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "RESULT_NOT_FOUND",
            "message": f"未找到 {agent_id} 在 {run_id} 的结果",
        })
    return {"status": "ok", "data": detail}


# ── 接口9：版本对比 ──

@app.get("/api/v1/compare")
def get_compare(
    run_a: str = Query(..., description="旧批次"),
    run_b: str = Query(..., description="新批次"),
    category: str = Query("", description="智能体分类，空表示全部"),
    db: Session = Depends(get_db),
):
    _validate_run_id(run_a)
    _validate_run_id(run_b)
    data = compare_runs_db(db, run_a, run_b, category or None)
    if data is None:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "BATCH_NOT_FOUND",
            "message": "对比批次不存在或没有共同智能体",
        })
    return {"status": "ok", "data": data}


# ── 接口10：趋势 ──

@app.get("/api/v1/trend/{agent_id}")
def get_trend(agent_id: str, db: Session = Depends(get_db)):
    data = trend_agent_db(db, agent_id)
    if data is None:
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "AGENT_NOT_FOUND",
            "message": f"agent_id '{agent_id}' 不存在",
        })
    return {"status": "ok", "data": data}


# ── 静态托管前端构建产物（存在 web/dist 时）──

WEB_DIST = os.path.join(BASE_DIR, "web", "dist")
if os.path.isdir(WEB_DIST):
    assets_dir = os.path.join(WEB_DIST, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        """Vue history 路由回退：非 /api 路径都返回 index.html。"""
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail={
                "status": "error",
                "code": "NOT_FOUND",
                "message": f"接口不存在: /{full_path}",
            })
        index_path = os.path.join(WEB_DIST, "index.html")
        if os.path.exists(index_path):
            return FileResponse(index_path)
        raise HTTPException(status_code=404, detail={
            "status": "error",
            "code": "NOT_FOUND",
            "message": "前端尚未构建，请先执行 npm run build",
        })


def main():
    parser = argparse.ArgumentParser(description="AI 智能体统一测试框架 HTTP 服务")
    parser.add_argument("--port", type=int, default=8080, help="服务端口（默认8080）")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址（默认0.0.0.0）")
    args = parser.parse_args()

    print(f"\n{'='*60}")
    print(f"🚀 AI 智能体统一测试框架 HTTP 服务")
    print(f"{'='*60}")
    print(f"📂 项目目录: {BASE_DIR}")
    print(f"📁 存储: MySQL")
    print(f"📋 已加载 {len(registry.list_agents())} 个智能体声明文件")
    print(f"🌐 服务地址: http://{args.host}:{args.port}")
    print(f"{'='*60}")
    print(f"接口：")
    print(f"  POST /api/v1/results?agent_id=xxx&run_id=xxx  上传结果")
    print(f"  GET  /api/v1/results/{{agent_id}}?run_id=xxx    查询结果")
    print(f"  GET  /api/v1/batch/{{run_id}}/status           批次状态")
    print(f"  GET  /api/v1/agents?category=detect            智能体列表")
    print(f"  GET  /api/v1/batches?category=detect           批次列表")
    print(f"  GET  /api/v1/batches/{{run_id}}/report         批次报告")
    print(f"  GET  /api/v1/batches/{{run_id}}/agents/{{id}}   智能体详情")
    print(f"  GET  /api/v1/compare?run_a=&run_b=             版本对比")
    print(f"  GET  /api/v1/trend/{{agent_id}}                趋势分析")
    print(f"  GET  /api/v1/health                            健康检查")
    print(f"{'='*60}\n")

    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
