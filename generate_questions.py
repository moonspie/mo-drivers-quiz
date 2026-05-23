#!/usr/bin/env python3
"""
用 Claude API 从 MO Driver Guide PDF 生成练习题库。

依赖安装：
    pip install anthropic pypdf requests

运行：
    ANTHROPIC_API_KEY=sk-xxx python3 generate_questions.py

输出：questions.json（100+ 道选择题）
"""

import json
import os
import sys
import time
from pathlib import Path

import anthropic
import requests

try:
    from pypdf import PdfReader
except ImportError:
    print("缺少依赖，请先运行：pip install anthropic pypdf requests")
    sys.exit(1)

GUIDE_URL = "https://dor.mo.gov/forms/Driver%20Guide.pdf"
PDF_PATH = Path(__file__).parent / "mo-driver-guide.pdf"
OUTPUT_PATH = Path(__file__).parent / "questions.json"

CHUNK_SIZE = 2000
MIN_CHUNK_LEN = 400

SYSTEM_PROMPT = """你是密苏里州 DMV 驾照考试出题专家。根据用户提供的 Driver Guide 段落，生成与真题风格一致的4选1选择题。

要求：
- 重点关注数字（速度/距离/时间限制）、交通标志、违规处罚、优先权规则等高频考点
- 每题有且仅有一个正确答案
- 干扰项设计合理，避免明显错误
- explanation 简短（1-2句话），说明为什么正确答案是对的
- 输出严格 JSON，不要有任何额外文字

输出格式：
{
  "questions": [
    {
      "section": "章节名称（英文）",
      "question": "问题文本（英文）",
      "options": ["A选项", "B选项", "C选项", "D选项"],
      "answer": 0,
      "explanation": "解析（英文，1-2句）"
    }
  ]
}"""


def download_pdf() -> Path:
    if PDF_PATH.exists():
        print(f"PDF 已存在，跳过下载：{PDF_PATH.name}")
        return PDF_PATH

    print(f"下载 MO Driver Guide...")
    resp = requests.get(GUIDE_URL, timeout=60, stream=True)
    if resp.status_code != 200:
        print(f"下载失败 ({resp.status_code})，请手动下载到：{PDF_PATH}")
        sys.exit(1)

    with open(PDF_PATH, "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            f.write(chunk)
    print(f"下载完成：{PDF_PATH.name} ({PDF_PATH.stat().st_size // 1024} KB)")
    return PDF_PATH


def extract_chunks(pdf_path: Path) -> list[dict]:
    reader = PdfReader(str(pdf_path))
    print(f"PDF 共 {len(reader.pages)} 页，开始提取文本...")

    chunks = []
    current_text = ""
    current_section = "General"

    for i, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        current_text += " " + text.strip()

        if len(current_text) >= CHUNK_SIZE or i == len(reader.pages) - 1:
            if len(current_text) >= MIN_CHUNK_LEN:
                chunks.append({
                    "section": current_section,
                    "text": current_text[:CHUNK_SIZE].strip(),
                    "pages": f"~{i+1}"
                })
            current_text = current_text[CHUNK_SIZE:]

    print(f"提取完成：{len(chunks)} 个文本块")
    return chunks


def generate_from_chunk(client: anthropic.Anthropic, chunk: dict) -> list[dict]:
    user_msg = f"""请从以下 Missouri Driver Guide 段落中生成 6-8 道练习题：

---
{chunk['text']}
---

章节参考：{chunk['section']}"""

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1500,
            system=[
                {
                    "type": "text",
                    "text": SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_msg}],
        )

        raw = response.content[0].text.strip()
        # 处理可能的 markdown 代码块包裹
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        raw = raw.strip()

        data = json.loads(raw)
        questions = data.get("questions", [])
        return questions

    except json.JSONDecodeError as e:
        print(f"  JSON 解析失败（跳过）：{e}")
        return []
    except anthropic.APIError as e:
        print(f"  API 错误（跳过）：{e}")
        return []


def deduplicate(questions: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for q in questions:
        key = q.get("question", "").strip().lower()[:80]
        if key and key not in seen:
            seen.add(key)
            result.append(q)
    return result


def main():
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key or "xxx" in api_key:
        print("请设置环境变量 ANTHROPIC_API_KEY")
        sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)

    pdf_path = download_pdf()
    chunks = extract_chunks(pdf_path)

    all_questions = []
    for i, chunk in enumerate(chunks):
        print(f"处理块 {i+1}/{len(chunks)}...", end=" ", flush=True)
        qs = generate_from_chunk(client, chunk)
        print(f"生成 {len(qs)} 题")
        all_questions.extend(qs)

        if i < len(chunks) - 1:
            time.sleep(0.5)

    all_questions = deduplicate(all_questions)

    # 加上序号
    for idx, q in enumerate(all_questions):
        q["id"] = idx + 1

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(all_questions, f, ensure_ascii=False, indent=2)

    print(f"\n完成！共生成 {len(all_questions)} 道题 -> {OUTPUT_PATH.name}")


if __name__ == "__main__":
    main()
