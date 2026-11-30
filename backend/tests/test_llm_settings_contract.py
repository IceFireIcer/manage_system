from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LLM_SETTINGS = REPO_ROOT / "frontend" / "src" / "views" / "LlmSettings.vue"


def _function_body(source: str, name: str) -> str:
    marker = f"async function {name}("
    start = source.index(marker)
    end = source.index("\n}\n", start)
    return source[start:end]


def test_create_provider_calls_create_api() -> None:
    body = _function_body(LLM_SETTINGS.read_text(encoding="utf-8"), "submitProvider")

    assert "await api.post('/llm/providers', payload)" in body


def test_create_prompt_calls_create_api_and_refreshes() -> None:
    body = _function_body(LLM_SETTINGS.read_text(encoding="utf-8"), "submitPrompt")

    assert "await api.post('/llm/prompts', {" in body
    assert "promptDialog.visible = false" in body
    assert "await loadAll()" in body


def test_delete_provider_refreshes_list() -> None:
    body = _function_body(LLM_SETTINGS.read_text(encoding="utf-8"), "deleteProvider")

    assert "await loadAll()" in body


def test_save_binding_refreshes_list() -> None:
    body = _function_body(LLM_SETTINGS.read_text(encoding="utf-8"), "saveBinding")

    assert "await loadAll()" in body
