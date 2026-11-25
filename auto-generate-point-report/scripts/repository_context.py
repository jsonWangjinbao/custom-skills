"""校验仓库发现和多端选择记录；语义匹配仍由模型阅读实际代码完成。"""
import hashlib
import json
from pathlib import Path
from contracts import version


def validate_repositories(out):
    out=Path(out);path=out/'repository-discovery.json'
    raw=path.read_bytes();discovery=json.loads(raw);selection=json.loads((out/'repository-selection.json').read_text(encoding='utf-8'))
    if discovery.get('schemaVersion')!=version('repositoryDiscovery') or selection.get('schemaVersion')!=version('repositorySelection') or selection.get('discoveryDigest')!=hashlib.sha256(raw).hexdigest() or selection.get('nodeKey')!=discovery.get('nodeKey'):
        raise ValueError('仓库选择记录陈旧或节点不一致')
    snapshot=json.loads((out/'scope.snapshot.json').read_text(encoding='utf-8'))
    if discovery['nodeKey'] not in snapshot['scope'].get('nodeKeys',[]):
        raise ValueError('仓库定位节点与取数范围不一致')
    if (out/'dictionary.json').is_file() and discovery.get('dictionaryDigest')!=hashlib.sha256((out/'dictionary.json').read_bytes()).hexdigest():
        raise ValueError('仓库定位使用了不同配置字典')
    expected=discovery.get('expectedPlatforms');platforms=selection.get('platforms')
    if not isinstance(expected,list) or not expected or not isinstance(platforms,list) or len(platforms)!=len(expected) or {x['platform'] for x in platforms}!=set(expected):
        raise ValueError('未声明全部配置平台的覆盖情况')
    if (out/'dictionary.json').is_file():
        dictionary=json.loads((out/'dictionary.json').read_text(encoding='utf-8'))
        nodes=[x for x in dictionary.get('nodes',[]) if x.get('nodeKey')==discovery['nodeKey']]
        configured=sorted({p.get('platform') for p in nodes[0].get('pages',[]) if p.get('platform')}) if len(nodes)==1 else []
        if (configured or ['unknown'])!=sorted(expected):
            raise ValueError('仓库平台覆盖与配置字典不一致')
    candidates={x['id']:x for x in discovery['candidates']}
    for platform in platforms:
        status=platform.get('status');repos=platform.get('repositories',[])
        if not isinstance(platform.get('reason'),str) or not platform['reason'].strip():raise ValueError('缺仓库选择或受限原因')
        if status not in ('confirmed','ambiguous','unavailable') or not isinstance(repos,list):raise ValueError('仓库状态无效')
        if status!='confirmed':
            if repos:raise ValueError('未确认平台不能声明已选仓库')
            continue
        if not repos:raise ValueError('已确认平台缺仓库')
        for repo in repos:
            candidate=candidates.get(repo.get('candidateId'))
            if not candidate:raise ValueError('所选仓库不在发现结果')
            root=Path(candidate['path']).resolve();evidence=repo.get('evidence',[]);kinds=set()
            for ref in evidence:
                file=root/ref['file'];resolved=file.resolve()
                if not resolved.is_relative_to(root) or resolved.suffix not in ('.ts','.tsx','.js','.jsx','.vue','.py','.java','.kt','.swift','.cs','.go','.rs'):
                    raise ValueError('仓库核实证据路径越界')
                data=resolved.read_bytes()
                if hashlib.sha256(data).hexdigest()!=ref.get('sha256') or not ref.get('symbol') or ref['symbol'] not in data.decode('utf-8',errors='replace'):
                    raise ValueError('仓库核实证据陈旧或符号不存在')
                kind=ref.get('kind')
                if kind not in ('route','api','tracking','business'):raise ValueError('核实证据种类无效')
                kinds.add(kind)
            if len(kinds)<2:raise ValueError('不能只凭名称或单一线索确认仓库')
