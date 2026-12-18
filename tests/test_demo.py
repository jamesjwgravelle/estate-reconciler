import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class DemoPageTest(unittest.TestCase):
    def test_builds_from_the_demo_matter(self):
        subprocess.run([sys.executable, "make_demo.py"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "index.html"
            subprocess.run([sys.executable, "demo/build_demo.py", "demo/matters.json", "--out", str(out)],
                           cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
            page = out.read_text(encoding="utf-8")
        self.assertNotIn("/*DATA*/", page)
        start = page.index("const DATA = ") + len("const DATA = ")
        data = json.loads(page[start:page.index(";\nconst $ =")].replace("<\\/", "</"))
        m = data["matters"][0]
        self.assertTrue(any(i["risk"] == "red" for i in m["report"]["items"]))
        self.assertEqual(m["score"]["found"], m["score"]["total"])
        # every evidence quote that names a file in the folder points at it
        for i in m["report"]["items"]:
            for e in i["evidence"]:
                if e["doc"] in m["files"]:
                    self.assertEqual(e["path"], e["doc"])


if __name__ == "__main__":
    unittest.main()
