"""Build the website: docs/*.md -> site/docs/*.html, tools/index.src.html -> site/index.html.

    pip install -e '.[docs]'
    python tools/build_site.py

The docs stay in one source (docs/*.md). The generated HTML is checked in because GitHub Pages serves site/ as-is.
All links are relative, so the site works from file:// and from a sub-path.
"""
import hashlib
import html
import re
import sys
from pathlib import Path

import markdown
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name, guess_lexer

ROOT = Path(__file__).resolve().parent.parent
DOCS, SITE = ROOT / 'docs', ROOT / 'site'
#: Changes with the stylesheet, so browsers never pair a new page with a cached old style.css.
CSSV = hashlib.sha1((SITE / 'assets' / 'style.css').read_bytes()).hexdigest()[:8]

# Replace this in ONE place once the repository exists.
REPO = 'https://github.com/noblecloud/Borosilicate'

PAGES = [  # (file, nav title)
	('getting-started', 'Getting started'),
	('styles', 'Styles'),
	('edges', 'Edges'),
	('widgets', 'Widgets'),
	('window', 'Glass windows'),
	('controls', 'Controls'),
	('effects', 'Effects, QML and styles'),
	('merging', 'Merging'),
	('performance', 'Performance'),
	('tools', 'Tools'),
	('glass-merge', 'Research: how macOS merges glass'),
	('acknowledgments', 'Acknowledgments'),
]

FOOTER = '''<footer class="foot">
<div class="wrap">
<p>Named after borosilicate, the tough glass of lab beakers and old casserole dishes. Generic for Pyrex — Py included.</p>
<p>GPL-3.0-or-later licence. <a href="{up}index.html#features">Features</a> &middot; <a href="{up}docs/getting-started.html">Docs</a> &middot;
<a href="{repo}">GitHub</a></p>
<p class="small">Copyright (C) 2026 noblecloud. Borosilicate is an independent project and is not affiliated with, endorsed by or sponsored by Apple Inc. or Corning Inc.; all trademarks belong to their owners.</p>
</div>
</footer>'''

HEAD = '''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="Refractive glass panes for Qt (PySide6): Snell refraction, dispersion, frost and pane merging. GPU shader or CPU.">
<link rel="stylesheet" href="{up}assets/style.css?v={cssv}">
</head>
<body>
<header class="top"><div class="wrap">
<a class="brand" href="{up}index.html">Borosilicate</a>
<nav><a href="{up}index.html#features">Features</a><a href="{up}index.html#examples">Examples</a><a href="{up}docs/getting-started.html">Docs</a>
<a href="{repo}">GitHub</a></nav>
</div></header>
'''


def codeblock(m):
	lang, code = m.group(1), html.unescape(m.group(2))
	try:
		lexer = get_lexer_by_name(lang or 'text')
	except Exception:
		lexer = get_lexer_by_name('text')
	body = highlight(code, lexer, HtmlFormatter(nowrap=True))
	return f'<pre class="hl"><code>{body}</code></pre>'


def highlight_blocks(doc: str) -> str:
	return re.sub(r'<pre><code(?: class="language-([\w+-]*)")?>(.*?)</code></pre>', codeblock, doc, flags=re.S)


def fix_links(doc: str) -> str:
	def one(m):
		url = m.group(1)
		if re.match(r'^(https?:|#|mailto:)', url):
			return m.group(0)
		path, _, frag = url.partition('#')
		if path.endswith('.md') and '/' not in path:
			url = path[:-3] + '.html' + ('#' + frag if frag else '')
		elif path.startswith('../'):
			url = f'{REPO}/blob/main/{path[3:]}'
		return f'href="{url}"'
	return re.sub(r'href="([^"]*)"', one, doc)


def doc_page(stem: str, title: str) -> str:
	src = (DOCS / f'{stem}.md').read_text(encoding='utf-8')
	body = markdown.markdown(src, extensions=['fenced_code', 'tables', 'toc', 'sane_lists'], extension_configs={'toc': {'permalink': False}})
	body = fix_links(highlight_blocks(body))
	side = '\n'.join(f'<a href="{s}.html"{" class=cur" if s == stem else ""}>{t}</a>' for s, t in PAGES)
	h1 = re.search(r'<h1[^>]*>(.*?)</h1>', body, re.S)
	page_title = html.unescape(re.sub('<[^>]+>', '', h1.group(1))) if h1 else title
	out = HEAD.format(title=f'{page_title} - Borosilicate', up='../', repo=REPO, cssv=CSSV)
	out += f'<div class="wrap docs"><aside class="side"><p class="side-h">Documentation</p>\n{side}</aside>\n<main class="prose">\n{body}\n</main></div>\n'
	out += FOOTER.format(up='../', repo=REPO) + '\n</body>\n</html>\n'
	return out


def index_page() -> str:
	src = (ROOT / 'tools' / 'index.src.html').read_text(encoding='utf-8')
	src = re.sub(r'<pre><code class="language-(\w+)">(.*?)</code></pre>', codeblock, src, flags=re.S)
	src = src.replace('{{HEAD}}', HEAD.format(title='Borosilicate: refractive glass panes for Qt', up='', repo=REPO, cssv=CSSV))
	src = src.replace('{{FOOTER}}', FOOTER.format(up='', repo=REPO)).replace('{{REPO}}', REPO)
	return src


def main():
	(SITE / 'docs').mkdir(parents=True, exist_ok=True)
	for stem, title in PAGES:
		(SITE / 'docs' / f'{stem}.html').write_text(doc_page(stem, title), encoding='utf-8')
	(SITE / 'index.html').write_text(index_page(), encoding='utf-8')
	(SITE / '.nojekyll').write_text('')
	print('built', len(PAGES) + 1, 'pages')


if __name__ == '__main__':
	sys.exit(main())
