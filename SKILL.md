---
name: wechat-kb-updater
description: 微信AI客服知识库更新工具。将Markdown文档（.md）全量解析清洗成knowledge_base.json，通过scp+SSH部署至服务器并重启服务。当用户说"更新知识库"、"导入md"、"把文档加入知识库"、"上传知识库"、"部署知识库"、"同步知识库"、"百问百答"、"知识库有变化"等，立即使用此skill。
---

# 微信AI客服知识库更新 Skill

## 项目固定路径（已配置好，无需用户填写）

| 项目 | 路径/值 |
|------|---------|
| 项目根目录 | `D:/小程序ai客服webhook/` |
| 知识库文件 | `D:/小程序ai客服webhook/wechat_ai_service/knowledge_base.json` |
| SSH密钥 | `D:/小程序ai客服webhook/zm_pc1.pem` |
| 服务器 | `root@118.25.104.84` |
| 服务器知识库路径 | `/opt/wechat-ai/knowledge_base.json` |
| 服务名 | `wechat-ai` |
| 处理脚本 | `C:/Users/EDY/.claude/skills/wechat-kb-updater/scripts/md_to_kb.py` |

## 执行流程

### Step 1：确认输入

询问用户：
- md文件路径（如未提供，默认用 `D:/小程序ai客服webhook/备份文件/百货品百问百答-知识库.md`）
- 是否需要确认diff预览再写入（默认：直接执行）

### Step 2：运行处理脚本

```bash
python "C:/Users/EDY/.claude/skills/wechat-kb-updater/scripts/md_to_kb.py" "<md路径>"
```

脚本会自动完成：
1. 解析md，提取Q&A结构
2. 跳过排除章节：`旧系统-小程序`、`新系统-有赞`、`400百问百答`
3. 覆盖写入本地 knowledge_base.json（全量替换，非增量）
4. 自动调用 fix_short_keywords.py 和 fix_detection_keywords.py 优化关键词

**清洗规则（已内置于脚本）：**

| 规则 | 处理方式 |
|------|---------|
| `C：` 开头行及其后所有内容 | 完全跳过，直到下一个问题标题 |
| `⚠️` 开头的员工提示行 | 跳过 |
| `（第二句）`、`（第三句）`等占位符行 | 跳过 |
| `[请至钉钉文档...]` 链接整行 | 跳过（不保留链接文字） |
| `![image](url)` 图片 markdown | 提取 URL 存入 image_url，从答案文本中去除 |
| `A：`/`A:` 前缀 | 去除前缀，保留答案内容 |
| 转人工提示（答案 < 35字且含"转人工"） | 过滤不写入 |

### Step 3：展示diff摘要

用简洁表格展示：
- 解析到Q&A总数
- 原有知识库条目数
- 新增条目数
- 上传图片数
- 示例新条目（前3条）

### Step 3.5：补全短关键词（已集成至 md_to_kb.py，自动执行）

`md_to_kb.py` 写入 `knowledge_base.json` 后会**自动调用** `fix_short_keywords.py --apply`，无需手动执行。

执行日志示例：
```
[Step 3.5] 正在补全短关键词...
已保存：更新 2274 条，共补充 9152 个短关键词
```

若需手动补全（如直接编辑了 KB 文件后），可运行：
```bash
python "D:/小程序ai客服webhook/fix_short_keywords.py" --apply
```

**作用**：用户常省略品牌名询问（如"鲜花饼多少钱"而非"潘祥记鲜花饼多少钱"），该脚本自动为每条条目补充短产品名关键词，提升 RAG 命中率。

**原理**：
- 扫描所有 ≥5字的全汉字关键词（如 `潘祥记鲜花饼`）
- 提取 2~5字有效后缀（如 `鲜花饼`、`花饼`）
- 过滤通用词、动词、助词、整词黑名单
- 仅保留覆盖 2~150 条条目的高区分度词
- 补充到对应条目的 keywords 最前面

**统计输出示例**：
```
已保存：更新 2522 条，共补充 13744 个短关键词
```

### Step 3.6：检测报告关键词优化（已集成至 md_to_kb.py，自动执行）

`md_to_kb.py` 在 Step 3.5 之后会**自动调用** `fix_detection_keywords.py --apply`，无需手动执行。

执行日志示例：
```
[Step 3.6] 正在优化检测报告关键词...
[fix_detection] 检测报告条目: 96 条
  +kw [丝路驼宝有机全脂纯驼乳粉检测报告] → ['驼乳粉检测报告', '乳粉检测报告', ...]
[fix_detection] 需补充关键词: 12 条
[fix_detection] 验证后仍被压制: 0 条
```

若需手动运行（如直接编辑了 KB 文件后）：
```bash
python "C:/Users/EDY/.claude/skills/wechat-kb-updater/scripts/fix_detection_keywords.py" --apply
```

**作用**：解决"XX产品检测报告"查询被同产品其他条目压制的问题。

**根本原因**：RAG 评分算法用 bi-gram 重叠，所有"全须红参xxx"条目与"全须红参检测报告"查询共享相同前缀 bi-gram，导致得分并列。

**解决策略**：
- 提取产品名末 2~8 字的后缀切片（如"驼乳粉"、"乳粉"）
- 与检测词（"检测报告"、"质检报告"、"检测"、"质检"）组合（如"驼乳粉检测报告"）
- 仅添加是目标问题子字符串的组合词（确保查询时能命中 +2 分）
- 验证修复后条目能在自身问题查询中排第一

**输出 ⚠ 警告的情况**：表示该条目的 question 过于模糊（如"质检报告"、"检测报告"只有 3~4 字），无法通过关键词区分——需手动将 question 改为含产品名的完整问题。

**RAG 评分算法参考**（`/opt/wechat-ai/rag_service.py`中的 `_score()`）：
```python
def _score(query, entry):
    score = 0.0
    for kw in entry['keywords']:
        if kw and kw in query:
            score += 2.0        # 关键词命中 +2
    query_bigrams = {q[i:i+2] for i in range(len(q)-1) if all(是汉字)}
    q_bigrams     = {question字段的bi-gram集合}
    score += len(query_bigrams & q_bigrams) * 0.8  # CJK bi-gram 重叠 +0.8
    return score
```

### Step 4：部署到服务器

用 scp 直接上传（已验证可靠，无需 gzip+stdin）：

```bash
scp -i "D:/小程序ai客服webhook/zm_pc1.pem" \
  "D:/小程序ai客服webhook/wechat_ai_service/knowledge_base.json" \
  root@118.25.104.84:/opt/wechat-ai/knowledge_base.json
```

重启服务并验证：

```bash
ssh -i "D:/小程序ai客服webhook/zm_pc1.pem" -o ConnectTimeout=15 \
  root@118.25.104.84 \
  "systemctl restart wechat-ai && sleep 2 && curl -s http://127.0.0.1:8000/health"
```

返回 `{"status":"ok","service":"微信小程序AI客服"}` 即成功。

> ⚠️ 注意：SSH 连接时会提示 post-quantum key exchange 警告，属正常现象，不影响功能。

## 短关键词补全脚本参数

脚本路径：`D:/小程序ai客服webhook/fix_short_keywords.py`

| 参数 | 说明 |
|------|------|
| （无参数） | dry-run，只打印变更不写文件 |
| `--apply` | 实际写入 knowledge_base.json |

过滤规则（不会添加的词）：
- 首尾含动词/助词：怎、是、为、么、一、加、工…
- 整词黑名单：营业执照、保质期多久、制作工艺、生产日期…
- 通用泛化词：价格、规格、保存、功效、使用…
- 覆盖条目数 < 2 或 > 150 的词

## 注意事项

- **大文件传输**：直接用 `scp` 上传（已验证可靠，知识库文件约1MB以内均可）
- **图片存储位置**：图片存到服务器 `/opt/wechat_images/kb-images/`（nginx静态目录），URL格式为 `https://zm.zm-ai-customer-service.cloud/images/kb-images/imageXXX`，**不是COS**（COS是客服对话图片的存储，知识库图片走nginx本地）
- **COS凭证**：通过SSH读取服务器.env，不在本地存储
- **去重逻辑**：对比时用包含匹配（`q_text in existing` 或 `existing in q_text`），避免重复导入
- **图片支持**：每条Q&A提取所有图片URL；`image_url` 存第1张（向后兼容），有多图时额外写入 `image_urls` 列表（RAG 最多发 10 张）
- **转人工过滤**：答案内容仅为"转人工"提示的条目不导入知识库
- **依赖库**：`python-docx`、`qcloud_cos`（cos-python-sdk-v5，从阿里云镜像安装）

## 依赖安装（首次使用）

```bash
pip install python-docx cos-python-sdk-v5 -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com
```
