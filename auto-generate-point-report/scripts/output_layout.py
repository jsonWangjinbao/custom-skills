"""交付与过程文件分层；所有名称由唯一交付协议提供。"""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit,unquote
from contracts import CONTRACT

LAYOUT=CONTRACT['outputLayout']

def work_dir(path):
    path=Path(path).expanduser().absolute()
    result=path if path.name==LAYOUT['workDirectory'] else path/LAYOUT['workDirectory']
    if result.is_symlink():raise ValueError('WORK_DIRECTORY_SYMLINK_NOT_ALLOWED')
    return result

def internal_file(path):
    path=Path(path).expanduser().absolute()
    return work_dir(path.parent)/path.name

def public_files(out):
    out=work_dir(out);result={};root=out.parent
    if out.is_symlink():raise ValueError('WORK_DIRECTORY_SYMLINK_NOT_ALLOWED')
    plan=json.loads((out/'actions.json').read_text(encoding='utf-8'))
    pack_name=LAYOUT['implementationDirectory']
    from run_request import load as load_request
    has_pack=load_request(out)['intent']=='full' and any(i.get('kind')=='data' for i in plan.get('items',[]))
    if has_pack:
        for name in ('AI-补点任务.md','tracking-tasks.json'):
            result[pack_name+'/'+name]=(out/name).read_bytes()
        tasks=json.loads(result[pack_name+'/tracking-tasks.json'])
        for task in tasks['tasks']:
            for file in task.get('verification',{}).get('automation',{}).get('files',[]):
                relative=Path(file['path'])
                source=out/relative
                if relative.is_absolute() or '..' in relative.parts or not source.resolve().is_relative_to(out.resolve()):
                    raise ValueError('ACCEPTANCE_PATH_OUTSIDE_WORK')
                result[pack_name+'/'+relative.as_posix()]=source.read_bytes()
    def link(match):
        target=match.group(1);parsed=urlsplit(target)
        if parsed.scheme or target.startswith('#'):return match.group(0)
        path=unquote(parsed.path)
        source=Path(path)
        if source.is_absolute():return match.group(0)
        if path=='report.md':destination=LAYOUT['report']
        elif path in ('AI-补点任务.md','tracking-tasks.json') and has_pack:destination=pack_name+'/'+path
        else:destination=LAYOUT['workDirectory']+'/'+path
        return ']('+destination+('?' + parsed.query if parsed.query else '')+('#'+parsed.fragment if parsed.fragment else '')+')'
    report=re.sub(r'\]\(([^)]+)\)',link,(out/'report.md').read_text(encoding='utf-8'))
    result[LAYOUT['report']]=report.encode('utf-8')
    return result

def layout_violations(out,check_files=True):
    out=work_dir(out);root=out.parent;errors=[]
    allowed={LAYOUT['workDirectory'],LAYOUT['report'],LAYOUT['implementationDirectory']}
    if root.exists():
        for file in root.iterdir():
            if file.name not in allowed:errors.append({'code':'PROCESS_FILE_AT_DELIVERY_ROOT','detail':file.name})
            elif file.is_symlink():errors.append({'code':'DELIVERY_SYMLINK_NOT_ALLOWED','detail':file.name})
    if not check_files:return errors
    expected=public_files(out)
    for relative,content in expected.items():
        path=root/relative
        if not path.is_file() or path.is_symlink() or path.read_bytes()!=content:
            errors.append({'code':'DELIVERY_COPY_MISSING_OR_STALE','detail':relative})
    pack=root/LAYOUT['implementationDirectory']
    if pack.exists():
        if not pack.is_dir():errors.append({'code':'INVALID_IMPLEMENTATION_DIRECTORY','detail':pack.name})
        else:
            if not any(k.startswith(pack.name+'/') for k in expected):errors.append({'code':'UNEXPECTED_IMPLEMENTATION_PACKAGE','detail':pack.name})
            for path in pack.rglob('*'):
                if path.is_symlink() or (path.is_file() and path.relative_to(root).as_posix() not in expected):
                    errors.append({'code':'UNEXPECTED_PACKAGE_FILE','detail':path.relative_to(root).as_posix()})
    return errors

def publish(out):
    out=work_dir(out);errors=layout_violations(out,False)
    if errors:raise ValueError('交付顶层含过程文件或链接：'+json.dumps(errors,ensure_ascii=False))
    expected=public_files(out)
    # 不删除已有材料。模式变化产生旧包时，由调用方另建运行目录。
    pack=out.parent/LAYOUT['implementationDirectory']
    if pack.exists():
        old={p.relative_to(out.parent).as_posix() for p in pack.rglob('*') if p.is_file()}
        if old-set(expected):raise ValueError('交付包含旧文件，请另建运行目录，不自动删除材料')
    for relative,data in expected.items():
        path=out.parent/relative
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p.is_relative_to(out.parent) and p!=out.parent):raise ValueError('DELIVERY_SYMLINK_NOT_ALLOWED')
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_name(path.name+'.tmp');temporary.write_bytes(data);temporary.replace(path)
    return out.parent/LAYOUT['report']
