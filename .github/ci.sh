#!/usr/bin/env bash
# プロジェクトの CI 契約。.github/workflows/ci.yml が実行する入口。
#
# このリポジトリでは、検証を専用のワークフローに分けている。
# ここでは検証を重複して実行しない。
#   - Python(ruff / mypy / pytest): .github/workflows/ci-python.yml
#   - ドキュメント:                 .github/workflows/validate-docs.yml
#   - Mermaid 図:                   .github/workflows/validate-mermaid.yml
#
# 検証を追加・変更するときは、上記のワークフローを編集する。
# ここへ検証を移す場合は、ci-python.yml との二重実行にならないようにする。
set -euo pipefail

echo "Project CI contract: checks run in dedicated workflows (ci-python.yml, validate-docs.yml, validate-mermaid.yml)."
