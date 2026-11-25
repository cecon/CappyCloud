"""``artifact_import.py`` (sandbox): aplica o zip de artefatos na árvore do repo.

Sem git; só arquivos. O fluxo com git fica em
``services/sandbox/tests/artifact_import_handler.test.js``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
import zipfile
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "sandbox_artifact_import",
    Path(__file__).resolve().parents[3] / "sandbox" / "artifact_import.py",
)
assert _SPEC and _SPEC.loader
ai = importlib.util.module_from_spec(_SPEC)
sys.modules["sandbox_artifact_import"] = ai
_SPEC.loader.exec_module(ai)

PROTEUS = {
    "rules": [
        {"source": "ARTEFATOS/PROTHEUS", "target": "NFSE/PROTHEUS", "mode": "upsert"},
        {"source": "ARTEFATOS/TSS", "target": "NFSE/TSS", "mode": "upsert"},
        {"source": "ARTEFATOS/TSS", "target": "ABRASF/TSS", "mode": "update_only"},
    ],
    "ignore": ["$tf"],
}


def make_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def write(root: Path, rel: str, data: bytes) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def test_aplica_regras_sem_apagar(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    write(repo, "NFSE/PROTHEUS/a.prw", b"velho")
    write(repo, "NFSE/PROTHEUS/fica.prw", b"fica")
    write(repo, "NFSE/TSS/x.prx", b"igual")
    write(repo, "ABRASF/TSS/x.prx", b"antigo")
    zip_path = make_zip(
        tmp_path / "a.zip",
        {
            "ARTEFATOS/PROTHEUS/a.prw": b"novo",
            "ARTEFATOS/PROTHEUS/sub/b.prw": b"b",
            "ARTEFATOS/TSS/x.prx": b"igual",
            "ARTEFATOS/TSS/y.prx": b"y",
            "ARTEFATOS/TSS/$tf/cache.bin": b"cache",
            "OUTRO/z.txt": b"z",
        },
    )

    result = ai.apply_zip(str(zip_path), str(repo), PROTEUS)

    assert (repo / "NFSE/PROTHEUS/a.prw").read_bytes() == b"novo"
    assert (repo / "NFSE/PROTHEUS/sub/b.prw").read_bytes() == b"b"
    assert (repo / "NFSE/PROTHEUS/fica.prw").read_bytes() == b"fica"
    assert (repo / "NFSE/TSS/y.prx").read_bytes() == b"y"
    # update_only: x.prx existe em ABRASF e é atualizado; y.prx não é criado.
    assert (repo / "ABRASF/TSS/x.prx").read_bytes() == b"igual"
    assert not (repo / "ABRASF/TSS/y.prx").exists()
    assert not any("$tf" in str(p) for p in repo.rglob("*"))
    assert result["written"] == 4
    assert result["unchanged"] == 1
    assert result["skipped_missing"] == 1
    assert result["ignored"] == 1
    assert result["unmapped"] == 1
    assert result["unmapped_sample"] == ["OUTRO/z.txt"]
    assert result["rules"][2] == {"written": 1, "unchanged": 0, "skipped_missing": 1}


def test_respeita_caixa_do_arquivo_existente(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    write(repo, "NFSE/PROTHEUS/Sped/NFSE.PRW", b"velho")
    zip_path = make_zip(tmp_path / "a.zip", {"artefatos/protheus/SPED/nfse.prw": b"novo"})

    result = ai.apply_zip(str(zip_path), str(repo), PROTEUS)

    names = sorted(p.name for p in (repo / "NFSE/PROTHEUS/Sped").iterdir())
    assert names == ["NFSE.PRW"]
    assert (repo / "NFSE/PROTHEUS/Sped/NFSE.PRW").read_bytes() == b"novo"
    assert result["written"] == 1


def test_barra_invertida_vira_pasta(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    zip_path = make_zip(tmp_path / "a.zip", {"ARTEFATOS\\PROTHEUS\\w.prw": b"w"})

    ai.apply_zip(str(zip_path), str(repo), PROTEUS)

    assert (repo / "NFSE/PROTHEUS/w.prw").read_bytes() == b"w"


@pytest.mark.parametrize(
    "name",
    ["ARTEFATOS/PROTHEUS/../../../etc/passwd", "/etc/passwd", "C:/Windows/x", "..\\x"],
)
def test_recusa_zip_slip_sem_escrever_nada(tmp_path: Path, name: str) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    zip_path = make_zip(tmp_path / "a.zip", {"ARTEFATOS/PROTHEUS/ok.prw": b"ok", name: b"mal"})

    with pytest.raises(ai.ArtifactImportError):
        ai.apply_zip(str(zip_path), str(repo), PROTEUS)

    assert list(repo.rglob("*")) == []


def test_recusa_link_simbolico(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    zip_path = tmp_path / "a.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        info = zipfile.ZipInfo("ARTEFATOS/PROTHEUS/link")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")

    with pytest.raises(ai.ArtifactImportError, match="link simbólico"):
        ai.apply_zip(str(zip_path), str(repo), PROTEUS)


def test_limites_de_entradas_e_tamanho(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    zip_path = make_zip(
        tmp_path / "a.zip",
        {"ARTEFATOS/PROTHEUS/a": b"x" * 10, "ARTEFATOS/PROTHEUS/b": b"y" * 10},
    )

    with pytest.raises(ai.ArtifactImportError, match="entradas"):
        ai.apply_zip(str(zip_path), str(repo), {**PROTEUS, "max_entries": 1})
    with pytest.raises(ai.ArtifactImportError, match="limite de tamanho"):
        ai.apply_zip(str(zip_path), str(repo), {**PROTEUS, "max_total_bytes": 19})
    assert (
        ai.apply_zip(str(zip_path), str(repo), {**PROTEUS, "max_total_bytes": 20})["written"] == 2
    )


def test_zip_sem_nada_das_regras_lista_pastas(tmp_path: Path) -> None:
    zip_path = make_zip(tmp_path / "a.zip", {"FONTES/TSS/a.prw": b"a"})

    with pytest.raises(ai.ArtifactImportError, match="FONTES/TSS"):
        ai.apply_zip(str(zip_path), str(tmp_path / "repo"), PROTEUS)


def test_arquivo_que_nao_e_zip(tmp_path: Path) -> None:
    bad = tmp_path / "a.zip"
    bad.write_bytes(b"nao sou zip")

    with pytest.raises(ai.ArtifactImportError, match="zip válido"):
        ai.apply_zip(str(bad), str(tmp_path), PROTEUS)


@pytest.mark.parametrize(
    "rule",
    [
        {"source": "../x", "target": "a"},
        {"source": "x", "target": "/abs"},
        {"source": "x", "target": ".git/hooks"},
        {"source": "", "target": "a"},
        {"source": "x", "target": "a", "mode": "apagar"},
    ],
)
def test_regras_invalidas(rule: dict[str, str]) -> None:
    with pytest.raises(ai.ArtifactImportError):
        ai.parse_rules({"rules": [rule]})


def test_sem_regras() -> None:
    with pytest.raises(ai.ArtifactImportError, match="regras"):
        ai.parse_rules({"rules": []})


@pytest.mark.skipif(os.name == "nt", reason="symlink POSIX")
def test_pasta_link_para_fora_do_repo(tmp_path: Path) -> None:
    outside = tmp_path / "fora"
    outside.mkdir()
    repo = tmp_path / "repo"
    (repo / "NFSE").mkdir(parents=True)
    os.symlink(outside, repo / "NFSE/PROTHEUS")
    zip_path = make_zip(tmp_path / "a.zip", {"ARTEFATOS/PROTHEUS/a.prw": b"a"})

    with pytest.raises(ai.ArtifactImportError, match="fora do repositório"):
        ai.apply_zip(str(zip_path), str(repo), PROTEUS)
    assert list(outside.iterdir()) == []


def test_main_imprime_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps(PROTEUS), encoding="utf-8")
    zip_path = make_zip(tmp_path / "a.zip", {"ARTEFATOS/PROTHEUS/a.prw": b"a"})

    assert ai.main(["x", str(zip_path), str(tmp_path / "repo"), str(rules)]) == 0
    assert json.loads(capsys.readouterr().out)["written"] == 1
    assert ai.main(["x", str(tmp_path / "nada.zip"), str(tmp_path / "repo"), str(rules)]) == 1
    assert "error" in json.loads(capsys.readouterr().out)
    assert ai.main(["x"]) == 2
