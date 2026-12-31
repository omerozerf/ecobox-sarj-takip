"""Ties the page's files to one release: `styles.css` becomes `styles.css?v=<version>`.

GitHub Pages serves every file with `max-age=600` and offers no way to change that. A browser
that saw the page minutes before a release may therefore fetch the new HTML and still use the
old CSS and scripts. With the version in the address (and in the scripts' own imports) a page
only ever loads the files it was released with.
"""

import re
from pathlib import Path

_HTML_REFERENCE = re.compile(r'((?:href|src)="[\w-]+\.(?:css|js))(")')
_JS_IMPORT = re.compile(r"(from '\./[\w-]+\.js)(')")


def stamp(directory: Path, version: str) -> None:
    """Rewrites the built copy in `directory` in place; `site/` itself stays unversioned."""
    for pattern, glob in ((_HTML_REFERENCE, "*.html"), (_JS_IMPORT, "*.js")):
        for path in directory.glob(glob):
            path.write_text(pattern.sub(rf"\g<1>?v={version}\g<2>", path.read_text()))
