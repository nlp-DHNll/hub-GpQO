# 面试归档格式

每场面试位于 `DATA_DIR/<session-id>/`，会话 ID 为 32 位十六进制。归档由 `storage/archive.py` 读写，文件名与 ID 都会做安全校验，不要手工创建非法目录。

## 文件清单

| 文件 | 必需 | 说明 |
| --- | --- | --- |
| `metadata.json` | 是 | 状态、时间、题量、时长、总分、建议状态 |
| `preparation_request.json` | 否 | 准备阶段的请求参数与素材来源 |
| `job_description.txt` | 否 | 岗位原始信息 |
| `role_summary.txt` | 否 | 岗位摘要 |
| `resume.txt` | 否 | 简历文本（图片简历可能为空） |
| `resume_original.*` / `resume_image_*.jpg` | 否 | 原始简历文件或图片 |
| `job_screenshot_*.png` | 否 | 岗位截图 |
| `plan.json` | 否 | 生成的面试方案 |
| `evaluation_criteria.txt` | 否 | 评价维度 |
| `session_config.json` | 是 | 会话配置（标题、题目、评价维度，不含密钥） |
| `transcript.json` | 是 | 结构化转写（`role`、`text`、`ts`） |
| `transcript.txt` | 否 | 便于阅读的纯文本转写 |
| `live_scores.jsonl` | 否 | 面试中每分钟过程分，可能含失败记录 |
| `report.json` | 否 | 最终评分报告（幂等缓存） |
| `advice.json` | 否 | 面试后建议（可能为失败状态） |
| `summary.md` | 否 | 可下载的 Markdown 总结 |

## metadata 关键字段

- `status`：`preparing` → `prepared` → `starting` → `active` → `completed` / `failed`；准备失败为 `preparation_failed`。
- `report_available` / `report_generated_at` / `overall_score`：评分结果状态。
- `advice_status`：`running` / `completed` / `failed`；`advice_error` 记录失败原因。
- `duration_seconds`、`turn_count`、`close_reason`：通话结果。

## 读写约定

- `report.json` 只生成一次；重复评估直接复用缓存。
- `live_scores.jsonl` 追加写入，失败记录保留但不会进入趋势。
- `advice.json` 存在且 `available=true` 时视为可用缓存；失败后需手工删除才能重试。
- 脚本对归档只读；只有 `run_advice.py` 会写入 `advice.json` 与 `metadata.json`。
