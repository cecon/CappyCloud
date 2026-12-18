#!/usr/bin/env python3
"""webread <url> — lê uma página web como texto, para o agente do sandbox.

Muitos sites devolvem 403 para quem não se identifica como navegador, e é
assim que o WebFetch do agente se apresenta. Aqui a página é pedida como
navegador, os redirecionamentos são seguidos e o HTML vira texto.

A central de atendimento da TOTVS (Zendesk atrás do Cloudflare) barra até
navegador quando a conexão vem de um servidor Linux. Por isso artigos de
central Zendesk (``/hc/<idioma>/articles/<id>``) vêm da API pública, que não
é barrada e traz o título e o corpo sem o resto da página.

Artigo que a central removeu ou republicou com outro id (comum em links
antigos de buscadores) volta 404 na API e 403 na página. Nesse caso o webread
procura na própria central pelo assunto do link e lista os artigos atuais.

Uso: webread <url> [--max-chars N]   (padrão 40000)
     webread --search "texto" [--site https://centraldeatendimento.totvs.com]
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit

# Tupla nomeada: o ruff (alvo py314) tiraria os parênteses de um except com
# vários tipos, e o sandbox roda Python 3.11, que não aceita essa sintaxe.
_NOT_ZENDESK_ERRORS = (urllib.error.URLError, KeyError, ValueError)

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0 Safari/537.36"
)
ZENDESK_ARTICLE = re.compile(
    r"^/hc/([a-z]{2}(?:-[a-z]{2})?)/articles/(\d+)(?:-([^/?#]+))?", re.IGNORECASE
)
DEFAULT_SITE = "https://centraldeatendimento.totvs.com"
SEARCH_RESULTS = 5
BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "table"}
SKIP_TAGS = {"script", "style", "noscript", "svg", "head", "nav", "footer"}


class _TextParser(HTMLParser):
    """HTML → texto simples: quebra linha em blocos, ignora script/estilo/menus."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP_TAGS:
            self._skip += 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "li" and not self._skip:
            self.parts.append("- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _TextParser()
    parser.feed(markup)
    text = html.unescape("".join(parser.parts))
    text = re.sub(r"[ \t\r\f\v\xa0]+", " ", text)  # &nbsp; vira espaço comum
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _get(url: str) -> tuple[str, str]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.geturl(), response.read().decode(charset, errors="replace")


def zendesk_api_url(url: str) -> str | None:
    parts = urlsplit(url)
    match = ZENDESK_ARTICLE.match(parts.path)
    if not match:
        return None
    return f"{parts.scheme}://{parts.netloc}/api/v2/help_center/{match.group(1).lower()}/articles/{match.group(2)}.json"


class ArticleGoneError(Exception):
    """O artigo Zendesk não existe mais (removido ou republicado com outro id)."""


def zendesk_search(site: str, query: str, locale: str = "pt-br") -> str:
    """Busca artigos atuais na central Zendesk pela API pública."""
    parts = urlsplit(site if "://" in site else f"https://{site}")
    api = (
        f"{parts.scheme}://{parts.netloc}/api/v2/help_center/articles/search.json"
        f"?query={quote(query)}&locale={locale}&per_page={SEARCH_RESULTS}"
    )
    _, body = _get(api)
    results = json.loads(body).get("results", [])[:SEARCH_RESULTS]
    if not results:
        return f'Nenhum artigo encontrado para "{query}" em {parts.netloc}.'
    lines = [f'Artigos em {parts.netloc} para "{query}":']
    lines += [f"- {item['title']}\n  {item['html_url']}" for item in results]
    lines.append("Leia o que tratar do assunto com: webread <url>")
    return "\n".join(lines)


def _gone_article_message(url: str) -> str:
    parts = urlsplit(url)
    match = ZENDESK_ARTICLE.match(parts.path)
    assert match
    article_id, slug = match.group(2), match.group(3)
    header = (
        f"Aviso: o artigo {article_id} não existe mais em {parts.netloc} "
        "(removido ou republicado com outro id)."
    )
    if not slug:
        raise ArticleGoneError(
            f"{header} O link não traz o assunto; procure pelo título com "
            f'webread --search "<título>" --site {parts.scheme}://{parts.netloc}'
        )
    query = re.sub(r"[-_]+", " ", urllib.parse.unquote(slug)).strip()
    site = f"{parts.scheme}://{parts.netloc}"
    return f"{header}\n\n{zendesk_search(site, query, match.group(1).lower())}"


def read(url: str) -> str:
    api = zendesk_api_url(url)
    if api:
        try:
            _, body = _get(api)
            article = json.loads(body)["article"]
            body_text = html_to_text(article["body"])
            return f"# {article['title']}\nFonte: {article['html_url']}\n\n{body_text}"
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return _gone_article_message(url)
        except _NOT_ZENDESK_ERRORS:
            pass  # não é Zendesk de verdade (ou a API caiu): lê a página normal
    final_url, body = _get(url)
    text = body if body.lstrip().startswith(("{", "[")) else html_to_text(body)
    return f"Fonte: {final_url}\n\n{text}"


def main(argv: list[str]) -> int:
    if not argv or argv[0] in {"-h", "--help"}:
        print(__doc__)
        return 0 if argv else 2
    max_chars = 40_000
    if "--max-chars" in argv:
        index = argv.index("--max-chars")
        max_chars = int(argv[index + 1])
        argv = argv[:index] + argv[index + 2 :]
    try:
        if argv[0] == "--search":
            site = DEFAULT_SITE
            if "--site" in argv:
                index = argv.index("--site")
                site = argv[index + 1]
                argv = argv[:index] + argv[index + 2 :]
            text = zendesk_search(site, " ".join(argv[1:]))
        else:
            text = read(argv[0])
    except ArticleGoneError as exc:
        print(f"webread: {exc}", file=sys.stderr)
        return 1
    except urllib.error.HTTPError as exc:
        print(f"webread: HTTP {exc.code} em {argv[0]}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"webread: falha ao acessar {argv[0]}: {exc}", file=sys.stderr)
        return 1
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n\n[… cortado em {max_chars} caracteres; use --max-chars]"
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
