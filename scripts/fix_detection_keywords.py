"""
fix_detection_keywords.py — 检测报告条目关键词优化脚本

问题背景：
  用户问"XX产品检测报告"时，RAG 算法用 bi-gram + 关键词评分。
  若其他"XX产品xxx"条目的关键词也匹配查询，会导致检测报告条目被压制排不到第一。

解决方案：
  1. 提取产品名后缀与"检测/质检/检验报告"的组合词（如"驼乳粉检测报告"）
  2. 仅添加"是目标问题子字符串"的关键词（确保查询时能命中）
  3. 运行排名模拟，报告仍有问题的条目

用法:
  python fix_detection_keywords.py              # dry-run，只打印不写文件
  python fix_detection_keywords.py --apply      # 实际写入 knowledge_base.json
"""

import sys
import json
import pathlib
import re

KB_PATH = pathlib.Path('D:/小程序ai客服webhook/wechat_ai_service/knowledge_base.json')

DETECTION_MARKERS = ['检测报告', '质检报告', '检验报告']
DETECTION_TERMS   = ['检测报告', '质检报告', '检验报告', '检测', '质检']


# ── 评分函数（与服务器 rag_service.py 保持一致）────────────────────────────────

def _cjk_bigrams(text: str) -> set:
    """提取连续两个汉字组成的 bi-gram 集合"""
    return {
        text[i:i+2]
        for i in range(len(text) - 1)
        if all('\u4e00' <= c <= '\u9fff' for c in text[i:i+2])
    }


def _score(query: str, entry: dict) -> float:
    """bi-gram + 关键词评分（与服务器算法一致）"""
    score = 0.0
    for kw in entry.get('keywords', []):
        if kw and kw in query:
            score += 2.0
    query_bigrams = _cjk_bigrams(query)
    q_bigrams = _cjk_bigrams(entry.get('question', ''))
    score += len(query_bigrams & q_bigrams) * 0.8
    return score


# ── 关键词生成 ────────────────────────────────────────────────────────────────

def extract_product_name(question: str) -> str:
    """从问题中提取产品名（去掉末尾的检测/质检相关词）"""
    cleaned = re.sub(
        r'[有]?(检测报告|质检报告|检验报告|检测|质检|检验)[吗？!！]?$',
        '', question.strip()
    ).strip()
    return cleaned


def generate_compound_keywords(product_name: str, question: str) -> set:
    """
    生成"产品名后缀 + 检测词"组合，仅保留是 question 子字符串的（确保查询命中）。
    取产品名末 2~8 个汉字作为后缀，与检测词拼接。
    """
    candidates = set()
    name = product_name
    for length in range(2, min(len(name) + 1, 9)):
        suffix = name[-length:]
        if not all('\u4e00' <= c <= '\u9fff' for c in suffix):
            continue
        for det in DETECTION_TERMS:
            combo = suffix + det
            if combo in question:
                candidates.add(combo)
    return candidates


# ── 主流程 ────────────────────────────────────────────────────────────────────

def main():
    apply = '--apply' in sys.argv

    with open(KB_PATH, 'r', encoding='utf-8') as f:
        kb = json.load(f)

    # 找出所有检测报告类条目
    detection_pairs = [
        (i, e) for i, e in enumerate(kb)
        if any(m in e.get('question', '') for m in DETECTION_MARKERS)
    ]
    print(f'[fix_detection] 检测报告条目: {len(detection_pairs)} 条')

    added_count = 0
    for idx, entry in detection_pairs:
        question = entry['question']
        existing_kws = set(entry.get('keywords', []))

        product_name = extract_product_name(question)
        candidates   = generate_compound_keywords(product_name, question)
        new_kws      = candidates - existing_kws

        if new_kws:
            if apply:
                kb[idx]['keywords'] = list(existing_kws) + list(new_kws)
            added_count += 1
            print(f'  +kw [{question[:35]}] → {sorted(new_kws)}')

    # ── 排名验证 ──────────────────────────────────────────────────────────────
    verify_kb = kb  # 用修改后的 kb 验证（apply=False 时 kb 未改动）
    problems = []
    for idx, entry in detection_pairs:
        question     = entry['question']
        curr_entry   = verify_kb[idx]
        target_score = _score(question, curr_entry)
        top_score    = max(_score(question, e) for e in verify_kb)
        if target_score < top_score:
            rivals = [e['question'] for e in verify_kb if _score(question, e) == top_score]
            problems.append((question, target_score, top_score, rivals[:2]))

    print(f'\n[fix_detection] 需补充关键词: {added_count} 条')
    print(f'[fix_detection] 验证后仍被压制: {len(problems)} 条')
    for q, ts, top, rivals in problems:
        print(f'  ⚠ {q[:40]}')
        print(f'    target={ts:.1f}  top={top:.1f}  rival={rivals[0][:35]}')

    if apply and added_count > 0:
        tmp = KB_PATH.with_suffix('.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(kb, f, ensure_ascii=False, indent=2)
        tmp.replace(KB_PATH)
        print(f'\n[fix_detection] 已写入 {KB_PATH.name}（更新 {added_count} 条）')
    elif not apply:
        print(f'\n[dry-run] 加 --apply 参数实际写入')

    return len(problems)


if __name__ == '__main__':
    sys.exit(0 if main() == 0 else 1)
