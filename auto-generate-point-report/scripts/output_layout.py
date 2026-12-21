"""交付与过程文件分层；所有名称由唯一交付协议提供。"""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit,unquote
from contracts import CONTRACT,requires_handoff

LAYOUT=CONTRACT['outputLayout']
LINK_DESTINATION = r'<[^>\n]+>|(?:[^\s()<>]|\([^()\n]*\))+'
INLINE_LINK = re.compile(
    r'(?P<label>!?\[(?:\\.|[^\[\]\n]|\[[^\]\n]*\])*\])\(\s*(?P<target>'+LINK_DESTINATION+r')'
    r'''(?:\s+["'][^"'\n]*["'])?\s*\)'''
)
REFERENCE_LINK = re.compile(r'(?m)^ {0,3}\[[^\]\n]+\]:[ \t]*(?P<target>'+LINK_DESTINATION+r')')
HTML_LINK = re.compile(r'''(?i)\b(?:href|src)\s*=\s*(?P<target>"[^"]+"|'[^']+'|[^\s>]+)|<(?P<local>file:[^>]+)>''')

def work_dir(path):
    path=Path(path).expanduser().absolute()
    result=path if path.name==LAYOUT['workDirectory'] else path/LAYOUT['workDirectory']
    if result.is_symlink():raise ValueError('WORK_DIRECTORY_SYMLINK_NOT_ALLOWED')
    return result

def internal_file(path):
    path=Path(path).expanduser().absolute()
    return work_dir(path.parent)/path.name


def relative_link(target):
    """Return the local file path, or None for an external URL or in-page anchor."""
    parsed = urlsplit(target)
    if parsed.scheme == 'file' or re.match(r'^[A-Za-z]:[/\\]', target):
        return Path(target)
    if target.startswith('#') or parsed.scheme or parsed.netloc:
        return None
    return Path(unquote(parsed.path))


def public_files(out):
    out=work_dir(out);result={}
    if out.is_symlink():raise ValueError('WORK_DIRECTORY_SYMLINK_NOT_ALLOWED')
    plan=json.loads((out/'actions.json').read_text(encoding='utf-8'))
    pack_name=LAYOUT['implementationDirectory']
    from run_request import load as load_request
    if requires_handoff(plan,load_request(out)):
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
        raw = match['target']
        target = raw.strip('<>')
        path = relative_link(target)
        if path is None:
            return match[0]
        if path == Path('report.md'):
            destination = LAYOUT['report']
        elif pack_name+'/'+path.as_posix() in result:
            destination = pack_name+'/'+path.as_posix()
        else:
            source = path
            if path.parts and path.parts[0] == LAYOUT['workDirectory']:
                source = Path(*path.parts[1:])
            if not source.is_absolute() and '..' not in source.parts and (out/source).is_file():
                return match['label'].lstrip('!')[1:-1]
            return match[0]
        parsed = urlsplit(target)
        if parsed.query:destination += '?' + parsed.query
        if parsed.fragment:destination += '#' + parsed.fragment
        if raw.startswith('<') or any(char.isspace() for char in destination):
            destination = '<'+destination+'>'
        start, end = (index-match.start() for index in match.span('target'))
        return match[0][:start]+destination+match[0][end:]
    report=INLINE_LINK.sub(link,(out/'report.md').read_text(encoding='utf-8'))
    result[LAYOUT['report']]=report.encode('utf-8')
    return result


def report_link_violations(deliverables):
    report = deliverables[LAYOUT['report']].decode('utf-8')
    errors = []
    for pattern in (INLINE_LINK, REFERENCE_LINK, HTML_LINK):
        for match in pattern.finditer(report):
            target = (match['target'] or match['local']).strip('<>"\'')
            path = relative_link(target)
            if path is not None and path.as_posix() not in deliverables:
                errors.append({'code':'REPORT_LINK_TARGET_NOT_DELIVERED','detail':target})
    return errors


def layout_violations(out,check_files=True):
    out=work_dir(out);root=out.parent;errors=[]
    allowed={LAYOUT['workDirectory'],LAYOUT['report'],LAYOUT['implementationDirectory']}
    if root.exists():
        for file in root.iterdir():
            if file.name not in allowed:errors.append({'code':'PROCESS_FILE_AT_DELIVERY_ROOT','detail':file.name})
            elif file.is_symlink():errors.append({'code':'DELIVERY_SYMLINK_NOT_ALLOWED','detail':file.name})
    if not check_files:return errors
    expected=public_files(out)
    errors.extend(report_link_violations(expected))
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
