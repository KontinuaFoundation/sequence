import argparse
import datetime
import json
import os
import signal
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from bs4 import BeautifulSoup

import util


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Check links in chapter digital resources and write/update "
            "Resources-<locale>/Links.json."
        )
    )
    parser.add_argument(
        "days",
        nargs="?",
        type=int,
        default=90,
        help=(
            "Only refetch URLs not confirmed in the last N days. "
            "Use 0 to refetch everything."
        ),
    )
    parser.add_argument(
        "--chapters-file",
        type=str,
        default="",
        help="Optional file containing chapter IDs (one per line) for incremental checking.",
    )
    parser.add_argument(
        "--max-seconds", type=int, default=0,
        help="Stop fetching after this many seconds (0 means no time limit).",
    )
    return parser.parse_args()


def load_changed_chapters(path):
    chapter_ids = []
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            chapter = raw.strip()
            if chapter and not chapter.startswith("#"):
                chapter_ids.append(chapter)
    # Preserve order while de-duplicating.
    return list(dict.fromkeys(chapter_ids))


def chapter_meta_for_id(mod_dir, chapter_id, config):
    chapter_dir = util.dir_for_id(mod_dir, chapter_id, config["Languages"])
    student_tex = f"{chapter_dir}/student.tex"
    if not os.path.exists(student_tex):
        print(f"Skipping {chapter_id}: {student_tex} does not exist")
        return None

    md = util.metadata_for_dir(chapter_dir)
    md["id"] = chapter_id
    md["title"] = util.title_for_dir(chapter_dir)
    return md


def chapter_metas_for_all_books(mod_dir, config, vol_count=36):
    all_chaps = []
    book_nums = [str(x).zfill(2) for x in range(1, vol_count + 1)]
    for book in book_nums:
        book_chaps, _ = util.gather_data(mod_dir, book, config)
        all_chaps.extend(book_chaps)
    return all_chaps


def _is_youtube_video_url(url):
    return "youtu.be/" in url or ("youtube.com/watch" in url and "v=" in url)


def _fetch_youtube_oembed_title(url):
    oembed = (
        "https://www.youtube.com/oembed?url="
        + urllib.parse.quote(url, safe="")
        + "&format=json"
    )
    try:
        with urllib.request.urlopen(urllib.request.Request(oembed), timeout=8) as response:
            return json.loads(response.read(1024 * 1024)).get("title")
    except Exception:
        return None


def fetch_title_for_url(url):
    if _is_youtube_video_url(url):
        title = _fetch_youtube_oembed_title(url)
        if title:
            return title

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; KontinuaResourceIndexer/1.0)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=8) as response:
        if ".pdf" in urllib.parse.urlparse(url).path.lower():
            return os.path.basename(urllib.parse.urlparse(url).path)
        # Titles are in the document head; avoid downloading arbitrary large files.
        data = response.read(1024 * 1024)

    soup = BeautifulSoup(data, "html.parser")
    head = soup.head
    if head is None or head.title is None or head.title.string is None:
        return url
    return head.title.string


class FetchDeadlineExpired(BaseException):
    """Interrupt a stalled network request when the run's budget expires."""


def _deadline_expired(_signum, _frame):
    raise FetchDeadlineExpired()


def main():
    args = parse_args()

    day_count = args.days
    if args.max_seconds < 0:
        raise SystemExit("--max-seconds must be nonnegative")
    deadline = time.monotonic() + args.max_seconds if args.max_seconds else None
    if deadline is not None:
        signal.signal(signal.SIGALRM, _deadline_expired)
    chapters_file = args.chapters_file.strip()
    incremental = bool(chapters_file)

    if not os.path.exists("user.cfg"):
        shutil.copyfile("Support/default.cfg", "user.cfg")

    with open("user.cfg", "r", encoding="utf-8") as config_fd:
        config = json.load(config_fd)

    dirpath = f"Resources-{config['Languages'][0]}"
    os.makedirs(dirpath, exist_ok=True)
    linkpath = f"{dirpath}/Links.json"

    if os.path.exists(linkpath):
        try:
            with open(linkpath, "r", encoding="utf-8") as f:
                old_links = json.load(f)
        except json.JSONDecodeError as e:
            print(f"Warning: Could not parse {linkpath}: {e}")
            print("Starting with empty links dictionary")
            old_links = {}
    else:
        old_links = {}

    now = datetime.datetime.now()
    now_str = now.isoformat(timespec="minutes")

    if day_count > 0:
        fetch_if_after = now - datetime.timedelta(days=day_count)
        print(f"Refetching anything not fetched since {fetch_if_after.date()}")
    else:
        fetch_if_after = None
        print("Refetching everything")

    mod_dir = "../Chapters"
    if incremental:
        chapter_ids = load_changed_chapters(chapters_file)
        print(f"Incremental mode for {len(chapter_ids)} chapter(s): {chapter_ids}")
        all_chaps = []
        for chapter_id in chapter_ids:
            chap_meta = chapter_meta_for_id(mod_dir, chapter_id, config)
            if chap_meta is not None:
                all_chaps.append(chap_meta)
    else:
        print("Reading metadata for all books")
        all_chaps = chapter_metas_for_all_books(mod_dir, config)

    # In incremental mode we preserve existing links and update just what changed.
    # In full mode we rebuild the dictionary from chapter metadata.
    new_links = dict(old_links) if incremental else {}

    broken_links = []
    attempted_urls = set()
    rate_limited_hosts = set()
    deferred = 0
    for chap_meta in all_chaps:
        urls = util.urls_in_chapter_meta(chap_meta)
        if not urls:
            continue

        print(f"Chapter: {chap_meta['id']} ({chap_meta['title']})...")
        for url in urls:
            if url in attempted_urls:
                continue
            attempted_urls.add(url)
            if fetch_if_after is not None and url in old_links:
                link_data = old_links[url]
                cached_title = link_data.get("title", "")
                stale_title = not cached_title or cached_title.strip() == "- YouTube"
                if "date" in link_data and not stale_title:
                    old_fetch = datetime.datetime.fromisoformat(link_data["date"])
                    if old_fetch > fetch_if_after:
                        new_links[url] = link_data
                        print(f"\tSkipping {url}: Cached {link_data['date']}")
                        continue

            # Preserve stale cached data, and make new links available even if
            # the external site is unavailable or the time budget is exhausted.
            if url in old_links:
                new_links[url] = old_links[url]
            else:
                new_links.setdefault(url, {"title": url})

            host = urllib.parse.urlsplit(url).hostname
            if (deadline is not None and time.monotonic() >= deadline) or host in rate_limited_hosts:
                deferred += 1
                continue

            print(f"\tFetching {url}:", end="", flush=True)
            try:
                if deadline is not None:
                    signal.setitimer(signal.ITIMER_REAL, max(0.001, deadline - time.monotonic()))
                title = fetch_title_for_url(url)
            except FetchDeadlineExpired:
                deferred += 1
                print(" time budget exhausted")
                continue
            except urllib.error.HTTPError as e:
                if e.code == 429 and host:
                    rate_limited_hosts.add(host)
                    print(f" rate limited; deferring further requests to {host}")
                else:
                    print(f" HTTP {e.code}")
                    broken_links.append({"chap_id": chap_meta["id"], "url": url, "error": e.code})
                continue
            except Exception as e:
                print(f" failed: {e}")
                continue
            finally:
                if deadline is not None:
                    signal.setitimer(signal.ITIMER_REAL, 0)

            # A URL used as a fallback is not a verified title: retry it later.
            if title == url:
                print("(no title found)")
            else:
                new_links[url] = {"title": title, "date": now_str}
                print(f'"{title}"')

    if deferred:
        print(f"Deferred {deferred} link(s) due to the time budget or rate limiting.")

    with open(linkpath, "w", encoding="utf-8") as f:
        json.dump(new_links, f, indent=2)

    print(f"Done. Saved in {linkpath}")

    if broken_links:
        print("Broken links:")
        for link in broken_links:
            print(f"{link['chap_id']}, Error {link['error']}, {link['url']}")


if __name__ == "__main__":
    main()
