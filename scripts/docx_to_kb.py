"""
docx_to_kb.py — 微信AI客服知识库更新脚本
用法: python docx_to_kb.py <docx路径>

流程:
  1. 通过SSH读取服务器.env获取COS凭证（不写磁盘）
  2. 解析docx，提取Q&A和内嵌图片
  3. 对比现有knowledge_base.json，筛出新增条目
  4. 上传新图片到腾讯云COS
  5. 合并写入knowledge_base.json
"""
import sys
import os
import re
import json
import zipfile
import subprocess
import xml.etree.ElementTree as ET

# ── 路径配置 ─────────────────────────────────────────────────────────────────
DOCX_PATH = sys.argv[1] if len(sys.argv) > 1 else \
    'D:/小程序ai客服webhook/备份文件/百货品百问百答-知识库.docx'
KB_PATH   = 'D:/小程序ai客服webhook/wechat_ai_service/knowledge_base.json'
PEM_PATH  = 'D:/小程序ai客服webhook/zm_pc1.pem'
SERVER    = 'root@118.25.104.84'

# ── XML命名空间 ───────────────────────────────────────────────────────────────
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'

# ── Step 1: 从服务器读取COS凭证 ───────────────────────────────────────────────
print("[1/5] 从服务器读取COS配置...")
result = subprocess.run(
    ['ssh', '-i', PEM_PATH, '-o', 'StrictHostKeyChecking=no',
     '-o', 'ConnectTimeout=10', SERVER, 'cat /opt/wechat-ai/.env'],
    capture_output=True, timeout=20
)
if result.returncode != 0:
    sys.exit(f"SSH失败: {result.stderr.decode(errors='replace')}")

env_vars = {}
for line in result.stdout.decode('utf-8', errors='replace').splitlines():
    line = line.strip()
    if '=' in line and not line.startswith('#'):
        k, _, v = line.partition('=')
        env_vars[k.strip()] = v.strip()

COS_SECRET_ID  = env_vars.get('COS_SECRET_ID', '')
COS_SECRET_KEY = env_vars.get('COS_SECRET_KEY', '')
COS_REGION     = env_vars.get('COS_REGION', '')
COS_BUCKET     = env_vars.get('COS_BUCKET', '')
IMAGE_BASE_URL = env_vars.get('IMAGE_BASE_URL', '').rstrip('/')

if not COS_REGION or not COS_BUCKET:
    sys.exit("COS配置不完整，请检查服务器.env")

print(f"    COS_REGION={COS_REGION}, BUCKET={COS_BUCKET}")

from qcloud_cos import CosConfig, CosS3Client
cos_client = CosS3Client(CosConfig(
    Region=COS_REGION, SecretId=COS_SECRET_ID, SecretKey=COS_SECRET_KEY
))

# ── Step 2: 解析docx ──────────────────────────────────────────────────────────
print(f"[2/5] 解析 {os.path.basename(DOCX_PATH)} ...")

def get_para_text(p):
    return ''.join(t.text or '' for t in p.iter(f'{{{W}}}t'))

def get_para_img_rids(p):
    return [b.get(f'{{{R}}}embed')
            for b in p.findall(f'.//{{{A}}}blip')
            if b.get(f'{{{R}}}embed')]

with zipfile.ZipFile(DOCX_PATH) as z:
    rels_root = ET.fromstring(z.read('word/_rels/document.xml.rels'))
    rid_to_target = {r.get('Id'): r.get('Target')
                     for r in rels_root if r.get('Id')}

    paragraphs = ET.fromstring(z.read('word/document.xml')) \
        .find(f'{{{W}}}body').findall(f'{{{W}}}p')

    image_data = {}
    for name in z.namelist():
        if name.startswith('word/media/') and name != 'word/media/':
            fname = name.replace('word/media/', '')
            image_data[fname] = z.read(name)

print(f"    段落: {len(paragraphs)}, 图片: {len(image_data)}")

# 构建段落列表
paras = []
for para in paragraphs:
    text = get_para_text(para).strip()
    rids = get_para_img_rids(para)
    imgs = []
    for rid in rids:
        target = rid_to_target.get(rid, '')
        if target and 'NULL' not in target:
            fname = target.replace('media/', '').replace('../media/', '')
            if fname in image_data:
                imgs.append(fname)
    if text or imgs:
        paras.append({"text": text, "images": imgs})

# 解析Q&A结构
Q_PAT   = re.compile(r'^Q\d+[:：].+', re.IGNORECASE)
SKU_PAT = re.compile(r'^SKU')

qa_list, current_q = [], None
current_a, current_imgs, current_sku = [], [], "通用"

def flush():
    if current_q and current_a:
        answer = '\n'.join(p for p in current_a if p).strip()
        if answer:
            qa_list.append({"sku": current_sku, "question": current_q,
                            "answer": answer, "images": list(current_imgs)})

for p in paras:
    text, imgs = p["text"], p["images"]
    if Q_PAT.match(text):
        flush()
        current_q, current_a, current_imgs = text, [], list(imgs)
    elif SKU_PAT.match(text):
        flush()
        current_q, current_a, current_imgs = None, [], []
        current_sku = text
    elif current_q is not None:
        if text:
            current_a.append(text)
        current_imgs.extend(imgs)
flush()

print(f"    解析Q&A: {len(qa_list)} 条")

# ── Step 3: 对比现有知识库 ────────────────────────────────────────────────────
print("[3/5] 对比现有知识库...")
with open(KB_PATH, encoding='utf-8') as f:
    existing_kb = json.load(f)

existing_qs = {item['question'] for item in existing_kb}
print(f"    现有: {len(existing_kb)} 条")

# ── Step 4: 上传图片 & 构建新条目 ─────────────────────────────────────────────
print("[4/5] 上传新图片到COS，构建新条目...")

uploaded_cache = {}

def upload_image(fname):
    if fname in uploaded_cache:
        return uploaded_cache[fname]
    cos_key = f'kb-images/{fname}'
    ext = fname.rsplit('.', 1)[-1].lower() if '.' in fname else 'png'
    ctype = 'image/jpeg' if ext in ('jpg', 'jpeg') else f'image/{ext}'
    try:
        cos_client.put_object(Bucket=COS_BUCKET, Body=image_data[fname],
                              Key=cos_key, ContentType=ctype)
        url = (f"{IMAGE_BASE_URL}/{cos_key}" if IMAGE_BASE_URL else
               f"https://{COS_BUCKET}.cos.{COS_REGION}.myqcloud.com/{cos_key}")
        uploaded_cache[fname] = url
        return url
    except Exception as e:
        print(f"    上传失败 {fname}: {e}")
        return ''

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
    q_text = re.sub(r'^Q\d+[:：]\s*', '', question)
    kws = set(re.findall(r'[\u4e00-\u9fff]{2,8}', q_text)[:6])
    sku_name = re.sub(r'^SKU[^\u4e00-\u9fff]*', '', sku).strip()
    if sku_name:
        kws.add(sku_name[:12])
    for pat, words in KW_MAP:
        if re.search(pat, q_text):
            kws.update(words)
    return list(kws)[:15]

new_entries = []
upload_count = 0

for qa in qa_list:
    q_text = re.sub(r'^Q\d+[:：]\s*', '', qa['question']).strip()
    answer = qa['answer']

    # 过滤"转人工"提示和空答案
    if not answer or ('转人工' in answer and len(answer) < 35):
        continue
    # 跳过已存在的问题
    if any(q_text in ex or ex in q_text for ex in existing_qs):
        continue

    image_url = ''
    for fname in qa['images'][:1]:
        image_url = upload_image(fname)
        if image_url:
            upload_count += 1
            break

    new_entries.append({
        "question": q_text,
        "answer": answer,
        "keywords": make_keywords(qa['question'], qa['sku']),
        "image_url": image_url,
    })

print(f"    新增: {len(new_entries)} 条，上传图片: {upload_count} 张")

# ── Step 5: 合并保存 ──────────────────────────────────────────────────────────
print("[5/5] 合并写入knowledge_base.json...")
merged = existing_kb + new_entries
with open(KB_PATH, 'w', encoding='utf-8') as f:
    json.dump(merged, f, ensure_ascii=False, indent=2)

print(f"\n完成!")
print(f"  原有: {len(existing_kb)} | 新增: {len(new_entries)} | 合计: {len(merged)}")
print(f"  图片已上传至 COS kb-images/ 目录")

# ── Step 3.5: 补全短关键词（修复品牌省略问题）────────────────────────────────────
import subprocess, sys as _sys
_fix_script = Path("D:/小程序ai客服webhook/fix_short_keywords.py")
if _fix_script.exists():
    print("\n[Step 3.5] 正在补全短关键词...")
    _result = subprocess.run(
        [_sys.executable, str(_fix_script), "--apply"],
        capture_output=True, text=True, encoding="utf-8"
    )
    print(_result.stdout.strip())
    if _result.returncode != 0:
        print(f"[警告] 短关键词补全失败: {_result.stderr[:200]}")
else:
    print(f"[警告] fix_short_keywords.py 未找到（{_fix_script}），跳过短关键词补全")

# 输出摘要供Skill展示
summary = {
    "total_parsed": len(qa_list),
    "existing": len(existing_kb),
    "new_added": len(new_entries),
    "images_uploaded": upload_count,
    "total": len(merged),
    "examples": [e["question"] for e in new_entries[:3]],
}
print("\nSUMMARY_JSON:" + json.dumps(summary, ensure_ascii=False))
