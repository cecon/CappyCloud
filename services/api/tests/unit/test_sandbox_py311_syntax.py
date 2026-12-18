"""Os scripts Python do sandbox rodam no Python 3.11 da imagem, não no 3.14 da API."""

import ast
from pathlib import Path

import pytest

_SANDBOX = Path(__file__).resolve().parents[3] / "sandbox"
_SCRIPTS = sorted(_SANDBOX.glob("*.py"))


def test_sandbox_has_python_scripts() -> None:
    assert any(p.name == "webread.py" for p in _SCRIPTS)


@pytest.mark.parametrize("script", _SCRIPTS, ids=lambda p: p.name)
def test_sandbox_script_parses_on_python_311(script: Path) -> None:
    ast.parse(script.read_text(encoding="utf-8"), filename=str(script), feature_version=(3, 11))


def test_py311_check_rejects_unparenthesized_except() -> None:
    with pytest.raises(SyntaxError):
        ast.parse("try:\n    pass\nexcept A, B:\n    pass\n", feature_version=(3, 11))
