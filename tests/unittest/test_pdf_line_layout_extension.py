from __future__ import annotations

import json

import pytest
from docvortex.schema import DocumentProperties, Producer

from mineru.backend import analyze
from mineru.backend.analysis.contracts import AnalysisResult
from mineru.backend.analysis.pdf.text import content as text_content
from mineru.backend.analysis.pdf.text.models import _AnalyzeLine, _AnalyzeSpan
from mineru.backend.line_layout import (
    MINERU_LINE_LAYOUT_EXTENSION,
    MINERU_LINE_LAYOUT_PRIVATE_KEY,
    MINERU_LINE_LAYOUT_SCHEMA,
    collect_line_layout_extension,
)
from mineru.backend.postprocess import document as postprocess_document
from mineru.config import LLMAidedConfig
from mineru.render.structured_content import render_structured_content
from mineru.types import BlockType, ContentType, MiddleJson, ModelJson


def _span(
    span_type: str,
    bbox: tuple[float, float, float, float],
    content: str,
    *,
    content_format: str = "default",
) -> _AnalyzeSpan:
    """构造带可选公式内容格式的私有 span。"""
    return _AnalyzeSpan(
        type=span_type,
        bbox=bbox,
        content=content,
        content_format=content_format,  # type: ignore[arg-type]
    )


def test_build_line_layout_lines_normalizes_geometry_and_keeps_text_and_formula() -> None:
    """行级详情保留归一化行框、文本与行内公式拼接、span 几何和竖排标记。"""
    lines = [
        _AnalyzeLine(
            bbox=(10.0, 20.0, 110.0, 40.0),
            spans=[
                _span(ContentType.TEXT, (10.0, 20.0, 60.0, 40.0), "第一行"),
                _span(ContentType.INLINE_EQUATION, (60.0, 20.0, 110.0, 40.0), "x^2"),
            ],
        ),
        _AnalyzeLine(
            bbox=(10.0, 50.0, 110.0, 70.0),
            spans=[_span(ContentType.TEXT, (10.0, 50.0, 110.0, 70.0), "第二行")],
            is_vertical=True,
        ),
    ]

    items = text_content._build_line_layout_lines(lines, (200.0, 100.0), BlockType.HEADER)

    assert items == [
        {
            "bbox": [0.05, 0.2, 0.55, 0.4],
            "text": r"第一行 \(x^2\)",
            "vertical": False,
            "spans": [
                {"type": "text", "content": "第一行", "bbox": [0.05, 0.2, 0.3, 0.4]},
                {"type": "inline_equation", "content": r"\(x^2\)", "bbox": [0.3, 0.2, 0.55, 0.4]},
            ],
            "block_type": "header",
        },
        {
            "bbox": [0.05, 0.5, 0.55, 0.7],
            "text": "第二行",
            "vertical": True,
            "spans": [{"type": "text", "content": "第二行", "bbox": [0.05, 0.5, 0.55, 0.7]}],
            "block_type": "header",
        },
    ]
    assert json.loads(json.dumps(items, ensure_ascii=False)) == items


def test_build_line_layout_lines_skips_empty_lines_and_preserves_inline_math_text() -> None:
    """空行与无文本 span 被跳过，text_with_inline_math 不重复包裹公式定界符。"""
    lines = [
        _AnalyzeLine(bbox=(0.0, 0.0, 50.0, 10.0), spans=[_span(ContentType.TEXT, (0.0, 0.0, 50.0, 10.0), "   ")]),
        _AnalyzeLine(
            bbox=(0.0, 20.0, 50.0, 30.0),
            spans=[
                _span(
                    ContentType.INLINE_EQUATION,
                    (0.0, 20.0, 50.0, 30.0),
                    "a+b",
                    content_format="text_with_inline_math",
                )
            ],
        ),
    ]

    items = text_content._build_line_layout_lines(lines, (100.0, 100.0), BlockType.INDEX)

    assert len(items) == 1
    assert items[0]["text"] == "a+b"
    assert items[0]["spans"] == [{"type": "inline_equation", "content": "a+b", "bbox": [0.0, 0.2, 0.5, 0.3]}]
    assert items[0]["block_type"] == "index"


def test_apply_block_metadata_attaches_private_line_layout_for_all_text_like_blocks() -> None:
    """正文外文本块也携带私有行详情，原 block bbox/content 与 lines 行为保持不变。"""
    lines = [
        _AnalyzeLine(
            bbox=(0.0, 0.0, 100.0, 10.0),
            spans=[_span(ContentType.TEXT, (0.0, 0.0, 100.0, 10.0), "索引条目")],
        ),
        _AnalyzeLine(bbox=(0.0, 20.0, 100.0, 30.0), spans=[]),
    ]
    blocks = [
        {"type": BlockType.TEXT, "bbox": [0.0, 0.0, 1.0, 1.0], "content": "已有正文"},
        {"type": BlockType.HEADER, "bbox": [0.0, 0.0, 1.0, 0.1], "content": ""},
        {"type": BlockType.FOOTER, "bbox": [0.0, 0.9, 1.0, 1.0], "content": "页脚"},
        {"type": BlockType.PAGE_NUMBER, "bbox": [0.4, 0.9, 0.6, 1.0], "content": "1"},
        {"type": BlockType.INDEX, "bbox": [0.0, 0.0, 1.0, 1.0], "content": ""},
        {"type": BlockType.IMAGE, "bbox": [0.0, 0.0, 1.0, 1.0], "content": "image"},
    ]

    text_content._apply_block_content_and_line_metadata(
        blocks,
        {index: lines for index in range(5)},
        (200.0, 100.0),
    )

    assert blocks[0]["content"] == "已有正文"
    assert blocks[0]["bbox"] == [0.0, 0.0, 1.0, 1.0]
    assert blocks[0]["lines"] == [
        {"bbox": [0.0, 0.0, 0.5, 0.1]},
        {"bbox": [0.0, 0.2, 0.5, 0.3]},
    ]
    assert blocks[1]["content"] == "索引条目"
    assert "lines" not in blocks[1]
    assert blocks[4]["content"] == "索引条目"
    assert "lines" not in blocks[4]
    assert MINERU_LINE_LAYOUT_PRIVATE_KEY not in blocks[5]
    for index, block in enumerate(blocks[:5]):
        assert block[MINERU_LINE_LAYOUT_PRIVATE_KEY] == {
            "page_size": [200.0, 100.0],
            "lines": [
                {
                    "bbox": [0.0, 0.0, 0.5, 0.1],
                    "text": "索引条目",
                    "vertical": False,
                    "spans": [
                        {
                            "type": "text",
                            "content": "索引条目",
                            "bbox": [0.0, 0.0, 0.5, 0.1],
                        }
                    ],
                    "block_type": block["type"],
                }
            ],
        }
    assert [block["type"] for block in blocks[:5]] == [
        BlockType.TEXT,
        BlockType.HEADER,
        BlockType.FOOTER,
        BlockType.PAGE_NUMBER,
        BlockType.INDEX,
    ]


def test_apply_block_metadata_removes_stale_private_line_layout() -> None:
    """重新回填时旧私有键被清理，不会残留在无行详情的块上。"""
    block = {
        "type": BlockType.TEXT,
        "content": "text",
        MINERU_LINE_LAYOUT_PRIVATE_KEY: {"page_size": [1.0, 1.0], "lines": [{"text": "stale"}]},
    }

    text_content._apply_block_content_and_line_metadata([block], {}, (100.0, 100.0))

    assert MINERU_LINE_LAYOUT_PRIVATE_KEY not in block


def test_collect_line_layout_extension_maps_pages_pops_private_keys_and_serializes() -> None:
    """扩展收集按 page_index_map 映射真实页号并清除私有键。"""
    pages = [
        [
            {"type": BlockType.TEXT, "content": [{"type": "text", "content": "p0"}]},
            {
                "type": BlockType.HEADER,
                "content": [{"type": "text", "content": "h0"}],
                MINERU_LINE_LAYOUT_PRIVATE_KEY: {
                    "page_size": [200.0, 100.0],
                    "lines": [{"bbox": [0.0, 0.0, 0.5, 0.1], "text": "h0", "block_type": "header"}],
                },
            },
        ],
        [
            {
                "type": BlockType.TEXT,
                "content": [{"type": "text", "content": "p2"}],
                MINERU_LINE_LAYOUT_PRIVATE_KEY: {
                    "page_size": [300.0, 400.0],
                    "lines": [{"bbox": [0.0, 0.0, 0.25, 0.25], "text": "p2", "block_type": "text"}],
                },
            }
        ],
    ]

    extension = collect_line_layout_extension(pages, page_index_map=[0, 2])

    assert extension == {
        "schema": MINERU_LINE_LAYOUT_SCHEMA,
        "pages": [
            {
                "page_idx": 0,
                "page_size": [200.0, 100.0],
                "lines": [{"bbox": [0.0, 0.0, 0.5, 0.1], "text": "h0", "block_type": "header"}],
            },
            {
                "page_idx": 2,
                "page_size": [300.0, 400.0],
                "lines": [{"bbox": [0.0, 0.0, 0.25, 0.25], "text": "p2", "block_type": "text"}],
            },
        ],
    }
    assert json.loads(json.dumps(extension, ensure_ascii=False)) == extension
    assert all(MINERU_LINE_LAYOUT_PRIVATE_KEY not in block for page in pages for block in page)


def test_collect_line_layout_extension_returns_none_without_line_details() -> None:
    """没有私有行详情时不新增扩展字段，保持既有输出兼容。"""
    assert collect_line_layout_extension([[{"type": BlockType.TEXT, "content": []}]]) is None
    assert collect_line_layout_extension([]) is None


def test_build_model_json_moves_private_line_layout_into_extensions() -> None:
    """ModelJson 构建后私有键不进入 pages，扩展保留真实页号与行详情。"""
    block = {
        "type": BlockType.TEXT,
        "bbox": [0.0, 0.0, 1.0, 1.0],
        "content": [{"type": "text", "content": "第一行"}],
        MINERU_LINE_LAYOUT_PRIVATE_KEY: {
            "page_size": [200.0, 100.0],
            "lines": [
                {
                    "bbox": [0.0, 0.0, 0.5, 0.1],
                    "text": "第一行",
                    "vertical": False,
                    "spans": [{"type": "text", "content": "第一行", "bbox": [0.0, 0.0, 0.5, 0.1]}],
                    "block_type": "text",
                }
            ],
        },
    }
    result = AnalysisResult(
        model_list=[[block]],
        effort="high",
        parse_mode="ocr",
        elapsed=1.0,
    )

    model_json = analyze._build_model_json(result, "pdf", [3], DocumentProperties())

    assert isinstance(model_json, ModelJson)
    assert model_json.page_index_map == [3]
    assert MINERU_LINE_LAYOUT_PRIVATE_KEY not in model_json.pages[0][0]
    assert model_json.extensions[MINERU_LINE_LAYOUT_EXTENSION] == {
        "schema": MINERU_LINE_LAYOUT_SCHEMA,
        "pages": [
            {
                "page_idx": 3,
                "page_size": [200.0, 100.0],
                "lines": [
                    {
                        "bbox": [0.0, 0.0, 0.5, 0.1],
                        "text": "第一行",
                        "vertical": False,
                        "spans": [{"type": "text", "content": "第一行", "bbox": [0.0, 0.0, 0.5, 0.1]}],
                        "block_type": "text",
                    }
                ],
            }
        ],
    }
    assert model_json.metadata.file_suffix == "pdf"


def test_middle_json_and_structured_content_keep_line_layout_extension() -> None:
    """MiddleJson 后处理与 structured_content 渲染完整保留行级扩展。"""
    expected_extension = {
        "schema": MINERU_LINE_LAYOUT_SCHEMA,
        "pages": [
            {
                "page_idx": 1,
                "page_size": [200.0, 100.0],
                "lines": [
                    {
                        "bbox": [0.1, 0.2, 0.9, 0.3],
                        "text": "第一行",
                        "vertical": False,
                        "spans": [{"type": "text", "content": "第一行", "bbox": [0.1, 0.2, 0.9, 0.3]}],
                        "block_type": "text",
                    }
                ],
            }
        ],
    }
    model_json = ModelJson(
        pages=[
            [
                {
                    "type": BlockType.TEXT,
                    "bbox": [0.1, 0.2, 0.9, 0.3],
                    "content": [{"type": "text", "content": "第一行"}],
                }
            ]
        ],
        page_index_map=[1],
        metadata={
            "file_suffix": "pdf",
            "producer": Producer(name="mineru", version="test"),
        },
        extensions={
            "mineru": {"tier": "standard", "parse_mode": "ocr"},
            MINERU_LINE_LAYOUT_EXTENSION: expected_extension,
        },
    )

    middle_json = postprocess_document.model_json_to_middle_json(model_json, llm_aided_config=LLMAidedConfig())

    assert isinstance(middle_json, MiddleJson)
    assert middle_json.extensions[MINERU_LINE_LAYOUT_EXTENSION] == expected_extension
    assert middle_json.pages[0].page_idx == 1
    assert list(middle_json.pages[0].blocks[0].bbox) == [0.1, 0.2, 0.9, 0.3]
    assert all(MINERU_LINE_LAYOUT_PRIVATE_KEY not in block.model_dump() for block in middle_json.pages[0].blocks)
    structured = render_structured_content(middle_json)
    assert structured["extensions"][MINERU_LINE_LAYOUT_EXTENSION] == expected_extension
    assert json.loads(json.dumps(structured, ensure_ascii=False)) == structured


@pytest.mark.parametrize("block_type", [BlockType.TEXT, BlockType.HEADER, BlockType.FOOTER, BlockType.PAGE_NUMBER])
def test_line_layout_keeps_block_bbox_and_content_unchanged(block_type: str) -> None:
    """行详情收集不修改原 block 几何与正文。"""
    block = {"type": block_type, "bbox": [0.1, 0.2, 0.8, 0.4], "content": "原始正文"}
    line = _AnalyzeLine(
        bbox=(10.0, 20.0, 160.0, 40.0),
        spans=[_span(ContentType.TEXT, (10.0, 20.0, 160.0, 40.0), "原始正文")],
    )

    text_content._apply_block_content_and_line_metadata([block], {0: [line]}, (200.0, 100.0))

    assert block["bbox"] == [0.1, 0.2, 0.8, 0.4]
    assert block["content"] == "原始正文"
    assert block[MINERU_LINE_LAYOUT_PRIVATE_KEY]["lines"][0]["text"] == "原始正文"
    assert block[MINERU_LINE_LAYOUT_PRIVATE_KEY]["lines"][0]["bbox"] == [0.05, 0.2, 0.8, 0.4]
