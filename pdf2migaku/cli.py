"""CLI: pdf2migaku book.pdf --language fr --mode textbook --format html --debug"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="pdf2migaku",
        description="Convert text or scanned PDFs into structured Migaku Reader HTML.",
    )
    ap.add_argument("pdf", help="input PDF path")
    ap.add_argument("--language", "-l", default="fr", help="main language (fr, en, de, ...)")
    ap.add_argument("--mode", choices=["auto", "textbook", "text"], default="auto",
                    help="textbook = force scanned/OCR pipeline; auto = detect (default)")
    ap.add_argument("--format", "-f", choices=["html", "epub", "both"], default="html")
    ap.add_argument("--out", "-o", default=None, help="output directory (default: <name>-migaku)")
    ap.add_argument("--debug", action="store_true", help="write per-page OCR/layout JSON + renders")
    ap.add_argument("--include-page-images", action="store_true",
                    help="embed collapsed original-page images for OCR verification")
    ap.add_argument("--keep-decorative", action="store_true",
                    help="keep small decorative images (default: omit when safe)")
    args = ap.parse_args(argv)

    pdf = Path(args.pdf).expanduser()
    if not pdf.exists():
        ap.error(f"file not found: {pdf}")
    out_dir = Path(args.out) if args.out else pdf.with_name(pdf.stem + "-migaku")

    from .pipeline import convert  # deferred: heavy imports

    results = convert(
        pdf,
        out_dir,
        language=args.language,
        mode=args.mode,
        debug=args.debug,
        include_page_images=args.include_page_images,
        keep_decorative=args.keep_decorative,
        fmt=args.format,
    )
    for kind, path in results.items():
        print(f"✓ {kind}: {path}")
    if args.debug:
        print(f"  debug: {out_dir / 'debug'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
