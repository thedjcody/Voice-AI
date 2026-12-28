"""Build a small, version-specific update using a verified portable base archive.
Only modified/new program files are included; personal data and removed files are never touched.
"""
import argparse, hashlib, json, re, zipfile
from release_notes import validate_release_notes
from pathlib import Path

root = Path(__file__).resolve().parents[1]
version = re.search(r'^version\s*=\s*"([^"]+)"', (root/'Cargo.toml').read_text(), re.M).group(1)
def version_tuple(s):
    if not re.fullmatch(r'\d+\.\d+\.\d+',s): raise ValueError("Invalid version")
    return tuple(map(int,s.split(".")))
def permitted(s):
    parts=s.split("/")
    return (s=="Voice AI Rust.exe" or len(parts)>1 and parts[0] in ("assets","engine")) and all(p and p not in (".","..") and not any(c in p for c in '\\:<>|?*"') and not p.endswith((" ",".")) for p in parts) and Path(s).suffix.lower() not in (".gguf",".log",".part",".lock")
def hash_path(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def build(base,old_version,out):
    validate_release_notes(root, version)
    assert version_tuple(old_version)<version_tuple(version)
    assert base.name==f"Voice-AI-{old_version}-portable-x64.zip"
    new_files=[root/'Voice AI Rust.exe']
    for d in ('assets','engine'):
        new_files.extend(sorted(p for p in (root/d).rglob("*") if p.is_file()))
    with zipfile.ZipFile(base) as old:
        old_names={}
        for info in old.infolist():
            if info.is_dir():continue
            assert info.filename.startswith("Voice AI/")
            rel=info.filename[len("Voice AI/"):]
            assert permitted(rel) and rel.lower() not in old_names
            old_names[rel.lower()]=info
        changes=[]
        manifest={"format":1,"from":old_version,"to":version,"files":[]}
        for p in new_files:
            assert not p.is_symlink() and p.resolve().is_relative_to(root)
            rel=p.relative_to(root).as_posix()
            if not permitted(rel):raise ValueError(rel)
            h=hash_path(p)
            prior=old_names.get(rel.lower())
            before=None
            if prior:
                assert prior.filename=="Voice AI/"+rel
                with old.open(prior) as f:before=hashlib.file_digest(f,"sha256").hexdigest()
            if before!=h:
                changes.append((p,rel))
                manifest["files"].append({"path":rel,"before":before,"sha256":h,"size":p.stat().st_size})
        assert any(e["path"]=="Voice AI Rust.exe" for e in manifest["files"]), "Version executable not changed"
    out.parent.mkdir(parents=True,exist_ok=True)
    assert out.name==f"Voice-AI-{version}-update-from-{old_version}-x64.zip"
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        z.writestr("manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2))
        for file,rel in changes:z.write(file,"files/"+rel)
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None and len(z.namelist())==len(changes)+1
        for item in manifest["files"]:
            with z.open("files/"+item["path"]) as f:assert hashlib.file_digest(f,"sha256").hexdigest()==item["sha256"]
    print(out,len(changes),"changed files",out.stat().st_size,"bytes",hash_path(out))
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base",type=Path,required=True)
    ap.add_argument("--from-version",required=True)
    ap.add_argument("--output",type=Path)
    a=ap.parse_args()
    build(a.base,a.from_version,a.output or root/'dist'/f"Voice-AI-{version}-update-from-{a.from_version}-x64.zip")
