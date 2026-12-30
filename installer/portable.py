"""Build and validate the portable Windows archive from distribution files only."""
from pathlib import Path
import tomllib, zipfile
from release_notes import validate_release_notes
root=Path(__file__).resolve().parents[1]
version=tomllib.loads((root/'Cargo.toml').read_text())['package']['version']
validate_release_notes(root, version)
out=root/'dist'/f'Voice-AI-{version}-Version-Portable-x64.zip'
out.parent.mkdir(exist_ok=True)
files=[root/'Voice AI Rust.exe']
for folder in ('engine','assets'):
    files.extend(sorted(p for p in (root/folder).rglob('*') if p.is_file()))
assert (root/'engine/audiocpp_server.exe') in files
assert (root/'assets/languages/en.json') in files
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
    for path in files:
        if not path.resolve().is_relative_to(root) or path.suffix.lower() in ('.gguf','.log','.part','.lock'):
            raise ValueError(path)
        z.write(path,'Voice AI/'+path.relative_to(root).as_posix())
with zipfile.ZipFile(out) as z:
    assert len(z.namelist())==len(files)
    assert z.testzip() is None
print(out,len(files),out.stat().st_size)
