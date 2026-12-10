# 购物多 Agent 客服 Demo

## 功能
- Decision Model API 判断购物/非购物并分类
- 非购物问题固定回复
- 售前、售后、物流、退换货四个独立 Agent
- FastAPI + 简单 Web 聊天页面
- 无数据库、无真实订单/物流/商品查询

## 启动
建议 Python 3.10+

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

编辑 `.env`，填写 `QWEN_API_KEY`。注意：API Key 只放在后端环境变量中，不要放到前端。

```bash
uvicorn app:app --reload
```

浏览器打开 http://127.0.0.1:8000

## API 地址
Decision Model 与 Chat Completions 均使用千问 AI 平台兼容接口域名：
`https://maas.qianwenaiapi.com/compatible-mode/v1`。

## Decision Model 响应解析
根据官方响应结构：`answers.is_shopping.noul` 是“是”的概率（0 到 1），
`answers.category.choice` 是选中的类别，`answers.category.confidence` 是分类置信度。
代码按此结构解析。`SHOPPING_THRESHOLD` 与 `CATEGORY_CONFIDENCE_THRESHOLD` 可在 `.env`
中调整。不要把 API Key 或完整敏感响应写入日志。

## 当前限制
- Demo 不保留多轮会话历史。
- 四个 Agent 共用一个对话模型 endpoint，但各自使用独立 System Prompt。
- 没有数据库，因此不得声称已查询真实价格、库存、订单、物流或退款状态。
- 若 Decision Model API 失败，FastAPI 会返回错误；生产环境应增加异常处理、重试、
  限流、日志脱敏和分类置信度阈值。
