"""行动报告门禁；复用共享报文、隐私、精度与数字溯源校验。"""
import json
import math
import re
import sqlite3
from contracts import CONTRACT,version,fields,choices,lists,mode,code_review,required_files
from pathlib import Path

ARTIFACTS = {name:tuple(sections) for name,sections in CONTRACT['contextSections'].items()}
SECTIONS = tuple(CONTRACT['reportSections'])
ALLOWED = set(CONTRACT['evidenceFiles'])

def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def resolve_ref(out, ref):
    if not isinstance(ref, dict) or ref.get('file') not in ALLOWED:
        raise ValueError('不允许的证据文件')
    pointer = ref.get('pointer')
    if not isinstance(pointer, str) or not pointer.startswith('/'):
        raise ValueError('需要 JSON Pointer')
    value = json.loads((Path(out) / ref['file']).read_text(encoding='utf-8'))
    for part in pointer[1:].split('/'):
        part = part.replace('~1', '/').replace('~0', '~')
        if isinstance(value, list):
            if not re.fullmatch(r'0|[1-9][0-9]*', part):
                raise ValueError('无效数组下标')
            value = value[int(part)]
        else:
            value = value[part]
    if value is None or value == '' or value == [] or value == {}:
        raise ValueError('空证据')
    return value


def validate_focus(out, plan):
    items = {item['id']: item for item in plan['items']}
    focus = plan.get('focus', {})
    for field in fields('focus'):
        if not nonempty(focus.get(field)):
            raise ValueError('主判断缺字段 ' + field)
    business = {key for key, item in items.items() if item['kind'] == 'business'}
    primary = focus.get('primaryActionId')
    if focus.get('status') == 'actionable':
        if primary not in items:
            raise ValueError('主行动须对应声明行动，可优先核实或补齐数据')
    elif focus.get('status') == 'no-action':
        if primary is not None or business:
            raise ValueError('无行动结论与行动列表矛盾')
    else:
        raise ValueError('缺主判断状态')
    alternatives = focus.get('alternatives', [])
    if not isinstance(alternatives, list) or any(not nonempty(x.get('reason')) for x in alternatives):
        raise ValueError('缺候选取舍依据')
    alternative_ids = [x.get('actionId') for x in alternatives]
    if len(set(alternative_ids)) != len(alternative_ids) or set(alternative_ids) != business - {primary}:
        raise ValueError('候选取舍必须覆盖其余业务行动')
    tracking = focus.get('trackingPriorityId')
    if tracking is None:
        if not nonempty(focus.get('noTrackingReason')):
            raise ValueError('未选择首要补点且未解释')
    elif tracking not in items or items[tracking]['kind'] != 'data':
        raise ValueError('首要补点必须指向数据项')
    story = plan.get('story', {})
    if story.get('status') == 'unavailable':
        if not nonempty(story.get('reason')):
            raise ValueError('缺案例不可用原因')
        return
    if story.get('status') != 'available' or primary is None or story.get('actionId') != primary:
        raise ValueError('案例必须对应主行动')
    for field in fields('story'):
        if not nonempty(story.get(field)):
            raise ValueError('案例缺字段 ' + field)
    keys = story.get('eventKeys')
    if not isinstance(keys, list) or not keys or not all(nonempty(x) for x in keys) or len(set(keys)) != len(keys):
        raise ValueError('案例事件键缺失或重复')
    # 只读已有明细；不能因缺文件而创建一个空数据库。
    db = sqlite3.connect((Path(out) / 'evidence.sqlite').resolve().as_uri() + '?mode=ro', uri=True)
    try:
        rows = []
        for key in keys:
            row = db.execute('select e.ts,e.code from events e join links l on l.event_key=e.key where e.key=? and l.doc=?',
                             (key, story['documentKey'])).fetchone()
            if row is None:
                raise ValueError('案例事件不存在或属于其他单据')
            rows.append(row)
        if rows != sorted(rows, key=lambda r: r[0]):
            raise ValueError('案例事件未按时间排序')
        codes = set()
        for ref in items[primary]['evidence']:
            match = re.match(r'/actions/(0|[1-9][0-9]*)(?:/|$)', ref.get('pointer', ''))
            if ref.get('file') == 'evidence.json' and match:
                source = json.loads((Path(out) / 'evidence.json').read_text(encoding='utf-8'))
                codes.add(json.loads(source['actions'][int(match[1])]['actionKey'])[1])
        if codes and story['actionCode'] not in codes:
            raise ValueError('案例动作与主行动证据不一致')
        if not any(r[1] == story['actionCode'] for r in rows):
            raise ValueError('案例没有目标操作')
        if story.get('selection') == 'typical':
            ref = story.get('populationMedian', {})
            match = re.fullmatch(r'/actions/(0|[1-9][0-9]*)/docRetry/p50', ref.get('pointer', ''))
            if ref.get('file') != 'evidence.json' or not match:
                raise ValueError('代表性必须引用对应动作的中位数')
            evidence = json.loads((Path(out) / 'evidence.json').read_text(encoding='utf-8'))
            action = evidence['actions'][int(match[1])]
            if json.loads(action['actionKey'])[1] != story['actionCode']:
                raise ValueError('案例代表性引用了其他动作')
            median = resolve_ref(out, ref)
            count = db.execute("select count(*) from events e join links l on l.event_key=e.key where l.doc=? and e.code=? and e.result in ('fail','validate_fail')",
                               (story['documentKey'], story['actionCode'])).fetchone()[0]
            if isinstance(median, bool) or not isinstance(median, (int, float)) or count != median:
                raise ValueError('极端案例不能标为中位数样本')
        elif story.get('selection') != 'extreme':
            raise ValueError('案例需标明典型或极端')
    finally:
        db.close()


def action_violations(out):
    errors = []
    try:
        plan = json.loads((Path(out) / 'actions.json').read_text(encoding='utf-8'))
        snapshot = json.loads((Path(out) / 'scope.snapshot.json').read_text(encoding='utf-8'))
        if not isinstance(plan, dict) or plan.get('schemaVersion') != version('actions') or plan.get('fingerprint') != snapshot['fingerprint']:
            raise ValueError('版本或范围指纹不匹配')
        if any(key not in plan for key in CONTRACT['rootRequired']):raise ValueError('行动根字段不完整')
        delivery_mode=mode(plan);code_review(plan)
        if not isinstance(plan.get('goals'), list) or not plan['goals'] or not all(nonempty(x) for x in plan['goals']):
            raise ValueError('缺业务目标')
        if not isinstance(plan.get('resultSources'), list) or not plan['resultSources']:
            raise ValueError('缺业务结果来源')
        for source in plan['resultSources']:
            if source.get('status') not in choices('resultSource') or not nonempty(source.get('source')) or not nonempty(source.get('limitation')):
                raise ValueError('结果来源未声明可用性与边界')
        prior = plan.get('previousActions', {})
        if prior.get('status') not in choices('previousSummary') or not nonempty(prior.get('evidence')):
            raise ValueError('缺上轮行动状态')
        items = plan.get('items')
        if not isinstance(items, list) or (not items and not nonempty(plan.get('noActionReason'))):
            raise ValueError('空行动缺原因')
        ids = set()
        for item in items:
            for field in fields('action'):
                if not nonempty(item.get(field)):
                    raise ValueError('行动缺字段 ' + field)
            if item['id'] in ids or item['goal'] not in plan['goals']:
                raise ValueError('重复行动或目标不匹配')
            ids.add(item['id'])
            if item.get('kind') not in choices('actionKind'):
                raise ValueError('未知行动类型')
            refs = item.get('evidence')
            if not isinstance(refs, list) or not refs:
                raise ValueError('缺证据引用')
            for ref in refs:
                resolve_ref(out, ref)
            impact = item.get('impact')
            if item['kind'] == 'business' and not impact:
                raise ValueError('业务行动缺可量化影响')
            if impact:
                if not nonempty(impact.get('unit')) or not nonempty(impact.get('limitation')) or not impact.get('terms'):
                    raise ValueError('影响范围不完整')
                for term in impact['terms']:
                    v = resolve_ref(out, term)
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                        raise ValueError('影响引用不是非负数值')
            acceptance = item.get('acceptance', {})
            for field in fields('acceptance'):
                if not nonempty(acceptance.get(field)):
                    raise ValueError('缺验收字段 ' + field)
            for field in lists('acceptance'):
                if not isinstance(acceptance.get(field), list) or not acceptance[field] or not all(nonempty(x) for x in acceptance[field]):
                    raise ValueError('缺验收场景或保护指标')
            if item['kind'] == 'data' and (delivery_mode=='implementation' or 'trackingSpec' in item):
                spec = item.get('trackingSpec', {})
                for field in fields('trackingSpec'):
                    if not nonempty(spec.get(field)):
                        raise ValueError('埋点建议缺交接规格 ' + field)
            extra = fields('verificationTask') if item['kind'] == 'verification' else fields('dataTask') if item['kind'] == 'data' else ()
            if any(not nonempty(item.get(field)) for field in extra):
                raise ValueError('验证判据或解锁决策缺失')
        from evidence_gate import evaluate
        assessment=evaluate(out,plan)
        if not assessment['complete']:raise ValueError(json.dumps(assessment['violations'],ensure_ascii=False))
        validate_focus(out, plan)
        from artifact_contract import validate_artifacts
        validate_artifacts(out,plan,resolve_ref)
        package_exists=(Path(out)/'tracking-tasks.json').exists() or (Path(out)/'AI-补点任务.md').exists()
        if delivery_mode=='report' and (package_exists or any(x.get('implementationTaskIds') for x in items)):
            raise ValueError('报告模式不能携带旧实施包；需要实施包时显式选择 implementation')
        if delivery_mode=='implementation' and (any(item['kind'] == 'data' for item in items) or package_exists):
            from tracking_tasks import load_tasks, render
            pack = load_tasks(out, plan, resolve_ref)
            prompt = Path(out) / 'AI-补点任务.md'
            if not prompt.is_file() or prompt.read_text(encoding='utf-8') != render(pack):
                raise ValueError('AI 补点提示词缺失或与任务包不同步')
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, sqlite3.Error) as exc:
        errors.append({'code': 'REPORT_ACTION_INVALID', 'detail': str(exc)[:200]})
    return errors


def context_violations(out):
    violations = []
    try:
        plan=json.loads((Path(out)/'actions.json').read_text(encoding='utf-8'))
        required=set(required_files(plan))
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        return [{'code':'REPORT_ACTION_INVALID','detail':str(exc)[:200]}]
    for name, sections in ARTIFACTS.items():
        if name not in required:continue
        path = Path(out) / name
        if not path.is_file():
            violations.append({'code': 'REPORT_CONTEXT_MISSING', 'detail': name})
            continue
        text = path.read_text(encoding='utf-8')
        if '{{' in text or '}}' in text:
            violations.append({'code':'REPORT_UNFILLED_CONTEXT','detail':name})
        headings = [line[3:].strip() for line in text.splitlines() if line.startswith('## ')]
        for section in sections:
            if section not in headings:
                violations.append({'code': 'REPORT_CONTEXT_SECTION_MISSING', 'detail': name + ': ' + section})
    if code_review(plan) or mode(plan)=='implementation':
        try:
            from repository_context import validate_repositories
            validate_repositories(out)
        except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
            violations.append({'code':'REPOSITORY_CONTEXT_INVALID','detail':str(exc)[:200]})
    return violations + action_violations(out)


def action_structure(text):
    headings = [line[3:].strip() for line in text.splitlines() if line.startswith('## ')]
    if headings != list(SECTIONS):
        return [{'code': 'REPORT_SECTION_ORDER', 'detail': '行动报告章节缺失或顺序错误'}]
    return []

