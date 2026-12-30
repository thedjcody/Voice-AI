"""Build a legacy version-specific or future cumulative update from verified portable bases.
Only modified/new program files are included; personal data and removed files are never touched.
"""
import argparse, hashlib, json, os, re, stat, tempfile, unicodedata, zipfile
from release_notes import validate_release_notes
from pathlib import Path

root = Path(__file__).resolve().parents[1]
version = re.search(r'^version\s*=\s*"([^"]+)"', (root/'Cargo.toml').read_text(), re.M).group(1)
def version_tuple(s):
    if not re.fullmatch(r'\d+\.\d+\.\d+',s): raise ValueError("Invalid version")
    return tuple(map(int,s.split(".")))
def portable_name(v):
    return f'Voice-AI-{v}-'+('Version-Portable-x64.zip' if version_tuple(v)>=(2,0,7) else 'portable-x64.zip')
def permitted(s):
    parts=s.split("/")
    return (s=="Voice AI Rust.exe" or len(parts)>1 and parts[0] in ("assets","engine")) and all(p and p not in (".","..") and not any(c in p for c in '\\:<>|?*"') and not p.endswith((" ",".")) for p in parts) and Path(s).suffix.lower() not in (".gguf",".log",".part",".lock")
def hash_path(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def build(base,old_version,out):
    validate_release_notes(root, version)
    assert version_tuple(old_version)<version_tuple(version)
    assert base.name==portable_name(old_version)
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

# Cumulative format 2: exact original file identities for all released bases.
# Historical archives may be materialized from the private verified compact inventory;
# outer ZIP hash changes on recompression but every managed file must match inventory.
MIN_FROM = "2.0.6"
MAX_ARCHIVE = 2_000_000_000
MAX_EXTRACT = 8_000_000_000
MAX_MANIFEST = 2_000_000
MAX_FILES = 20_000

def require(condition, message):
    if not condition:
        raise ValueError(message)

def strict_version(value):
    require(isinstance(value,str) and re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)",value),
            f"Invalid version: {value!r}")
    parts=tuple(map(int,value.split(".")))
    require(all(n<=2**64-1 for n in parts),f"Version overflow: {value}")
    return parts

def sha_ok(value):
    return isinstance(value,str) and re.fullmatch(r"[0-9a-f]{64}",value) is not None

def permitted_cumulative(rel):
    if not isinstance(rel,str) or not permitted(rel):
        return False
    reserved={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}
    for part in rel.split("/"):
        if any(unicodedata.category(c)=="Cc" for c in part) or part.split(".")[0].upper() in reserved:
            return False
    return True

def unique_object(pairs):
    data={}
    for key,value in pairs:
        require(key not in data,f"Duplicate JSON key: {key}")
        data[key]=value
    return data

def load_exact_inventories(inventory_dir,target):
    require(inventory_dir.is_dir(),"Missing trusted official base inventory directory")
    target_v=strict_version(target)
    require(target_v>strict_version(MIN_FROM),f"Cumulative updates begin after {MIN_FROM}")
    inventories={}
    for path in inventory_dir.glob("*.json"):
        if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)",path.stem):
            continue
        v=strict_version(path.stem)
        if not strict_version(MIN_FROM)<=v<target_v:
            continue
        data=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=unique_object)
        require(data.get("format")==1 and data.get("version")==path.stem and sha_ok(data.get("official_portable_sha256")),
                f"Invalid verified inventory: {path.name}")
        files=data.get("files")
        require(isinstance(files,dict) and "Voice AI Rust.exe" in files and len(files)<MAX_FILES,
                f"Invalid managed file inventory: {path.name}")
        seen=set()
        for rel,meta in files.items():
            require(permitted_cumulative(rel) and rel.casefold() not in seen,
                    f"Unsafe or duplicate inventory path: {rel}")
            seen.add(rel.casefold())
            require(isinstance(meta,dict) and sha_ok(meta.get("sha256")) and
                    type(meta.get("size")) is int and 0<=meta["size"]<=MAX_EXTRACT,
                    f"Invalid verified file metadata: {rel}")
        inventories[path.stem]=data
    require(MIN_FROM in inventories,f"Missing official inventory for minimum supported base {MIN_FROM}")
    return dict(sorted(inventories.items(),key=lambda item:strict_version(item[0])))

def archive_inventory(base):
    result={}
    seen=set()
    total=0
    with zipfile.ZipFile(base) as archive:
        for info in archive.infolist():
            require(info.orig_filename==info.filename,"Archive filename contains NUL")
            mode=(info.external_attr>>16)&0xffff
            require(not stat.S_ISLNK(mode) and not (info.external_attr&0x400),
                    f"Linked archive entry: {info.filename}")
            require(info.filename.startswith("Voice AI/"),f"Unexpected archive root: {info.filename}")
            rel=info.filename[len("Voice AI/"):]
            if info.is_dir():
                # The portable usually has no explicit directories; validate safe ones.
                parts=rel.rstrip("/")
                require(not parts or permitted_cumulative(parts+"/placeholder"),
                        f"Unsafe archive directory: {info.filename}")
                continue
            require(stat.S_IFMT(mode) in (0,stat.S_IFREG),f"Special archive file: {info.filename}")
            require(permitted_cumulative(rel) and rel.casefold() not in seen,f"Unsafe or duplicate archive path: {rel}")
            seen.add(rel.casefold())
            total+=info.file_size
            require(total<=MAX_EXTRACT and len(seen)<MAX_FILES,"Portable inventory is too large")
            with archive.open(info) as f:
                digest=hashlib.file_digest(f,"sha256").hexdigest()
            result[rel]={"sha256":digest,"size":info.file_size}
    require("Voice AI Rust.exe" in result,"Portable does not contain the application executable")
    return result

def verify_cumulative_bases(inventories, supplied_bases, materialized_versions):
    paths={}
    for base_version,base in supplied_bases:
        strict_version(base_version)
        require(base_version not in paths,f"Duplicate base version: {base_version}")
        require(base_version in inventories,f"Unknown or unsupported base: {base_version}")
        base=Path(base)
        require(base.name==portable_name(base_version) and base.is_file(),
                f"Missing or wrongly named portable base: {base}")
        paths[base_version]=base
    require(set(paths)==set(inventories),
            f"Must supply every eligible official base; missing: {sorted(set(inventories)-set(paths))}")
    materialized_versions=set(materialized_versions)
    require(materialized_versions<=set(paths),"Unknown materialized base version")
    for v,base in paths.items():
        data=inventories[v]
        if v not in materialized_versions:
            require(hash_path(base)==data["official_portable_sha256"],
                    f"Official portable outer SHA-256 mismatch: {v}; do not reconstruct or substitute an unofficial base")
        require(archive_inventory(base)==data["files"],
                f"Portable bytes do not exactly match official per-file inventory: {v}")

def linked_path(path):
    return path.is_symlink() or (hasattr(path,"is_junction") and path.is_junction())

def target_managed_files(project_root):
    project_root=project_root.resolve()
    exe=project_root/"Voice AI Rust.exe"
    require(exe.is_file() and not linked_path(exe),"Missing or linked application executable")
    files=[exe]
    for folder in ("assets","engine"):
        directory=project_root/folder
        require(directory.is_dir() and not linked_path(directory),f"Missing or linked {folder} directory")
        for p in sorted(directory.rglob("*")):
            require(not linked_path(p) and p.resolve().is_relative_to(project_root),
                    f"Linked or escaped managed path: {p}")
            if p.is_file():
                files.append(p)
    result={}
    seen=set()
    for file in files:
        rel=file.relative_to(project_root).as_posix()
        require(permitted_cumulative(rel) and rel.casefold() not in seen,
                f"Unsafe or duplicate target path: {rel}")
        seen.add(rel.casefold())
        result[rel]=(file,hash_path(file),file.stat().st_size)
    return result

def build_cumulative(project_root,target,inventory_dir,supplied_bases,materialized_versions,out):
    """Generate one future cumulative package; only exact verified base identities accepted."""
    project_root=Path(project_root)
    target_v=strict_version(target)
    require(target_v>strict_version(MIN_FROM),f"No cumulative package before a version after {MIN_FROM}")
    validate_release_notes(project_root,target)
    inventories=load_exact_inventories(Path(inventory_dir),target)
    verify_cumulative_bases(inventories,supplied_bases,materialized_versions)
    target_files=target_managed_files(project_root)
    basenames={v:{rel.casefold():rel for rel in data["files"]} for v,data in inventories.items()}
    manifest={"format":2,"min_from":MIN_FROM,"to":target,"files":[]}
    changes=[]
    for rel,(file,sha,size) in target_files.items():
        before={}
        for v,data in inventories.items():
            old=basenames[v].get(rel.casefold())
            require(old is None or old==rel,f"Case-only rename needs explicit migration: {v}: {old} -> {rel}")
            before[v]=data["files"][old]["sha256"] if old is not None else None
        if any(old!=sha for old in before.values()) or rel=="Voice AI Rust.exe":
            changes.append((file,rel))
            manifest["files"].append({"path":rel,"size":size,"sha256":sha,"before":before})
    require(any(e["path"]=="Voice AI Rust.exe" and all(h!=e["sha256"] for h in e["before"].values()) for e in manifest["files"]),
            "Target executable must differ from every official older version")
    require(0<len(changes)<MAX_FILES,"Too many changed files")
    require(sum(e["size"] for e in manifest["files"])<=MAX_EXTRACT,"Cumulative uncompressed payload exceeds updater limit")
    encoded=json.dumps(manifest,ensure_ascii=False,separators=(",",":")).encode("utf-8")
    require(len(encoded)<=MAX_MANIFEST,"Cumulative manifest exceeds updater limit; do not truncate base history")
    out=Path(out)
    require(out.name==f"Voice-AI-Update-to-{target}-x64.zip","Unexpected cumulative asset name")
    require(not out.exists(),f"Refusing to overwrite existing package: {out}")
    out.parent.mkdir(parents=True,exist_ok=True)
    fd,temporary=tempfile.mkstemp(prefix=out.name+".",suffix=".partial",dir=out.parent)
    os.close(fd); temporary=Path(temporary)
    try:
        with zipfile.ZipFile(temporary,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            archive.writestr("manifest.json",encoded)
            for file,rel in changes:
                archive.write(file,"files/"+rel)
        require(0<temporary.stat().st_size<=MAX_ARCHIVE,"Cumulative ZIP exceeds updater download limit")
        with zipfile.ZipFile(temporary) as archive:
            require(archive.testzip() is None and len(archive.infolist())==len(changes)+1,"Invalid cumulative package")
            require(archive.read("manifest.json")==encoded,"Cumulative manifest verification failed")
            for e in manifest["files"]:
                entry=archive.getinfo("files/"+e["path"])
                require(entry.file_size==e["size"],f"Target file changed during packaging: {e['path']}")
                with archive.open(entry) as f:
                    require(hashlib.file_digest(f,"sha256").hexdigest()==e["sha256"],f"Target hash mismatch: {e['path']}")
        # Exclusive hard-link publishes the verified local bytes without replacing an old package.
        os.link(temporary,out)
    finally:
        temporary.unlink(missing_ok=True)
    print(out,len(changes),"changed files",len(inventories),"official bases",out.stat().st_size,"bytes",hash_path(out))
    return manifest

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base",type=Path)
    ap.add_argument("--from-version")
    ap.add_argument("--cumulative",action="store_true",help="Build format 2 for releases after 2.0.6")
    ap.add_argument("--inventory-dir",type=Path,help="Trusted compact official per-file inventory directory")
    ap.add_argument("--cumulative-base",nargs=2,action="append",metavar=("VERSION","ARCHIVE"),default=[],
                    help="Repeat for every eligible official base version")
    ap.add_argument("--materialized-base",action="append",default=[],metavar="VERSION",
                    help="Allow recompressed outer ZIP ONLY when every file matches the trusted official inventory")
    ap.add_argument("--output",type=Path)
    a=ap.parse_args()
    if a.cumulative:
        if a.base or a.from_version or not a.inventory_dir or not a.cumulative_base:
            ap.error("Use --cumulative with --inventory-dir and repeated --cumulative-base VERSION ARCHIVE")
        build_cumulative(root,version,a.inventory_dir,a.cumulative_base,a.materialized_base,
                         a.output or root/'dist'/f"Voice-AI-Update-to-{version}-x64.zip")
    else:
        if not a.base or not a.from_version or a.inventory_dir or a.cumulative_base or a.materialized_base:
            ap.error("Legacy mode requires --from-version VERSION --base ARCHIVE")
        build(a.base,a.from_version,a.output or root/'dist'/f"Voice-AI-{version}-update-from-{a.from_version}-x64.zip")
