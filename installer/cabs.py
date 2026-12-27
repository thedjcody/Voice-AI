import msilib as m,sys,os,concurrent.futures,hashlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]
os.chdir(root)
cache=root/'data/cabs'
cache.mkdir(exist_ok=True,parents=True)
def cabinet(group):
 files=sorted(p for p in Path('engine').rglob('*') if p.is_file() and (p.parts[1] if p.parts[1] in ('cuda','hip') else 'base')==group)
 items=[(group[0].upper()+str(i).zfill(6),p) for i,p in enumerate(files)]
 return items
def create(group):
 items=cabinet(group)
 dst=cache/(group+'.cab')
 sig=hashlib.sha256(str([(str(p),p.stat().st_size,p.stat().st_mtime_ns) for _,p in items]).encode()).hexdigest()
 stamp=dst.with_suffix('.txt')
 if not dst.exists() or not stamp.exists() or stamp.read_text()!=sig:
  m.FCICreate(str(dst),[(str(p.resolve()),k) for k,p in items])
  stamp.write_text(sig)
 print(group,dst.stat().st_size,flush=True)
if __name__=='__main__':
 with concurrent.futures.ProcessPoolExecutor(3) as ex:list(ex.map(create,['base','cuda','hip']))
