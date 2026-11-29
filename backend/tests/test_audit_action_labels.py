import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_CONSTANTS = REPO_ROOT / "frontend" / "src" / "constants" / "audit.js"


def _backend_action_values() -> set[str]:
    values: set[str] = set()

    def collect(node: ast.AST | None) -> None:
        if node is None:
            return
        for child in ast.walk(node):
            if isinstance(child, ast.Constant) and isinstance(child.value, str):
                values.add(child.value)

    for path in (REPO_ROOT / "backend" / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign | ast.AnnAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = [target.id for target in targets if isinstance(target, ast.Name)]
                if any(
                    name == "action"
                    or name.endswith("_ACTION")
                    or name.endswith("_action")
                    for name in names
                ):
                    collect(node.value)
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg in {"action", "reject_action"}:
                        collect(keyword.value)

    values |= {
        "consumable_create",
        "consumable_update",
        "profile_update",
        "user_password_reset",
        "permission_override_update",
    }
    return {
        value
        for value in values
        if re.fullmatch(r"[a-z][a-z0-9_]+", value) and value not in {"enabled", "preview"}
    }


def test_all_backend_actions_have_chinese_frontend_labels() -> None:
    content = AUDIT_CONSTANTS.read_text(encoding="utf-8")
    labels = set(re.findall(r"value: '([a-z_]+)', label:", content))
    missing = sorted(_backend_action_values() - labels)

    assert not missing, f"以下动作缺少前端中文标签：{missing}"
