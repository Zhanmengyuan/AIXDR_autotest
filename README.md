# AIXDR 智能体测试平台

统一接收各智能体测试结果，写入 MySQL，并提供批次报告、版本对比、趋势分析、失败样本溯源与数据上传管理页面。

## 环境要求

- Python 3.10+
- 能访问 199 环境的 MySQL：`192.168.111.199:3306`，库名 `aixdr_agent_test`
- 无需安装 Node.js：前端构建产物已提交在 `web/dist/`，由后端直接托管

## 快速开始

```bash
git clone -b pzr_test https://github.com/Zhanmengyuan/AIXDR_auto_ai_test.git
cd AIXDR_auto_ai_test

pip install -r requirements.txt

# 配置数据库密码（.env 不随仓库提交）
cp .env.example .env
# 编辑 .env，填写 MYSQL_PASSWORD

python run_server.py
```

浏览器打开 <http://127.0.0.1:8080> 即可查看页面。

> 共享的 199 数据库已初始化并带有演示数据，直接连接即可，无需重新建库。
> 如需从零初始化：`python scripts/init_db.py && python scripts/seed_demo_db.py`。

常用参数：

```bash
python run_server.py --host 0.0.0.0 --port 8080
```

指定 `--host 0.0.0.0` 后，局域网内其他机器可通过 `http://<本机IP>:8080` 访问。

## 前端开发（可选）

仅在修改前端源码时需要：

```bash
cd web
npm install
npm run build   # 产物输出到 web/dist，提交后其他人无需再构建
# 或本地热更新：
npm run dev     # http://127.0.0.1:5173，/api 代理到 8080
```

## 测试

```bash
python -m pytest tests/test_report_api.py tests/test_aggregator.py -q
```

## 主要接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/results?agent_id=&run_id=&model=` | 上传智能体结果 |
| GET | `/api/v1/agents?category=` | 智能体列表 |
| GET | `/api/v1/batches?category=&model=&rating=` | 批次列表 |
| GET | `/api/v1/batches/{run_id}/report` | 批次报告 |
| GET | `/api/v1/batches/{run_id}/agents/{agent_id}` | 智能体详情 / 失败样本 |
| GET | `/api/v1/uploads?run_id=&agent_id=` | 上传记录 |
| DELETE | `/api/v1/uploads/{upload_id}` | 删除上传记录并重算 |
| GET | `/api/v1/compare?run_a=&run_b=` | 版本对比 |
| GET | `/api/v1/trend/{agent_id}` | 趋势分析 |
| GET | `/api/v1/health` | 健康检查 |

上传格式见 `docs/智能体测试数据上传指南.md` 与 `docs/examples/upload_raw_text/`。

## 目录说明

```
app/                配置、ORM 模型、数据库服务
core/               校验、聚合、评分、报告生成
config/agents/      各智能体指标声明 YAML
web/                Vue 3 前端（dist 为已构建产物）
scripts/            建库、迁移、演示数据、测试数据脚本
tests/              接口与聚合逻辑测试
docs/               方案设计与上传示例
run_server.py       FastAPI 服务入口
```
