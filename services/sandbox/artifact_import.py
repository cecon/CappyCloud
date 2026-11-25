#!/usr/bin/env python3
"""Aplica um zip de artefatos numa árvore de repositório, seguindo regras de mapeamento.

Uso (chamado por ``artifact_import_handler.js``)::

    python3 artifact_import.py <zip> <pasta-destino> <regras.json>

Imprime um JSON com o resumo. Nunca apaga arquivo do destino.

Regras (``regras.json``)::

    {
      "rules": [
        {"source": "ARTEFATOS/PROTHEUS", "target": "NFSEXMLENV_IA_LIMPO/PROTHEUS",
         "mode": "upsert"},
        {"source": "ARTEFATOS/TSS", "target": "ABRASF_IA_LIMPO/TSS", "mode": "update_only"}
      ],
      "ignore": ["$tf"],
      "max_total_bytes": 2147483648,
      "max_entries": 100000
    }

- ``upsert``: sobrescreve os que existem e adiciona os novos.
- ``update_only``: só sobrescreve os que já existem no destino.

Nomes são comparados sem diferenciar maiúsculas (os fontes vêm do Windows): se o
destino já tem ``Foo.PRW``, o ``foo.prw`` do zip sobrescreve ``Foo.PRW`` em vez de
criar um irmão. Entradas com ``..``, caminho absoluto, letra de drive ou link
simbólico abortam a importação inteira.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import zipfile
from dataclasses import dataclass, field
from typing import IO, Any

MODES = ("upsert", "update_only")
DEFAULT_MAX_TOTAL = 2 * 1024**3
DEFAULT_MAX_ENTRIES = 100_000
SAMPLE = 20
CHUNK = 1024 * 1024
_DRIVE = re.compile(r"^[A-Za-z]:")


class ArtifactImportError(Exception):
    """Erro que a importação devolve ao admin (mensagem em português)."""


@dataclass(frozen=True)
class Rule:
    source: tuple[str, ...]
    target: tuple[str, ...]
    mode: str


@dataclass
class Summary:
    written: int = 0
    unchanged: int = 0
    skipped_missing: int = 0
    ignored: int = 0
    unmapped: int = 0
    unmapped_sample: list[str] = field(default_factory=list)
    rules: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "written": self.written,
            "unchanged": self.unchanged,
            "skipped_missing": self.skipped_missing,
            "ignored": self.ignored,
            "unmapped": self.unmapped,
            "unmapped_sample": self.unmapped_sample,
            "rules": self.rules,
        }


def split_path(raw: str, *, what: str) -> tuple[str, ...]:
    """Normaliza ``a\\b/c`` em ``("a", "b", "c")``; recusa caminhos perigosos."""
    name = str(raw or "").replace("\\", "/")
    if name.startswith("/") or _DRIVE.match(name):
        raise ArtifactImportError(f"{what} com caminho absoluto: {raw}")
    parts = tuple(p for p in name.split("/") if p not in ("", "."))
    if any(p == ".." for p in parts):
        raise ArtifactImportError(f"{what} com '..': {raw}")
    if any("\0" in p for p in parts):
        raise ArtifactImportError(f"{what} com caractere inválido: {raw}")
    return parts


def parse_rules(config: dict[str, Any]) -> tuple[list[Rule], set[str]]:
    rules: list[Rule] = []
    for item in config.get("rules") or []:
        mode = str(item.get("mode") or "upsert")
        if mode not in MODES:
            raise ArtifactImportError(f"modo desconhecido: {mode}")
        source = split_path(item.get("source", ""), what="origem da regra")
        target = split_path(item.get("target", ""), what="destino da regra")
        if not source or not target:
            raise ArtifactImportError("toda regra precisa de origem e destino")
        if target[0].lower() == ".git":
            raise ArtifactImportError("destino não pode ser a pasta .git")
        rules.append(Rule(source, target, mode))
    if not rules:
        raise ArtifactImportError("o repositório não tem regras de importação")
    ignore = {str(p).lower() for p in config.get("ignore") or [] if str(p).strip()}
    return rules, ignore


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def _starts_with(parts: tuple[str, ...], prefix: tuple[str, ...]) -> bool:
    if len(parts) <= len(prefix):
        return False
    return all(a.lower() == b.lower() for a, b in zip(parts, prefix, strict=False))


class CaseMap:
    """Encontra o nome real (com a caixa do disco) de cada parte do caminho."""

    def __init__(self, root: str) -> None:
        self.root = os.path.realpath(root)
        self._cache: dict[str, dict[str, str]] = {}

    def _names(self, directory: str) -> dict[str, str]:
        if directory not in self._cache:
            try:
                entries = os.listdir(directory)
            except FileNotFoundError:
                entries = []
            self._cache[directory] = {name.lower(): name for name in sorted(entries)}
        return self._cache[directory]

    def resolve(self, parts: tuple[str, ...]) -> tuple[str, bool]:
        """Devolve (caminho absoluto, já existia como arquivo)."""
        current = self.root
        for index, part in enumerate(parts):
            existing = self._names(current).get(part.lower())
            name = existing or part
            nxt = os.path.join(current, name)
            if existing is None:
                rest = os.path.join(nxt, *parts[index + 1 :]) if index + 1 < len(parts) else nxt
                return rest, False
            current = nxt
        return current, os.path.isfile(current)

    def created(self, path: str) -> None:
        """Registra pastas/arquivo novos para as próximas buscas."""
        rel = os.path.relpath(path, self.root)
        current = self.root
        for part in rel.split(os.sep):
            names = self._names(current)
            names.setdefault(part.lower(), part)
            current = os.path.join(current, names[part.lower()])


def _assert_inside(root: str, path: str) -> None:
    real = os.path.realpath(os.path.dirname(path))
    if real != root and not real.startswith(root + os.sep):
        raise ArtifactImportError(f"destino fora do repositório: {path}")


def _same_content(path: str, source: IO[bytes], size: int) -> bool:
    if os.path.getsize(path) != size:
        return False
    with open(path, "rb") as current:
        while True:
            a = source.read(CHUNK)
            b = current.read(CHUNK)
            if a != b:
                return False
            if not a:
                return True


def _copy(zf: zipfile.ZipFile, info: zipfile.ZipInfo, path: str, budget: list[int]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.cappy-import-tmp"
    with zf.open(info) as source, open(tmp, "wb") as out:
        while chunk := source.read(CHUNK):
            budget[0] -= len(chunk)
            if budget[0] < 0:
                out.close()
                os.unlink(tmp)
                raise ArtifactImportError("o zip descompactado passa do limite de tamanho")
            out.write(chunk)
    os.replace(tmp, path)


def apply_zip(zip_path: str, root: str, config: dict[str, Any]) -> dict[str, Any]:
    """Aplica o zip em ``root`` (a árvore do repositório) e devolve o resumo."""
    rules, ignore = parse_rules(config)
    max_total = int(config.get("max_total_bytes") or DEFAULT_MAX_TOTAL)
    max_entries = int(config.get("max_entries") or DEFAULT_MAX_ENTRIES)
    summary = Summary(rules=[{"written": 0, "unchanged": 0, "skipped_missing": 0} for _ in rules])
    budget = [max_total]
    cases = CaseMap(root)
    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArtifactImportError(f"arquivo não é um zip válido: {exc}") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise ArtifactImportError(f"o zip tem {len(infos)} entradas (limite {max_entries})")
        # Valida tudo antes de escrever qualquer arquivo.
        entries = []
        for info in infos:
            parts = split_path(info.filename, what="entrada do zip")
            if _is_symlink(info):
                raise ArtifactImportError(f"o zip tem link simbólico: {info.filename}")
            if info.is_dir() or not parts:
                continue
            entries.append((info, parts))
        if sum(info.file_size for info, _ in entries) > max_total:
            raise ArtifactImportError("o zip descompactado passa do limite de tamanho")
        for info, parts in entries:
            if any(p.lower() in ignore for p in parts):
                summary.ignored += 1
                continue
            matched = False
            for index, rule in enumerate(rules):
                if not _starts_with(parts, rule.source):
                    continue
                matched = True
                stats = summary.rules[index]
                dest, exists = cases.resolve(rule.target + parts[len(rule.source) :])
                _assert_inside(cases.root, dest)
                if not exists and rule.mode == "update_only":
                    stats["skipped_missing"] += 1
                    summary.skipped_missing += 1
                    continue
                if exists:
                    with zf.open(info) as source:
                        if _same_content(dest, source, info.file_size):
                            stats["unchanged"] += 1
                            summary.unchanged += 1
                            continue
                _copy(zf, info, dest, budget)
                if not exists:
                    cases.created(dest)
                stats["written"] += 1
                summary.written += 1
            if not matched:
                summary.unmapped += 1
                if len(summary.unmapped_sample) < SAMPLE:
                    summary.unmapped_sample.append("/".join(parts))
    if summary.written + summary.unchanged + summary.skipped_missing == 0:
        tops = sorted({"/".join(p[:2]) for _, p in entries})[:SAMPLE]
        raise ArtifactImportError(
            "nenhum arquivo do zip bate com as regras do repositório; pastas no zip: "
            + ", ".join(tops)
        )
    return summary.as_dict()


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(json.dumps({"error": "uso: artifact_import.py <zip> <destino> <regras.json>"}))
        return 2
    _, zip_path, root, rules_path = argv
    try:
        with open(rules_path, encoding="utf-8") as fh:
            config = json.load(fh)
        result = apply_zip(zip_path, root, config)
    except ArtifactImportError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
