import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from detect_pdf_changes import select_changes
from deploy_site_files import stage


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.old = {"book_01": ["alpha", "beta"], "book_02": ["gamma"]}
        self.new = {key: list(ids) for key, ids in self.old.items()}
        self.existing = {f"Chapters/{chapter}/en_US/student.tex" for chapter in ("alpha", "beta", "gamma")}

    def select(self, *paths):
        return select_changes(paths, self.old, self.new, self.existing.__contains__)

    def test_tex_selects_chapter_and_containing_workbook(self):
        self.assertEqual(self.select("Chapters/alpha/en_US/student.tex"),
                         ({"alpha"}, {"book_01"}, {"alpha"}, set(), False))

    def test_metadata_only_updates_resources(self):
        self.assertEqual(self.select("Chapters/alpha/en_US/digital_resources.json"),
                         (set(), set(), {"alpha"}, set(), True))

    def test_book_edit_rebuilds_all_current_chapters_and_deletes_removed(self):
        self.new["book_01"] = ["alpha"]
        self.assertEqual(self.select("Chapters/book_01.txt"),
                         ({"alpha"}, {"book_01"}, {"alpha"}, {"beta"}, False))

    def test_removed_chapter_is_not_rebuilt_even_if_its_source_changed(self):
        self.new["book_01"] = ["alpha"]
        chapters, books, resources, deleted, _ = self.select(
            "Chapters/book_01.txt", "Chapters/beta/en_US/student.tex")
        self.assertEqual(chapters, {"alpha"})
        self.assertEqual(books, {"book_01"})
        self.assertEqual(resources, {"alpha"})
        self.assertEqual(deleted, {"beta"})

    def test_move_does_not_delete_chapter(self):
        self.new["book_01"] = ["alpha"]
        self.new["book_02"] = ["beta", "gamma"]
        chapters, books, _, deleted, _ = self.select("Chapters/book_01.txt", "Chapters/book_02.txt")
        self.assertEqual(chapters, {"alpha", "beta", "gamma"})
        self.assertEqual(books, {"book_01", "book_02"})
        self.assertFalse(deleted)

    def test_shared_and_specific_headers(self):
        self.assertEqual(self.select("Build/Support/ourbook.cls")[:2],
                         ({"alpha", "beta", "gamma"}, {"book_01", "book_02"}))
        self.assertEqual(self.select("Build/Support/bookheader.tex")[:2],
                         (set(), {"book_01", "book_02"}))
        self.assertEqual(self.select("Build/Support/minibookheader.tex")[:2],
                         ({"alpha", "beta", "gamma"}, set()))
        self.assertEqual(self.select("Build/Support/README.md")[:2], (set(), set()))

    def test_deleted_chapter_source_is_removed(self):
        self.existing.remove("Chapters/alpha/en_US/student.tex")
        self.assertEqual(self.select("Chapters/alpha/en_US/student.tex")[3], {"alpha"})

    def test_unlisted_chapter_change_builds_its_pdf(self):
        self.existing.add("Chapters/standalone/en_US/student.tex")
        self.assertEqual(self.select("Chapters/standalone/en_US/student.tex"),
                         ({"standalone"}, set(), {"standalone"}, set(), False))

    def test_shared_class_also_builds_available_unlisted_chapter(self):
        self.existing.add("Chapters/standalone/en_US/student.tex")
        result = select_changes(["Build/Support/ourbook.cls"], self.old, self.new,
                                self.existing.__contains__, {"standalone"})
        self.assertEqual(result[0], {"alpha", "beta", "gamma", "standalone"})
        self.assertEqual(result[1], {"book_01", "book_02"})

    def test_deleted_unlisted_chapter_source_is_removed(self):
        self.assertEqual(self.select("Chapters/standalone/en_US/student.tex")[3], {"standalone"})

    def test_unsafe_chapter_id_is_rejected(self):
        self.old["book_01"].append("../bad")
        with self.assertRaises(ValueError):
            self.select("Chapters/book_01.txt")


    def test_detector_reads_committed_baseline_and_reports_retired_pdf(self):
        detector = Path(__file__).resolve().parents[1] / "detect_pdf_changes.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.com")
            git("config", "commit.gpgsign", "false")
            (root / "Chapters").mkdir()
            for number in range(1, 37):
                (root / "Chapters" / f"book_{number:02}.txt").write_text("alpha\nbeta\n" if number == 1 else "")
            for chapter in ("alpha", "beta"):
                path = root / "Chapters" / chapter / "en_US"
                path.mkdir(parents=True)
                (path / "student.tex").write_text("example")
            git("add", ".")
            git("commit", "-qm", "baseline")
            base = git("rev-parse", "HEAD")
            (root / "Chapters/book_01.txt").write_text("alpha\n")
            git("add", ".")
            git("commit", "-qm", "remove chapter from book")
            head = git("rev-parse", "HEAD")
            output = root / "outputs"
            subprocess.run([sys.executable, str(detector), "--base", base, "--head", head],
                           cwd=root, env=dict(os.environ, GITHUB_OUTPUT=str(output)),
                           check=True, capture_output=True, text=True)
            result = output.read_text()
            self.assertIn("chapters<<EOF\nalpha\nEOF", result)
            self.assertIn("workbooks<<EOF\nbook_01\nEOF", result)
            self.assertIn("deleted<<EOF\nbeta\nEOF", result)



class WebsiteStagingTests(unittest.TestCase):
    def test_removes_only_retired_pdf_and_overlays_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, dest = root / "staging", root / "public"
            source.mkdir()
            dest.mkdir()
            (source / "alpha.pdf").write_text("new")
            (source / "workbooks.json").write_text("{}")
            (dest / "alpha.pdf").write_text("old")
            (dest / "beta.pdf").write_text("remove")
            (dest / "unrelated.pdf").write_text("keep")
            stage(source, dest, ["beta"])
            self.assertEqual((dest / "alpha.pdf").read_text(), "new")
            self.assertFalse((dest / "beta.pdf").exists())
            self.assertEqual((dest / "unrelated.pdf").read_text(), "keep")

    def test_rejects_unsafe_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "source").mkdir()
            with self.assertRaises(ValueError):
                stage(root / "source", root / "public", ["../other"])


if __name__ == "__main__":
    unittest.main()
