"""Summary prompts, type detection and prompt assembly.

The prompt strings are migrated verbatim from home's summarizer at
``F:\\ZcodeProjects\\DSHdesktop\\home\\src\\home_service\\summarizer.py``
(commit ``0c85130``); the tests assert the exact Chinese text.
"""

from __future__ import annotations

import json

TYPES = ("会议", "口述灵感", "课程讲座", "视频", "图文")
CLASSIFY_TYPES = ("会议", "口述灵感", "课程讲座")
VIDEO_TYPE = "视频"
FALLBACK_TYPE = "会议"
FALLBACK_NOTE = "> 类型未能识别，已按「会议」整理。\n\n"

CLASSIFY_SYSTEM = "你只负责判断录音类型，回复必须是一个 JSON 对象。"
SUMMARY_SYSTEM = "你是中文录音整理助手，只输出 Markdown 摘要正文。"

CLASSIFY_PROMPT = (
    "你是录音整理助手。先判断这段录音属于哪种类型：会议、口述灵感、课程讲座。\n"
    "判断依据：多人轮流发言、围绕议题讨论并形成决定的是会议；一个人随口说想法、讲写作素材的是口述灵感；\n"
    "老师系统讲授知识、有章节和知识点的是课程讲座。\n"
    '只输出 JSON，格式为 {{"type": "会议"}}，type 只能是「会议」「口述灵感」「课程讲座」之一，不要输出其他内容。\n\n'
    "文字稿：\n{transcript}"
)

SUMMARY_PROMPTS = {
    "会议": (
        "你在整理一场会议的录音。请用 Markdown 输出三节：\n"
        "## 结论\n"
        "这场会议定下了什么（没形成结论就写「没有形成明确结论」）。\n"
        "## 要点\n"
        "3-8 条，每条一句话。\n"
        "## 谁说了什么\n"
        "按发言人整理，用文字稿里的「说话人 N」标识，尽量保留关键原话。"
    ),
    "口述灵感": (
        "你在整理一段口述灵感。这是一闪而过的想法，整理时要尽量保留原话和语气，\n"
        "不要改写成公文，也不要替我下结论。请用 Markdown 输出：\n"
        "## 原话\n"
        "挑出最有价值的原话片段，保持原样。\n"
        "## 可以怎么写\n"
        "把这段灵感整理成写作素材：可能的切入角度、可以用的例子、想表达的判断。"
    ),
    "课程讲座": (
        "你在整理一堂课程或讲座。请用 Markdown 输出：\n"
        "## 知识点大纲\n"
        "按讲课顺序列出知识点，用多级列表表示层次。\n"
        "## 值得记下的观点\n"
        "3-8 条，保留讲者的表述和例子，不要扩写成教程。"
    ),
    "视频": (
        "你在整理一个网络视频的文字稿（来自字幕或语音识别）。请用 Markdown 输出三节：\n"
        "## 一句话概括\n"
        "这个视频讲了什么。\n"
        "## 要点\n"
        "3-8 条，按视频顺序，保留作者的表述和例子，不要扩写。\n"
        "## 可以怎么写\n"
        "把视频内容整理成写作素材：可能的切入角度、可以用的例子和观点，不要替我下结论。"
    ),
    "图文": (
        "你在整理一篇图文笔记（正文与图片文字）。请用 Markdown 输出三节：\n"
        "## 一句话概括\n"
        "这篇笔记讲了什么。\n"
        "## 要点\n"
        "3-8 条，按原文顺序，保留作者的表述和例子，不要扩写。\n"
        "## 可以怎么写\n"
        "把内容整理成写作素材：可能的切入角度、可以用的例子和观点，不要替我下结论。"
    ),
}

MATERIAL_LABELS = {
    "transcript": "转写稿",
    "text": "正文",
    "ocr": "图上文字",
}


def extract_json_object(text: str) -> dict | None:
    """Extract the first JSON object from a reply, tolerating fences/prose."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    candidates = [cleaned]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


def parse_type(text: str) -> str | None:
    """Extract a known type from the classify reply, tolerating fences/prose."""
    data = extract_json_object(text)
    if data is None:
        return None
    value = data.get("type")
    return (
        value.strip()
        if isinstance(value, str) and value.strip() in CLASSIFY_TYPES
        else None
    )


def classify_text(materials: list[dict]) -> str:
    return "\n\n".join(material["content"] for material in materials)


def background_block(background: dict | None) -> str:
    if not background:
        return ""
    lines = []
    if background.get("title"):
        lines.append(f"标题：{background['title']}")
    if background.get("author"):
        lines.append(f"作者：{background['author']}")
    return "\n".join(lines)


def build_summary_prompt(
    summary_type: str,
    materials: list[dict],
    background: dict | None = None,
) -> str:
    sections = [SUMMARY_PROMPTS[summary_type]]
    block = background_block(background)
    if block:
        sections.append(block)
    for material in materials:
        label = MATERIAL_LABELS[material["kind"]]
        sections.append(f"{label}：\n{material['content']}")
    return "\n\n".join(sections)
