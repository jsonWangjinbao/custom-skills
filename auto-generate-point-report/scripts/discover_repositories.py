"""在明确代码根目录内发现候选，仅输出线索；不自动认定线上实现。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from output_layout import internal_file
import shutil
import subprocess
from contracts import version

SKIP={'.git','node_modules','dist','build','vendor','.next','.ai-point-report','.venv','venv','.codex','tests','__tests__','examples','docs','coverage'}
EXT={'.ts','.tsx','.js','.jsx','.vue','.py','.java','.kt','.swift','.cs','.go','.rs'}


def roots_to_repos(roots, explicit, max_depth=3, limit=200):
    found={str(Path(x).expanduser().resolve()) for x in explicit};truncated=False;depth_limited=False
    home=Path.home().expanduser().resolve()
    if any(Path(x)==Path(Path(x).anchor) or Path(x)==home for x in found):
        raise ValueError('显式仓库必须是代码项目，不接受磁盘根目录或整个用户目录')
    for raw in roots:
        root=Path(raw).expanduser().resolve()
        if root==Path(root.anchor) or root==home:
            raise ValueError('请提供代码根目录，不扫描磁盘根目录或整个用户目录')
        if not root.is_dir():continue
        for directory,dirs,files in os.walk(root,followlinks=False):
            path=Path(directory);depth=len(path.relative_to(root).parts)
            dirs[:]=sorted(x for x in dirs if x not in SKIP and not (path/x).is_symlink())
            if '.git' in files or (path/'.git').is_dir() or 'package.json' in files:
                found.add(str(path))
                # 不深入已识别的仓库；monorepo 内部由文件搜索覆盖。
                dirs[:]=[]
            if depth>=max_depth:
                depth_limited = depth_limited or bool(dirs)
                dirs[:]=[]
            if len(found)>=limit:truncated=True;break
        if truncated:break
    return sorted(found),truncated or depth_limited


def source_files(repo,limit):
    rg=shutil.which('rg')
    if rg:
        args=[rg,'--files','--hidden']
        for name in sorted(SKIP):args.extend(['-g','!**/'+name+'/**'])
        for name in ('.env*','*lock*'):args.extend(['-g','!'+name])
        args.append(str(repo))
        run=subprocess.run(args,capture_output=True,text=True,timeout=20)
        if run.returncode not in (0,1):raise ValueError('源码枚举失败')
        files=sorted(Path(x) for x in run.stdout.splitlines() if Path(x).suffix in EXT)
    else:
        files=[]
        for directory,dirs,names in os.walk(repo,followlinks=False):
            dirs[:]=sorted(x for x in dirs if x not in SKIP and not (Path(directory)/x).is_symlink())
            files.extend(Path(directory)/x for x in sorted(names) if Path(x).suffix in EXT)
            if len(files)>limit:break
    return files[:limit],len(files)>limit


def discover(dictionary,node_key,roots=(),explicit=(),mapping=None,max_files=12000,max_bytes=1024*1024):
    dictionary=Path(dictionary);raw=json.loads(dictionary.read_text(encoding='utf-8'))
    nodes=[n for n in raw.get('nodes',[]) if n.get('nodeKey')==node_key]
    if len(nodes)!=1:raise ValueError('节点未知或不唯一')
    node=nodes[0];pages=node.get('pages',[]);expected=sorted({p.get('platform') for p in pages if p.get('platform')}) or ['unknown']
    selectors={node_key}
    for page in pages:
        for key in ('pageCode','pageRoute','pageName'):
            value=page.get(key)
            if isinstance(value,str) and len(value)>=4:selectors.add(value)
    for key in ('pageRoute','name'):
        value=node.get(key)
        if isinstance(value,str) and len(value)>=4:selectors.add(value)
    mapped=[]
    if mapping:
        registry=json.loads(Path(mapping).read_text(encoding='utf-8'))
        if registry.get('schemaVersion')!=1:raise ValueError('仓库映射版本不匹配')
        mapped=registry.get('nodes',{}).get(node_key,[])
        if not isinstance(mapped,list) or any(not isinstance(x,str) for x in mapped):raise ValueError('仓库映射必须是路径列表')
    paths,truncated=roots_to_repos(roots,[*explicit,*mapped]);candidates=[];errors=[]
    for index,path in enumerate(paths):
        repo=Path(path);hits=[];limited=False
        if not repo.is_dir():errors.append({'path':path,'reason':'目录不存在'});continue
        try:
            files,limited=source_files(repo,max_files)
            for file in files:
                if file.is_symlink() or not file.resolve().is_relative_to(repo.resolve()):continue
                if file.stat().st_size>max_bytes:limited=True;continue
                text=file.read_text(encoding='utf-8',errors='replace')
                for number,line in enumerate(text.splitlines(),1):
                    matched=[key for key in sorted(selectors) if key in line]
                    if matched:
                        hits.append({'file':str(file.relative_to(repo)),'line':number,'selectors':matched,'sha256':hashlib.sha256(file.read_bytes()).hexdigest()})
                        break
                if len(hits)>=60:limited=True;break
            if not hits:continue
            package={}
            try:package=json.loads((repo/'package.json').read_text(encoding='utf-8'))
            except (OSError,ValueError):pass
            revision=subprocess.run(['git','-C',path,'rev-parse','HEAD'],capture_output=True,text=True,timeout=5) if shutil.which('git') else None
            candidates.append({'id':f'repo-{index+1}','path':path,'origin':'explicit' if path in {str(Path(x).expanduser().resolve()) for x in explicit} else 'mapping' if path in {str(Path(x).expanduser().resolve()) for x in mapped} else 'root-search',
                'packageName':package.get('name'),'platformHint':'rn' if 'react-native' in {**package.get('dependencies',{}),**package.get('devDependencies',{})} else 'unknown',
                'commit':revision.stdout.strip() if revision and revision.returncode==0 else None,'evidence':hits,'limited':limited})
        except (OSError,ValueError,subprocess.TimeoutExpired) as exc:errors.append({'path':path,'reason':str(exc)[:160]})
    return {'schemaVersion':version('repositoryDiscovery'),'nodeKey':node_key,'dictionaryDigest':hashlib.sha256(dictionary.read_bytes()).hexdigest(),'expectedPlatforms':expected,'searchedRoots':[str(Path(x).expanduser().resolve()) for x in roots],
        'candidates':candidates,'errors':errors,'limited':truncated or any(c['limited'] for c in candidates),'status':'candidates-found' if candidates else 'not-found','selectionRequired':True}


def main():
    p=argparse.ArgumentParser();p.add_argument('--dictionary',required=True);p.add_argument('--node',required=True);p.add_argument('--root',action='append',default=[]);p.add_argument('--repo',action='append',default=[]);p.add_argument('--map');p.add_argument('--out',required=True);args=p.parse_args()
    try:
        result=discover(args.dictionary,args.node,args.root or ([] if args.repo or args.map else [str(Path.cwd())]),args.repo,args.map)
        out=internal_file(args.out);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'status':result['status'],'candidates':len(result['candidates']),'limited':result['limited'],'out':str(out)},ensure_ascii=False))
    except (ValueError,OSError,subprocess.TimeoutExpired) as exc:p.exit(1,str(exc)+'\n')


if __name__=='__main__':main()
