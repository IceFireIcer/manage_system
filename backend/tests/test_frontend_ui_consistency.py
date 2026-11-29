import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_placeholder_pages_use_shared_empty_state() -> None:
    for relative in (
        "frontend/src/views/Classes.vue",
        "frontend/src/views/SettingsPlaceholder.vue",
    ):
        content = (REPO_ROOT / relative).read_text(encoding="utf-8")
        assert "import EmptyState" in content
        assert "<el-empty" not in content


def test_table_empty_placeholder_has_uniform_min_height() -> None:
    content = (REPO_ROOT / "frontend" / "src" / "styles" / "theme.css").read_text(
        encoding="utf-8"
    )

    assert re.search(
        r"\.el-table__empty-block\s*\{[^}]*min-height:\s*160px;", content, re.S
    )
    assert ".el-table__empty-text" in content
