"""A person approves (or rejects) a drafted template:  python approve.py format_1a2b3c4d --by YourName

Plain-English logic. One wrong template repeats its mistake on every similar document, so a draft can never accept a
record on its own. This command shows the draft, tries it on documents of that format and asks. To correct a draft, edit
its JSON file in config/templates/ and run the command again.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Callable, List, Optional

from nebula import templates as tpl
from nebula.extraction.extractor import extract_words
from nebula.pipeline import read_document
from nebula.store import Store
from nebula.validation import validate_card

SAMPLES_TO_TRY = 3
MINIMUM_SAMPLES = 2


def try_template(template: tpl.Template, paths: List[Path], reader: Callable = read_document, show: Callable = print) -> bool:
    """Show what the template reads on each sample. False if some labelled field failed on every one of them."""
    ever_good = set()
    for path in paths:
        reading = reader(path)
        card = validate_card(extract_words(reading["tesseract"], reading["rapidocr"], reading["dark_blobs"], template.spec()))
        show(f"\n--- {Path(path).name} ---")
        for key, check in card.fields.items():
            show(f"  {key:28} {str(check.value):40} {check.status}")
        for issue in card.issues:
            show(f"  RULE FAILED {issue.rule}: {issue.message}")
        show(f"  table rows read: {card.row_count}")
        good = {key for key, check in card.fields.items() if check.status not in ("invalid", "missing")}
        ever_good |= good | ({"courses"} if card.row_count else set())
    never = [name for name in (*tpl.LABELLED_FIELDS, "courses") if name not in ever_good]
    if never:
        show(f"\nNever read correctly on any sample: {', '.join(never)}")
    return not never


def main(argv: Optional[List[str]] = None, ask: Callable = input, reader: Callable = read_document) -> int:
    parser = argparse.ArgumentParser(description="Approve or reject a drafted template.")
    parser.add_argument("template_id", nargs="?", help="leave out to list the drafts")
    parser.add_argument("--by", help="your name; required to approve")
    parser.add_argument("--try", dest="samples", nargs="+", type=Path, help="documents of this format to try it on")
    parser.add_argument("--reject", action="store_true")
    parser.add_argument("--db", type=Path, default=Path("nebula.db"))
    parser.add_argument("--templates", type=Path, default=tpl.TEMPLATES_DIR)
    args = parser.parse_args(argv)
    registry = tpl.Registry(args.templates)
    if not args.template_id:
        drafts = [t.template_id for t in registry.all() if t.status == tpl.DRAFT]
        print("\n".join(drafts) or "no drafts are waiting")
        return 0
    try:
        template = registry.get(args.template_id)
    except KeyError:
        print(f"no template called {args.template_id}")
        return 1
    if template.status != tpl.DRAFT:
        print(f"{template.template_id} is {template.status}, not DRAFT")
        return 1
    store = Store(args.db)
    if args.reject:
        template.status, template.attempts = tpl.REJECTED, tpl.MAX_ATTEMPTS
        template.problems = ["rejected by a person"]
        registry.save(template)
        store.close()
        print("rejected")
        return 0
    if not args.by:
        print("say who is approving: --by YourName")
        return 1
    print(json.dumps({k: v for k, v in asdict(template).items() if k != "fingerprint"}, indent=2))
    paths = args.samples or [Path(p) for p in store.awaiting(template.template_id) if Path(p).exists()][:SAMPLES_TO_TRY]
    if len(paths) < MINIMUM_SAMPLES:
        print(f"need at least {MINIMUM_SAMPLES} documents of this format; add some with --try file1 file2")
        return 1
    if not try_template(template, paths, reader):
        print("not approved: fix the template file and try again, or use --reject")
        return 1
    if ask("\nAre the values above correct? Type yes to approve: ").strip().lower() != "yes":
        print("left as DRAFT")
        return 1
    template.status, template.approved_by = tpl.ACTIVE, args.by
    registry.save(template)
    print(f"approved. {store.requeue_needing_template()} files queued again: run the batch once more on the same folder.")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
