"""Release a portable skill and bind the bundled runtime files. No secrets or caches."""
import argparse,hashlib,json,zipfile
from pathlib import Path

def package(root,destination=None):
    root=Path(root).resolve();runtime=root/'runtime'
    files={str(p.relative_to(runtime)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(runtime.rglob('*'))
           if p.is_file() and p.name!='manifest.json' and '__pycache__' not in p.parts and '.internal' not in p.parts}
    manifest={'version':1,'runtime':'standalone-v1','files':files}
    (runtime/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    destination=Path(destination or root.with_suffix('.zip'))
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        for p in sorted(root.rglob('*')):
            if not p.is_file() or any(k in p.parts for k in ('__pycache__','.DS_Store','.venv','.git','node_modules','.internal')):continue
            if p==runtime/'manifest.json':continue
            archive.write(p,root.name+'/'+str(p.relative_to(root)))
        archive.writestr(root.name+'/runtime/manifest.json',json.dumps(manifest,indent=2)+'\n')
    return destination

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--out');args=parser.parse_args()
    print(package(Path(__file__).resolve().parents[1],args.out))
