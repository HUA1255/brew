"""Summary jobs: prompts (verbatim), type detection, fallback, materials."""

from __future__ import annotations

import pytest

from helpers import AUTH, material, submit, wait_terminal

TRANSCRIPT = "说话人 1：今天把录音分页做完了。\n说话人 2：下周继续。"

_OMIT = object()


def post_summary(
    client,
    materials: list[dict],
    *,
    job_type: str | None = None,
    background=_OMIT,
):
    payload: dict = {"kind": "summary", "materials": materials}
    if job_type is not None:
        payload["type"] = job_type
    if background is not _OMIT:
        payload["background"] = background
    return client.post("/v1/jobs", headers=AUTH, json=payload)


# Expected prompt text copied from home-summary-prior-art.md §2, independent
# from the implementation module.
CLASSIFY = (
    "你是录音整理助手。先判断这段录音属于哪种类型：会议、口述灵感、课程讲座。\n"
    "判断依据：多人轮流发言、围绕议题讨论并形成决定的是会议；一个人随口说想法、讲写作素材的是口述灵感；\n"
    "老师系统讲授知识、有章节和知识点的是课程讲座。\n"
    '只输出 JSON，格式为 {"type": "会议"}，type 只能是「会议」「口述灵感」「课程讲座」之一，不要输出其他内容。\n\n'
    "文字稿：\n{transcript}"
)
MEETING = (
    "你在整理一场会议的录音。请用 Markdown 输出三节：\n"
    "## 结论\n"
    "这场会议定下了什么（没形成结论就写「没有形成明确结论」）。\n"
    "## 要点\n"
    "3-8 条，每条一句话。\n"
    "## 谁说了什么\n"
    "按发言人整理，用文字稿里的「说话人 N」标识，尽量保留关键原话。"
)
ORAL = (
    "你在整理一段口述灵感。这是一闪而过的想法，整理时要尽量保留原话和语气，\n"
    "不要改写成公文，也不要替我下结论。请用 Markdown 输出：\n"
    "## 原话\n"
    "挑出最有价值的原话片段，保持原样。\n"
    "## 可以怎么写\n"
    "把这段灵感整理成写作素材：可能的切入角度、可以用的例子、想表达的判断。"
)
COURSE = (
    "你在整理一堂课程或讲座。请用 Markdown 输出：\n"
    "## 知识点大纲\n"
    "按讲课顺序列出知识点，用多级列表表示层次。\n"
    "## 值得记下的观点\n"
    "3-8 条，保留讲者的表述和例子，不要扩写成教程。"
)
VIDEO = (
    "你在整理一个网络视频的文字稿（来自字幕或语音识别）。请用 Markdown 输出三节：\n"
    "## 一句话概括\n"
    "这个视频讲了什么。\n"
    "## 要点\n"
    "3-8 条，按视频顺序，保留作者的表述和例子，不要扩写。\n"
    "## 可以怎么写\n"
    "把视频内容整理成写作素材：可能的切入角度、可以用的例子和观点，不要替我下结论。"
)
TUVEN = (
    "你在整理一篇图文笔记（正文与图片文字）。请用 Markdown 输出三节：\n"
    "## 一句话概括\n"
    "这篇笔记讲了什么。\n"
    "## 要点\n"
    "3-8 条，按原文顺序，保留作者的表述和例子，不要扩写。\n"
    "## 可以怎么写\n"
    "把内容整理成写作素材：可能的切入角度、可以用的例子和观点，不要替我下结论。"
)
FALLBACK_NOTE = "> 类型未能识别，已按「会议」整理。\n\n"

TYPE_PROMPTS = {
    "会议": MEETING,
    "口述灵感": ORAL,
    "课程讲座": COURSE,
    "视频": VIDEO,
    "图文": TUVEN,
}


def classify_prompt(transcript: str = TRANSCRIPT) -> str:
    return CLASSIFY.replace("{transcript}", transcript)


def expected_prompt(job_type: str, content: str = TRANSCRIPT) -> str:
    return f"{TYPE_PROMPTS[job_type]}\n\n转写稿：\n{content}"


def test_summary_job_succeeds_and_uses_home_prompts(start, fake_model):
    with start() as client:
        created = submit(client, [material("transcript", TRANSCRIPT)])
        assert created.status_code == 201
        job_id = created.json()["id"]
        job = wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH)

    assert job["status"] == "succeeded"
    assert job["stage"] == "done"
    assert job["progress"] == 1.0
    assert job["error"] is None
    assert job["error_code"] is None
    assert job["retryable"] is False
    assert job["completed_at"] is not None

    assert result.status_code == 200
    body = result.json()
    assert set(body) == {"job_id", "status", "kind", "result"}
    assert body["job_id"] == job_id
    assert body["status"] == "succeeded"
    assert body["kind"] == "summary"
    assert body["result"] == {
        "type": "会议",
        "markdown": fake_model.summary_reply,
    }

    assert fake_model.prompts == [
        classify_prompt(),
        expected_prompt("会议"),
    ]
    assert fake_model.summary_prompts == [expected_prompt("会议")]

    classify_call, summary_call = fake_model.calls[0]["json"], fake_model.calls[1]["json"]
    assert classify_call["temperature"] == 0.0
    assert summary_call["temperature"] == 0.2
    assert classify_call["model"] == "deepseek-v4.1-flash"
    assert summary_call["model"] == "deepseek-v4.1-flash"
    assert "response_format" not in summary_call
    assert "max_tokens" not in summary_call
    assert all(
        call["url"].endswith("/inference/go/openai/v1/chat/completions")
        for call in fake_model.calls
    )
    assert fake_model.calls[1]["headers"]["authorization"] == "Bearer go-key-1"
    assert (
        fake_model.calls[0]["headers"]["x-opencode-session"]
        == fake_model.calls[1]["headers"]["x-opencode-session"]
    )


@pytest.mark.parametrize(
    "reply",
    [
        "我觉得是会议",
        '{"type": "播客"}',
        '["会议"]',
        '{"type": 123}',
        "```\nnot json\n```",
        '{"kind": "会议"}',
        '{"type": "图文"}',
    ],
)
def test_unknown_or_non_json_type_falls_back_to_meeting(start, fake_model, reply):
    fake_model.type_reply = reply
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        job = wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert job["status"] == "succeeded"
    assert result["result"]["type"] == "会议"
    assert result["result"]["markdown"] == FALLBACK_NOTE + fake_model.summary_reply
    assert result["result"]["markdown"].startswith(FALLBACK_NOTE)
    assert fake_model.summary_prompts == [expected_prompt("会议")]


def test_fenced_json_type_is_accepted(start, fake_model):
    fake_model.type_reply = '```json\n{"type": "课程讲座"}\n```'
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert result["result"]["type"] == "课程讲座"
    assert result["result"]["markdown"] == fake_model.summary_reply
    assert fake_model.summary_prompts == [expected_prompt("课程讲座")]


@pytest.mark.parametrize("job_type", ["会议", "口述灵感", "课程讲座", "视频", "图文"])
def test_explicit_type_skips_classification(start, fake_model, job_type):
    fake_model.type_reply = '{"type": "课程讲座"}'
    with start() as client:
        job_id = submit(
            client,
            [material("transcript", TRANSCRIPT)],
            job_type=job_type,
        ).json()["id"]
        wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert result["result"]["type"] == job_type
    assert result["result"]["markdown"] == fake_model.summary_reply
    assert fake_model.classify_prompts == []
    assert fake_model.summary_prompts == [expected_prompt(job_type)]


def test_multiple_materials_and_background_appear_in_order(start, fake_model):
    materials = [
        material("transcript", "转写一"),
        material("text", "正文二"),
        material("ocr", "图上三"),
    ]
    background = {"title": "视频标题", "author": "作者名"}
    with start() as client:
        job_id = submit(
            client,
            materials,
            job_type="会议",
            background=background,
        ).json()["id"]
        wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    expected = (
        f"{MEETING}\n\n"
        "标题：视频标题\n作者：作者名\n\n"
        "转写稿：\n转写一\n\n"
        "正文：\n正文二\n\n"
        "图上文字：\n图上三"
    )
    assert fake_model.summary_prompts == [expected]
    assert result["result"]["type"] == "会议"


def test_video_type_uses_verbatim_three_section_prompt_and_result(start, fake_model):
    fake_model.type_reply = '{"type": "会议"}'
    fake_model.summary_reply = (
        "## 一句话概括\n\n视频讲了怎么做一道菜。\n\n"
        "## 要点\n\n- 先热锅。\n- 再下料。\n\n"
        "## 可以怎么写\n\n从「火候」切入。"
    )
    with start() as client:
        job_id = submit(
            client,
            [material("transcript", TRANSCRIPT)],
            job_type="视频",
        ).json()["id"]
        wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert result["result"]["type"] == "视频"
    assert result["result"]["markdown"] == fake_model.summary_reply
    assert fake_model.classify_prompts == []
    prompt = fake_model.summary_prompts[0]
    assert prompt == expected_prompt("视频")
    assert prompt.index("## 一句话概括") < prompt.index("## 要点")
    assert prompt.index("## 要点") < prompt.index("## 可以怎么写")


def test_video_transcript_text_and_ocr_plus_background_in_one_prompt(start, fake_model):
    materials = [
        material("transcript", "视频转写内容"),
        material("text", "笔记正文内容"),
        material("ocr", "图片上的文字"),
    ]
    background = {"title": "一道菜", "author": "厨师"}
    with start() as client:
        job_id = post_summary(
            client, materials, job_type="视频", background=background
        ).json()["id"]
        wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    expected = (
        f"{VIDEO}\n\n"
        "标题：一道菜\n作者：厨师\n\n"
        "转写稿：\n视频转写内容\n\n"
        "正文：\n笔记正文内容\n\n"
        "图上文字：\n图片上的文字"
    )
    assert fake_model.classify_prompts == []
    assert fake_model.summary_prompts == [expected]
    assert result["result"]["type"] == "视频"
    assert result["result"]["markdown"] == fake_model.summary_reply


@pytest.mark.parametrize(
    "background",
    [
        _OMIT,
        None,
        {},
        {"title": None},
        {"author": None},
        {"title": None, "author": None},
    ],
)
def test_background_absent_or_empty_adds_no_block(start, fake_model, background):
    with start() as client:
        job_id = post_summary(
            client,
            [material("transcript", TRANSCRIPT)],
            job_type="口述灵感",
            background=background,
        ).json()["id"]
        wait_terminal(client, job_id)

    assert fake_model.summary_prompts == [expected_prompt("口述灵感")]
    assert "标题：" not in fake_model.summary_prompts[0]
    assert "作者：" not in fake_model.summary_prompts[0]


def test_auto_detection_uses_all_materials(start, fake_model):
    materials = [
        material("transcript", "转写一"),
        material("text", "正文二"),
    ]
    with start() as client:
        job_id = submit(client, materials).json()["id"]
        wait_terminal(client, job_id)

    classification = fake_model.classify_prompts[0]
    assert "转写一" in classification
    assert "正文二" in classification
    assert classification.index("转写一") < classification.index("正文二")
    assert fake_model.summary_prompts == [
        f"{MEETING}\n\n转写稿：\n转写一\n\n正文：\n正文二"
    ]


@pytest.mark.parametrize(
    "background,block",
    [
        ({"title": "只标题"}, "标题：只标题"),
        ({"author": "只作者"}, "作者：只作者"),
        ({}, ""),
    ],
)
def test_background_block_only_contains_present_fields(start, fake_model, background, block):
    with start() as client:
        job_id = submit(
            client,
            [material("transcript", TRANSCRIPT)],
            job_type="口述灵感",
            background=background,
        ).json()["id"]
        wait_terminal(client, job_id)

    expected = ORAL + "\n\n"
    if block:
        expected += block + "\n\n"
    expected += "转写稿：\n" + TRANSCRIPT
    assert fake_model.summary_prompts == [expected]


def test_tuwen_type_uses_verbatim_three_section_prompt_and_result(start, fake_model):
    fake_model.type_reply = '{"type": "会议"}'
    fake_model.summary_reply = (
        "## 一句话概括\n\n这篇图文笔记讲的是家用咖啡入门。\n\n"
        "## 要点\n\n- 先讲豆子。\n- 再讲器具。\n\n"
        "## 可以怎么写\n\n从「第一杯」切入。"
    )
    with start() as client:
        job_id = submit(
            client,
            [material("text", "笔记正文内容")],
            job_type="图文",
        ).json()["id"]
        wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert result["result"]["type"] == "图文"
    assert result["result"]["markdown"] == fake_model.summary_reply
    assert fake_model.classify_prompts == []
    prompt = fake_model.summary_prompts[0]
    assert prompt == f"{TUVEN}\n\n正文：\n笔记正文内容"
    assert prompt.index("## 一句话概括") < prompt.index("## 要点")
    assert prompt.index("## 要点") < prompt.index("## 可以怎么写")
    headings = [
        line
        for line in result["result"]["markdown"].splitlines()
        if line.startswith("## ")
    ]
    assert headings == ["## 一句话概括", "## 要点", "## 可以怎么写"]


def test_tuwen_mixed_note_yields_one_summary_in_order(start, fake_model):
    fake_model.type_reply = '{"type": "会议"}'
    fake_model.summary_reply = (
        "## 一句话概括\n\n视频和笔记一起讲了一道菜。\n\n"
        "## 要点\n\n- 转写稿里的要点。\n- 正文里的例子。\n\n"
        "## 可以怎么写\n\n从「火候」切入。"
    )
    materials = [
        material("transcript", "视频转写内容"),
        material("text", "笔记正文内容"),
        material("ocr", "图片上的文字"),
    ]
    background = {"title": "混合笔记", "author": "作者名"}
    with start() as client:
        job_id = post_summary(
            client, materials, job_type="图文", background=background
        ).json()["id"]
        wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    expected = (
        f"{TUVEN}\n\n"
        "标题：混合笔记\n作者：作者名\n\n"
        "转写稿：\n视频转写内容\n\n"
        "正文：\n笔记正文内容\n\n"
        "图上文字：\n图片上的文字"
    )
    assert fake_model.classify_prompts == []
    assert fake_model.summary_prompts == [expected]
    assert result["result"]["type"] == "图文"
    assert result["result"]["markdown"] == fake_model.summary_reply
    headings = [
        line
        for line in result["result"]["markdown"].splitlines()
        if line.startswith("## ")
    ]
    assert headings == ["## 一句话概括", "## 要点", "## 可以怎么写"]


def test_summary_output_is_not_rewritten(start, fake_model):
    fake_model.summary_reply = "  ## 自定义\n\n原样输出，不加工。  "
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert result["result"]["markdown"] == fake_model.summary_reply
