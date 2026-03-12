"""
md_to_kb.py — 微信AI客服知识库更新脚本（Markdown版本）
用法: python md_to_kb.py <md路径>

流程:
  1. 解析md，提取Q&A
     - 跳过C：内部注释行（人工客服查阅，不上传）
     - 跳过排除章节：旧系统-小程序、新系统-有赞、400百问百答
     - 图片URL直接从markdown语法提取（已是外链，无需上传）
  2. 对比现有knowledge_base.json，筛出新增条目
  3. 合并写入knowledge_base.json
"""
import sys
import os
import re
import json
import io

# 修复 Windows GBK 终端编码
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# ── 路径配置 ─────────────────────────────────────────────────────────────────
MD_PATH = sys.argv[1] if len(sys.argv) > 1 else \
    'D:/小程序ai客服webhook/备份文件/百货品百问百答-知识库.md'
KB_PATH = 'D:/小程序ai客服webhook/wechat_ai_service/knowledge_base.json'

# ── 排除章节（一级标题包含这些关键词的整章跳过）─────────────────────────────
EXCLUDED_SECTIONS = ['旧系统', '新系统', '400百问百答']

# ── 正则模式 ──────────────────────────────────────────────────────────────────
Q_PAT   = re.compile(r'^#{1,4}\s+Q\d+[：:].+', re.IGNORECASE)
SKU_PAT = re.compile(r'^#{1,4}\s+SKU')
H1_PAT  = re.compile(r'^#\s+\S')   # 一级标题（# 开头，## 不匹配）
H2_PAT  = re.compile(r'^#{2,4}\s+') # 二级及以下标题
IMG_PAT = re.compile(r'!\[.*?\]\((https?://[^)]+)\)')
C_PAT   = re.compile(r'^C[：:]')
A_PAT   = re.compile(r'^A[：:]')

# ── Step 1: 解析 Markdown ─────────────────────────────────────────────────────
print(f"[1/3] 解析 {os.path.basename(MD_PATH)} ...")

with open(MD_PATH, encoding='utf-8') as f:
    lines = f.readlines()

def extract_q_text(line):
    """从 ## Q1:问题 提取纯问题文本"""
    line = re.sub(r'^#{1,4}\s+', '', line.strip())
    line = re.sub(r'^Q\d+[：:]\s*', '', line)
    return line.strip()

def extract_images(text):
    """从文本中提取所有图片URL"""
    return IMG_PAT.findall(text)

qa_list = []
current_q = None
current_a_lines = []
current_imgs = []
current_sku = '通用'
in_excluded = False
in_c_block = False  # True: 在C:内部注释块中，跳过直到下一个Q

def flush():
    global current_q, current_a_lines, current_imgs
    if current_q:
        answer = '\n'.join(p for p in current_a_lines if p.strip()).strip()
        if answer or current_imgs:
            qa_list.append({
                'sku': current_sku,
                'question': current_q,
                'answer': answer,
                'images': list(current_imgs),
            })
    current_q, current_a_lines, current_imgs = None, [], []

for line in lines:
    raw = line.rstrip('\n')
    stripped = raw.strip()

    # ── 一级标题：判断是否进入排除章节 ──────────────────────────────────────
    if H1_PAT.match(raw):
        flush()
        in_c_block = False
        title = re.sub(r'^#\s+', '', stripped)
        in_excluded = any(kw in title for kw in EXCLUDED_SECTIONS)
        continue

    if in_excluded:
        continue

    # ── SKU 标题 ─────────────────────────────────────────────────────────────
    if SKU_PAT.match(stripped):
        flush()
        in_c_block = False
        sku_raw = re.sub(r'^#{1,4}\s+', '', stripped)
        current_sku = re.sub(r'^SKU[^\u4e00-\u9fff0-9a-zA-Z]*', '', sku_raw).strip()
        continue

    # ── Q 标题：开始新问题 ────────────────────────────────────────────────────
    if Q_PAT.match(stripped):
        flush()
        in_c_block = False
        current_q = extract_q_text(stripped)
        continue

    # ── 其他二级及以下标题（非Q、非SKU）：结束当前Q ───────────────────────────
    if H2_PAT.match(raw):
        flush()
        in_c_block = False
        continue

    if current_q is None:
        continue

    # ── C: 内部注释：进入跳过模式 ────────────────────────────────────────────
    if C_PAT.match(stripped):
        in_c_block = True
        continue

    if in_c_block:
        continue

    # ── ⚠️ 员工提示行：跳过 ──────────────────────────────────────────────────
    if stripped.startswith('⚠️'):
        continue

    # ── 占位符行：跳过（如"（第二句）"、"（第三句）"）─────────────────────────
    if re.match(r'^（第[一二三四五六七八九十\d]+句）$', stripped):
        continue

    # ── 钉钉内部文档链接行：整行跳过 ──────────────────────────────────────────
    if re.match(r'^\[请至钉钉文档', stripped):
        continue

    # ── A: 显式答案行 ─────────────────────────────────────────────────────────
    if A_PAT.match(stripped):
        content = re.sub(r'^A[：:]\s*', '', stripped)
        imgs = extract_images(content)
        current_imgs.extend(imgs)
        # 去掉图片 markdown 和钉钉链接
        clean = re.sub(IMG_PAT, '', content)
        clean = re.sub(r'\[请至钉钉[^\]]*\]\([^)]*\)', '', clean).strip()
        if clean:
            current_a_lines.append(clean)
        continue

    # ── 普通答案行（含图片提取）────────────────────────────────────────────────
    imgs = extract_images(stripped)
    current_imgs.extend(imgs)
    # 去掉图片 markdown；钉钉链接整行已在上面过滤，普通外链保留文字
    clean = re.sub(IMG_PAT, '', stripped)
    clean = re.sub(r'\[请至钉钉[^\]]*\]\([^)]*\)', '', clean).strip()
    if clean:
        current_a_lines.append(clean)

flush()
print(f"    解析Q&A: {len(qa_list)} 条")

# ── 关键词提取 ────────────────────────────────────────────────────────────────
KW_MAP = [
    (r'功效|作用|好处',    ['功效', '作用', '有什么用']),
    (r'怎么吃|食用|吃法',  ['怎么吃', '食用方法']),
    (r'保存|储存',         ['保存', '怎么储存']),
    (r'价格|规格|多少钱',  ['价格', '多少钱', '规格']),
    (r'人群|适合',         ['适合人群', '什么人能吃']),
    (r'检测|报告',         ['检测报告', '质检']),
    (r'保质期',            ['保质期', '有效期']),
    (r'退货|退款',         ['退货', '退款']),
    (r'发票',              ['发票', '开发票']),
    (r'副作用|禁忌',       ['副作用', '禁忌']),
]

def make_keywords(question, sku):
    kws = set(re.findall(r'[\u4e00-\u9fff]{2,8}', question)[:6])
    sku_name = re.sub(r'^SKU[^\u4e00-\u9fff]*', '', sku).strip()
    if sku_name:
        kws.add(sku_name[:12])
    for pat, words in KW_MAP:
        if re.search(pat, question):
            kws.update(words)
    return list(kws)[:15]

# ── Step 2: 构建条目，覆盖写入 ────────────────────────────────────────────────
print("[2/2] 构建条目，覆盖写入知识库...")
new_kb = []

for qa in qa_list:
    q_text = qa['question'].strip()
    answer = qa['answer'].strip()

    if not q_text:
        continue
    # 过滤"转人工"提示和空答案
    if not answer or ('转人工' in answer and len(answer) < 35):
        continue

    images = qa['images']
    image_url  = images[0] if images else ''       # 向后兼容
    image_urls = images if len(images) > 1 else [] # 多图时记录完整列表

    entry = {
        'question':  q_text,
        'answer':    answer,
        'keywords':  make_keywords(q_text, qa['sku']),
        'image_url': image_url,
    }
    if image_urls:
        entry['image_urls'] = image_urls

    new_kb.append(entry)

with open(KB_PATH, 'w', encoding='utf-8') as f:
    json.dump(new_kb, f, ensure_ascii=False, indent=2)

print(f"\n完成!")
print(f"  写入: {len(new_kb)} 条（已覆盖原有知识库）")

# ── Step 3.5: 补全短关键词（修复品牌省略问题）────────────────────────────────────
import subprocess
_fix_short = 'D:/小程序ai客服webhook/fix_short_keywords.py'
if os.path.exists(_fix_short):
    print("\n[Step 3.5] 正在补全短关键词...")
    _r = subprocess.run(
        [sys.executable, _fix_short, "--apply"],
        capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if _r.stdout:
        print(_r.stdout.strip())
    if _r.returncode != 0:
        print(f"[警告] 短关键词补全失败: {(_r.stderr or '')[:200]}")
else:
    print(f"[警告] fix_short_keywords.py 未找到，跳过短关键词补全")

# ── Step 3.6: 检测报告关键词优化（修复同产品条目压制问题）──────────────────────
_fix_det = os.path.join(os.path.dirname(__file__), 'fix_detection_keywords.py')
if os.path.exists(_fix_det):
    print("\n[Step 3.6] 正在优化检测报告关键词...")
    _r2 = subprocess.run(
        [sys.executable, _fix_det, "--apply"],
        capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if _r2.stdout:
        print(_r2.stdout.strip())
    if _r2.returncode != 0:
        print(f"[警告] 检测报告关键词优化失败: {(_r2.stderr or '')[:200]}")
else:
    print(f"[警告] fix_detection_keywords.py 未找到，跳过检测报告关键词优化")

# 输出摘要供Skill展示
summary = {
    'total_parsed': len(qa_list),
    'total': len(new_kb),
    'images_referenced': sum(1 for e in new_kb if e['image_url']),
    'examples': [e['question'] for e in new_kb[:3]],
}
print("\nSUMMARY_JSON:" + json.dumps(summary, ensure_ascii=False))
