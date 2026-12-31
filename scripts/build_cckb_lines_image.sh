#!/usr/bin/env bash
# 构建带行级 bbox + 行级文本扩展的 MinerU 镜像；不部署、不重启运行中的服务。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE_IMAGE="${BASE_IMAGE:-mineru-ocr:4.4.6}"
TARGET_IMAGE="${TARGET_IMAGE:-mineru-ocr:4.4.6-lines}"

docker build \
  --build-arg "BASE_IMAGE=${BASE_IMAGE}" \
  -f "${REPO_ROOT}/docker/Dockerfile.cckb-lines" \
  -t "${TARGET_IMAGE}" \
  "${REPO_ROOT}"

cat <<EOF
已构建 ${TARGET_IMAGE}（基于 ${BASE_IMAGE}）。
未重启/替换任何运行中的容器；维护窗口再按部署流程替换 mineru-api 容器。

烟雾测试：
  docker run --rm --network none --entrypoint python ${TARGET_IMAGE} -c \\
    "from mineru.backend.line_layout import MINERU_LINE_LAYOUT_EXTENSION, collect_line_layout_extension; \\
     assert MINERU_LINE_LAYOUT_EXTENSION == 'mineru_line_layout'; \\
     assert collect_line_layout_extension([]) is None; print('cckb line layout patch ready')"

仓库测试：
  python -m pytest -q tests/unittest/test_pdf_line_layout_extension.py \\
    tests/unittest/test_pdf_analyze_block_content.py \\
    tests/unittest/test_docvortex_protocol.py \\
    tests/unittest/test_structured_content_render.py
EOF
