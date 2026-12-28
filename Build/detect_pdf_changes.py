"""Select PDF builds and removals relative to the last deployed commit."""

import argparse
import os
from pathlib import Path
import re
import subprocess

BOOK_RE = re.compile(r"^Chapters/book_(0[1-9]|[12][0-9]|3[0-6])\.txt$")
CHAPTER_RE = re.compile(r"^Chapters/([^/]+)/")
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def git(*args, check=True):
    return subprocess.run(["git", *args], check=check, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def chapter_ids(text):
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def get_lists(base=None):
    result = {}
    for number in range(1, 37):
        book = f"book_{number:02}"
        path = f"Chapters/{book}.txt"
        if base:
            text = git("show", f"{base}:{path}", check=False).decode("utf-8")
        else:
            text = Path(path).read_text(encoding="utf-8") if Path(path).exists() else ""
        result[book] = chapter_ids(text)
    return result


def select_changes(files, old_books, new_books, exists, available_chapters=None):
    chapters, workbooks, resources = set(), set(), set()
    changed_chapters = set()
    old_ids = {chapter for ids in old_books.values() for chapter in ids}
    new_ids = {chapter for ids in new_books.values() for chapter in ids}
    all_chapters = new_ids if available_chapters is None else new_ids | available_chapters
    deleted = old_ids - new_ids
    digital_changed = False
    for path in files:
        book_match = BOOK_RE.fullmatch(path)
        if book_match:
            book = f"book_{book_match.group(1)}"
            workbooks.add(book)
            chapters.update(new_books[book])
            resources.update(new_books[book])
            continue
        if path.startswith("Build/Support/"):
            name = Path(path).name
            if name == "bookheader.tex":
                workbooks.update(new_books)
            elif name in {"minibookheader.tex", "draftmsg.tex"}:
                chapters.update(all_chapters)
            elif Path(path).suffix.lower() in {".tex", ".sty", ".cls", ".clo"}:
                chapters.update(all_chapters)
                workbooks.update(new_books)
            continue
        match = CHAPTER_RE.match(path)
        if not match:
            continue
        chapter = match.group(1)
        if path.endswith("/digital_resources.json"):
            digital_changed = True
            resources.add(chapter)
        elif path == f"Chapters/{chapter}/en_US/student.tex" and not exists(path):
            # Also retire standalone chapters that were not in a book list.
            deleted.add(chapter)
        elif exists(f"Chapters/{chapter}/en_US/student.tex"):
            chapters.add(chapter)
            changed_chapters.add(chapter)
            resources.add(chapter)
    # Changes to a chapter affect every workbook that contains it.
    for book, ids in new_books.items():
        if changed_chapters.intersection(ids):
            workbooks.add(book)
    chapters = {c for c in chapters - deleted if exists(f"Chapters/{c}/en_US/student.tex")}
    resources.difference_update(deleted)
    for chapter in chapters | resources | deleted:
        if not SAFE_ID.fullmatch(chapter):
            raise ValueError(f"Unsafe chapter ID: {chapter!r}")
    return chapters, workbooks, resources, deleted, digital_changed


def emit_multiline(out, name, values):
    out.write(f"{name}<<EOF\n")
    out.writelines(f"{value}\n" for value in sorted(values))
    out.write("EOF\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="")
    parser.add_argument("--head", required=True)
    args = parser.parse_args()
    if args.base and set(args.base) != {"0"}:
        files = git("diff", "--no-renames", "--name-only", "-z", args.base, args.head).decode().split("\0")
        old_books = get_lists(args.base)
    else:
        files = git("ls-tree", "-r", "--name-only", "-z", args.head).decode().split("\0")
        old_books = {}
    new_books = get_lists()
    tracked = git("ls-tree", "-r", "--name-only", "-z", args.head, "--", "Chapters").decode().split("\0")
    available = {parts[1] for path in tracked if len(parts := path.split("/")) == 4
                 and parts[0] == "Chapters" and parts[2:] == ["en_US", "student.tex"]}
    chapters, workbooks, resources, deleted, digital = select_changes(
        files, old_books, new_books, lambda p: Path(p).is_file(), available)

    print(f"PDF chapters ({len(chapters)}): {', '.join(sorted(chapters))}")
    print(f"Workbooks ({len(workbooks)}): {', '.join(sorted(workbooks))}")
    print(f"Removed chapters ({len(deleted)}): {', '.join(sorted(deleted))}")
    print(f"Resource chapters ({len(resources)}): {', '.join(sorted(resources))}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for name, values in (("chapters", chapters), ("workbooks", workbooks), ("resources", resources), ("deleted", deleted)):
            emit_multiline(out, name, values)
        out.write(f"chapter_count={len(chapters)}\nworkbook_count={len(workbooks)}\n")
        out.write(f"has_changes={str(bool(chapters or workbooks)).lower()}\n")
        out.write(f"has_deletions={str(bool(deleted)).lower()}\n")
        out.write(f"digital_resources_changed={str(digital).lower()}\n")


if __name__ == "__main__":
    main()
