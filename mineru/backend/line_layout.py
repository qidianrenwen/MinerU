# Copyright (c) Opendatalab. All rights reserved.
"""MinerU 行级版面扩展：收集 Analyze 私有行详情并输出到文档 extensions。"""

from __future__ import annotations

from typing import Any

MINERU_LINE_LAYOUT_EXTENSION = "mineru_line_layout"
MINERU_LINE_LAYOUT_PRIVATE_KEY = "_mineru_line_layout"
MINERU_LINE_LAYOUT_SCHEMA = 1


def collect_line_layout_extension(
    pages: list[list[dict[str, Any]]],
    page_index_map: list[int] | None = None,
) -> dict[str, Any] | None:
    """取出并移除各 block 的私有行详情，按真实页号汇总为可序列化扩展字段。

    私有键必须在构造严格 ModelJson 之前清除，避免进入 PageInfo 校验；没有行
    详情时返回 ``None``，保持未产生行数据的文档输出不变。
    """
    output_pages: list[dict[str, Any]] = []
    for page_position, page_blocks in enumerate(pages):
        page_lines: list[dict[str, Any]] = []
        page_size: list[float] | None = None
        for block in page_blocks:
            if not isinstance(block, dict):
                continue
            payload = block.pop(MINERU_LINE_LAYOUT_PRIVATE_KEY, None)
            if not isinstance(payload, dict):
                continue
            if page_size is None:
                raw_page_size = payload.get("page_size")
                if isinstance(raw_page_size, (list, tuple)) and len(raw_page_size) == 2:
                    page_size = [float(raw_page_size[0]), float(raw_page_size[1])]
            lines = payload.get("lines")
            if isinstance(lines, list):
                page_lines.extend(line for line in lines if isinstance(line, dict))
        if page_size is None or not page_lines:
            continue
        resolved_page_idx = (
            page_index_map[page_position]
            if page_index_map and page_position < len(page_index_map)
            else page_position
        )
        output_pages.append(
            {
                "page_idx": resolved_page_idx,
                "page_size": page_size,
                "lines": page_lines,
            }
        )
    if not output_pages:
        return None
    return {
        "schema": MINERU_LINE_LAYOUT_SCHEMA,
        "pages": output_pages,
    }


__all__ = [
    "MINERU_LINE_LAYOUT_EXTENSION",
    "MINERU_LINE_LAYOUT_PRIVATE_KEY",
    "MINERU_LINE_LAYOUT_SCHEMA",
    "collect_line_layout_extension",
]
