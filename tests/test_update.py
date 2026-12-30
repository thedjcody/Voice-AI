"""Synthetic-only tests of legacy and cumulative ZIP generation. No releases or user files."""
import hashlib
import json
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"installer"))
import update


class UpdatePackageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="voice-ai-synthetic-update-")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.project=self.root/"project"
        self.inventory=self.root/"inventory"
        self.inventory.mkdir()
        self.target="2.0.8"
        self.files={
            "Voice AI Rust.exe":b"target exe",
            "assets/languages/en.json":b"new translation",
            "assets/new.json":b"new asset",
            "engine/common.dll":b"unchanged",
            "assets/release-notes.json":json.dumps({"version":self.target,"notes":{"en":["Fix"]}}).encode(),
        }
        for path,content in self.files.items():
            f=self.project/path
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(content)
        (self.project/"data").mkdir()
        (self.project/"data/settings.json").write_bytes(b"personal settings must never enter archive")
        self.first={
            "Voice AI Rust.exe":b"old 206",
            "assets/languages/en.json":b"old translation",
            "assets/release-notes.json":b"old release",
            "engine/common.dll":b"unchanged",
            "engine/retired.dll":b"do not delete",
        }
        self.second={
            "Voice AI Rust.exe":b"old 207",
            "assets/languages/en.json":b"new translation",
            "assets/release-notes.json":b"newer release",
            "assets/new.json":b"new asset",
            "engine/common.dll":b"unchanged",
        }
        self.bases=[("2.0.6",self.make_base("2.0.6",self.first)),
                    ("2.0.7",self.make_base("2.0.7",self.second))]
        self.out=self.root/"out"/f"Voice-AI-Update-to-{self.target}-x64.zip"

    def make_base(self,version,files):
        base=self.root/f"Voice-AI-{version}-portable-x64.zip"
        with zipfile.ZipFile(base,"w") as z:
            for name,data in files.items():
                z.writestr("Voice AI/"+name,data)
        data={"format":1,"version":version,"official_portable_sha256":update.hash_path(base),
              "files":{name:{"sha256":hashlib.sha256(data).hexdigest(),"size":len(data)} for name,data in files.items()}}
        (self.inventory/f"{version}.json").write_text(json.dumps(data),encoding="utf-8")
        return base

    def build(self,bases=None,materialized=()):
        return update.build_cumulative(self.project,self.target,self.inventory,
                    self.bases if bases is None else bases,materialized,self.out)

    def test_union_of_changed_paths_and_per_base_hashes(self):
        manifest=self.build()
        self.assertEqual((manifest["format"],manifest["min_from"],manifest["to"]),(2,"2.0.6","2.0.8"))
        items={e["path"]:e for e in manifest["files"]}
        self.assertEqual(set(items),set(self.files)-{"engine/common.dll"})
        self.assertNotIn("engine/retired.dll",items)
        self.assertNotIn("data/settings.json",items)
        for entry in items.values():
            self.assertEqual(set(entry["before"]),{"2.0.6","2.0.7"})
        new=items["assets/new.json"]
        self.assertIsNone(new["before"]["2.0.6"])
        self.assertEqual(new["before"]["2.0.7"],new["sha256"])
        self.assertEqual(items["assets/languages/en.json"]["before"]["2.0.7"],
                         items["assets/languages/en.json"]["sha256"])
        with zipfile.ZipFile(self.out) as z:
            self.assertEqual(set(z.namelist()),{"manifest.json",*("files/"+p for p in items)})
            self.assertEqual(json.loads(z.read("manifest.json")),manifest)
            for rel in items:
                self.assertEqual(z.read("files/"+rel),self.files[rel])
        self.assertTrue(self.out.is_file())
        with self.assertRaisesRegex(ValueError,"overwrite"):
            self.build()

    def test_reject_omitted_base(self):
        with self.assertRaisesRegex(ValueError,"every eligible"):
            self.build(self.bases[:1])
        self.assertFalse(self.out.exists())

    def test_reject_duplicate_and_unknown_base(self):
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            self.build(self.bases+[self.bases[0]])
        with self.assertRaisesRegex(ValueError,"Unknown or unsupported"):
            self.build(self.bases+[("2.0.5",self.bases[0][1])])

    def test_reject_unverified_or_modified_base(self):
        with zipfile.ZipFile(self.bases[0][1],"a") as z:
            z.comment=b"outer ZIP is changed"
        with self.assertRaisesRegex(ValueError,"outer SHA-256 mismatch"):
            self.build()
        # An explicitly materialized archive can use the identical verified file inventory.
        self.assertEqual(self.build(materialized=("2.0.6",))["format"],2)
        with zipfile.ZipFile(self.bases[1][1],"w") as z:
            for name,data in self.second.items():
                z.writestr("Voice AI/"+name,data if name!="Voice AI Rust.exe" else b"modified")
        with self.assertRaisesRegex(ValueError,"does not exactly match|do not exactly match"):
            self.build(materialized=("2.0.6","2.0.7"))

    def test_reject_unsafe_archive_entries(self):
        for name,mode in [("Voice AI/assets/../data/secret.txt",0),
                          ("Voice AI/assets/NUL.txt",0),("Voice AI/assets/a.gguf",0),
                          ("Voice AI/assets/link.txt",stat.S_IFLNK|0o777)]:
            fixture=self.root/"unsafe.zip"
            with zipfile.ZipFile(fixture,"w") as z:
                z.writestr("Voice AI/Voice AI Rust.exe",b"exe")
                info=zipfile.ZipInfo(name)
                info.external_attr=mode<<16;z.writestr(info,b"bad")
            with self.assertRaises(ValueError):
                update.archive_inventory(fixture)

    def test_case_insensitive_duplicate_archive(self):
        f=self.root/"duplicate.zip"
        with zipfile.ZipFile(f,"w") as z:
            z.writestr("Voice AI/Voice AI Rust.exe",b"exe")
            z.writestr("Voice AI/assets/Foo.json",b"one")
            z.writestr("Voice AI/assets/foo.json",b"two")
        with self.assertRaisesRegex(ValueError,"duplicate"):
            update.archive_inventory(f)

    def test_strict_version_and_floor(self):
        for invalid in ("02.0.6","2.00.6","2.0.06","2.0.6-preview","2.0.６","2.0.6/../"):
            with self.assertRaises(ValueError):update.strict_version(invalid)
        with self.assertRaisesRegex(ValueError,"begin"):
            update.load_exact_inventories(self.inventory,"2.0.6")

    def test_legacy_bridge_format1_unchanged(self):
        out=self.root/"out"/"Voice-AI-2.0.8-update-from-2.0.5-x64.zip"
        old=self.make_base("2.0.5",self.first)
        with patch.object(update,"root",self.project),patch.object(update,"version",self.target):
            update.build(old,"2.0.5",out)
        with zipfile.ZipFile(out) as z:
            m=json.loads(z.read("manifest.json"))
            self.assertEqual((m["format"],m["from"],m["to"]),(1,"2.0.5","2.0.8"))
            self.assertIsInstance(m["files"][0]["before"],str)


if __name__=="__main__":
    unittest.main()
