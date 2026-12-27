import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
title_pattern = re.compile(r"chapter\{([^\}]+)\}")
chapter_pattern = re.compile(
    r"chapter\}\{\\numberline \{([^\}]+)\}[^\}]+\}\{([0-9]+)\}"
)
page_count_pattern = re.compile(r"Output written on .*\((\d+) pages?,")

_GREEN = "\033[92m"
_RED = "\033[91m"
_CYAN = "\033[96m"
_RESET = "\033[0m"


# Classic braille "dots" spinner: each frame lights up a subset of a 2x3 dot
# grid, giving the rotating look used by npm, yarn, gh, etc.
_SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


def print_progress_bar(current, total, prefix="Building", width=30, spinner_frame=None):
    filled = width if total <= 0 else int(width * current / total)
    bar = "#" * filled + "-" * (width - filled)
    pct = 100 if total <= 0 else int(100 * current / total)
    spinner = f" {spinner_frame}" if spinner_frame else ""
    end = "\n" if current >= total else ""
    # \033[K clears any leftover characters from a previous, longer line
    # (e.g. a spinner frame) before redrawing.
    print(f"\r\033[K{prefix} [{bar}] {current}/{total} ({pct}%){spinner}", end=end, flush=True)


def run_with_spinner(cmd, cwd, log_f, prefix, current, total, width=30, interval=0.1):
    process = subprocess.Popen(cmd, cwd=cwd, stdout=log_f, stderr=subprocess.STDOUT)
    frame = 0
    while process.poll() is None:
        print_progress_bar(
            current, total, prefix=prefix, width=width,
            spinner_frame=_SPINNER_FRAMES[frame % len(_SPINNER_FRAMES)],
        )
        frame += 1
        time.sleep(interval)
    return process.returncode


def print_separator(success, width=60):
    color = _GREEN if success else _RED
    print(f"{color}{'=' * width}{_RESET}")


# Paper sizes allowed in user.cfg, and the ourbook.cls option for each
PAPER_OPTIONS = {"Letter": "letterpaper", "A4": "a4paper"}


def with_paper_size(header, config):
    """Add the paper-size option from user.cfg to the \\documentclass line of a header."""
    paper = config.get("Paper", "Letter")
    if paper not in PAPER_OPTIONS:
        raise SystemExit(f"Error: Paper in Build/user.cfg is {paper!r}; it must be one of "
                         f"{', '.join(PAPER_OPTIONS)}. (Run python3 Build/check_setup.py --fix to choose.)")
    return re.sub(r"\\documentclass\[([^\]]*)\]", lambda m: f"\\documentclass[{m.group(1)},{PAPER_OPTIONS[paper]}]",
                  header, count=1)


def _read(path):
    with open(path, "r") as f:
        return f.read()


def _run_latex(tool, tex_file, extra_args=()):
    cmd = [tool, "-halt-on-error", "-synctex=1", *extra_args, tex_file]
    return subprocess.run(cmd).returncode


def chapter_toc(bookstr):
    toc = {}
    chapter_path = f"Intermediate/workbook-{bookstr}.toc"
    with open(chapter_path) as f:
        for line in f:
            for match in chapter_pattern.finditer(line):
                toc[match.group(1)] = int(match.group(2))
    return toc


def dir_for_id(mod_dir, identifier, langlist):
    # FIXME: should search from favorite to least favorite
    return f"{mod_dir}/{identifier}/{langlist[0]}"

def dir_list_for_book(mod_dir, book_str, langlist):
    mod_dir = Path(mod_dir).resolve()
    modlist_path = mod_dir / f"book_{book_str}.txt"

    if not modlist_path.exists():
        print(f"Error: Chapter file {modlist_path} doesn't exist")
        return [], []

    chapters = modlist_path.read_text(encoding="utf-8").splitlines()

    result_paths = []
    result_ids = []

    for chapter in chapters:
        trimmed = chapter.strip()
        if trimmed and not trimmed.startswith("#"):
            result_ids.append(trimmed)
            result_paths.append(dir_for_id(mod_dir, trimmed, langlist))

    return result_ids, result_paths

def title_for_dir(dir):
    fullpath = f"{dir}/student.tex"
    with open(fullpath) as f:
        for line in f:
            match = title_pattern.search(line)
            if match:
                return match.group(1)
    return "UNKNOWN"


def metadata_for_dir(dir):
    rpath = f"{dir}/digital_resources.json"
    if not os.path.exists(rpath):
        print(f"Error: Digital Resources at {rpath} doesn't exist")
        result = {}
    else:
        with open(rpath, "r") as f:
            data = f.read().strip()
        result = json.loads(data) if len(data) >= 2 else {}
    result["title"] = title_for_dir(dir)
    return result


def gather_data(mod_dir, book_str, config):
    (ids, dirs) = dir_list_for_book(mod_dir, book_str, config["Languages"])
    metadatas = []
    topics = {}
    for i, dir in enumerate(dirs):
        md = metadata_for_dir(dir)
        title = title_for_dir(dir)

        md["book"] = book_str
        md["id"] = ids[i]
        md["title"] = title
        md["chap_num"] = i + 1

        if "files" in md:
            for entry in md["files"]:
                entry["link"] = (
                    f"https://github.com/TheKontinua/sequence/raw/master/Chapters/{ids[i]}/en_US/{entry['path']}"
                )
        metadatas.append(md)

        if "covers" in md:
            for c in md["covers"]:
                cd = c.copy()
                cd["book"] = book_str
                cd["chap_title"] = title
                cd["chap_num"] = i + 1
                cd["chap_id"] = ids[i]
                if cd["id"] in topics:
                    # A dictionary would silently keep only the second one
                    print(f"⚠️  DUPLICATE TOPIC {cd['id']}: origin: {topics[cd['id']]['chap_id']} "
                          f"→ duplicated in: {ids[i]}")
                    continue
                topics[cd["id"]] = cd

    return (metadatas, topics)


def page_count_from_log(log_path):
    matches = page_count_pattern.findall(_read(log_path))
    return int(matches[-1]) if matches else None


def should_build_chapter(tex_path, pdf_path):
    if not os.path.exists(pdf_path):
        return True
    if not os.path.exists(tex_path):
        return True
    return os.path.getmtime(tex_path) > os.path.getmtime(pdf_path)


def build_chapter(chapter_file, chap_dir, config, final_pdf_path, draft=True, date_check=None):
    chap_dir = Path(chap_dir).resolve()
    chapter_file = Path(chapter_file)
    final_pdf_path = Path(final_pdf_path).resolve()

    BUILD_DIR = Path(__file__).resolve().parent
    INTERMEDIATE_DIR = BUILD_DIR / "Intermediate"

    support_dir = BUILD_DIR / "Support"

    INTERMEDIATE_DIR.mkdir(parents=True, exist_ok=True)

    tex_path = chap_dir / chapter_file

    if date_check is not None and not should_build_chapter(tex_path, final_pdf_path):
        print(f"Skipping {final_pdf_path}: PDF up to date with {tex_path}")
        return True

    tool = config["LatexExecutable"]

    output_tex_path = INTERMEDIATE_DIR / "draft.tex"
    output_pdf_path = INTERMEDIATE_DIR / "draft.pdf"

    if output_pdf_path.exists():
        output_pdf_path.unlink()

    texbin = Path("/Library/TeX/texbin")
    if texbin.is_dir() and str(texbin) not in os.environ.get("PATH", ""):
        os.environ["PATH"] = str(texbin) + os.pathsep + os.environ.get("PATH", "")

    with output_tex_path.open("w") as out:
        out.write(with_paper_size(_read(support_dir / "minibookheader.tex"), config))
        out.write(f"\\graphicspath{{{{{chap_dir.as_posix()}/}}}}\n")
        out.write(f"\\input{{{tex_path.as_posix()}}}\n")
        out.write(_read(support_dir / "draftmsg.tex"))
        out.write(_read(support_dir / "bookfooter.tex"))

    cmd = [tool, "--halt-on-error", "--shell-escape", output_tex_path.name]

    chapter_id = chap_dir.parent.name
    log_path = INTERMEDIATE_DIR / f"{chapter_id}.log"
    total_passes = 2 if draft else 1

    with log_path.open("w") as log_f:
        for pass_num in range(1, total_passes + 1):
            rc = run_with_spinner(
                cmd, INTERMEDIATE_DIR, log_f,
                prefix=f"Building {chapter_id}", current=pass_num - 1, total=total_passes,
            )
            if rc != 0:
                output_pdf_path.unlink(missing_ok=True)
                break
            print_progress_bar(pass_num, total_passes, prefix=f"Building {chapter_id}")

    if output_pdf_path.exists():
        shutil.move(output_pdf_path, final_pdf_path)
        page_count = page_count_from_log(log_path)
        page_str = f"{page_count} pages" if page_count is not None else "unknown page count"
        print(f"{_GREEN}{final_pdf_path} {_RESET} built at {_CYAN}{time.strftime('%d %b %Y %H:%M:%S')}{_RESET} ({page_str})")
        print_separator(success=True)
        return True

    print(f"Build of {final_pdf_path} Failed at {time.strftime('%d %b %Y %H:%M:%S')} (see {log_path} for details)")
    print_separator(success=False)
    return False


# Not checking "files" attribute
def urls_in_chapter_meta(chap_meta):
    result = []
    for topic in chap_meta.get("covers", []):
        result.extend(topic.get("references", []))
        result.extend(topic.get("videos", []))
    return result
