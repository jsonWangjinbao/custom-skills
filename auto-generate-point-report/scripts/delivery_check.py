"""仅使用 skill 内标准库依赖的交付协议检查；不替代生产统计检查。"""
import argparse
import json
import re
from pathlib import Path
from output_layout import work_dir
from report_context import context_violations, action_structure
from contracts import version,choices,required_files,fields


def check_delivery(out):
    out=work_dir(out);out.mkdir(parents=True,exist_ok=True)
    errors=context_violations(out);plan={}
    try:
        plan=json.loads((out/'actions.json').read_text(encoding='utf-8'))
        for name in required_files(plan):
            if not (out/name).is_file():errors.append({'code':'DELIVERY_FILE_MISSING','detail':name})
    except (OSError,ValueError,TypeError,KeyError) as exc:
        errors.append({'code':'DELIVERY_MODE_INVALID','detail':str(exc)[:200]})
    try:
        validation=json.loads((out/'validation.json').read_text(encoding='utf-8'))
        if validation.get('schemaVersion') != version('validation') or validation.get('dataMode') not in choices('validationMode'):
            raise ValueError('缺验证记录版本或数据模式')
        checks=validation.get('checks')
        if not isinstance(checks,list) or not checks:
            raise ValueError('缺实际检查记录')
        for check in checks:
            if check.get('status') not in choices('checkStatus') or not check.get('name') or not check.get('evidence'):
                raise ValueError('检查记录缺状态或证据')
        review=validation.get('editorialReview',{})
        for name in fields('validationReview'):
            if not isinstance(review.get(name),str) or not review[name].strip():
                raise ValueError('缺反证审读项 '+name)
        for name in ('corrections','limitations'):
            if not isinstance(validation.get(name),list) or any(not isinstance(x,str) or not x.strip() for x in validation[name]):
                raise ValueError('缺修正/限制列表 '+name)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        errors.append({'code':'VALIDATION_RECORD_INVALID','detail':str(exc)[:200]})
    report=out/'report.md'
    if not report.is_file():
        errors.append({'code':'REPORT_FILE_REQUIRED','detail':'report.md'})
    else:
        text=report.read_text(encoding='utf-8')
        errors.extend(action_structure(text))
        from render_decisions import check as check_decisions
        try:
            if not check_decisions(out,plan):errors.append({'code':'REPORT_DECISIONS_OUT_OF_SYNC','detail':'用 render_decisions.py 从行动单重建重点与行动段'})
        except (OSError,ValueError,KeyError,TypeError) as exc:errors.append({'code':'REPORT_DECISIONS_INVALID','detail':str(exc)[:200]})
        if '{{' in text or '}}' in text:
            errors.append({'code':'REPORT_UNFILLED_TEMPLATE','detail':'正文仍含模板占位符'})
        for target in re.findall(r'\]\(([^)]+)\)',text):
            if '://' in target or target.startswith('#'):
                continue
            path=target.split('#',1)[0]
            if not (out/path).is_file():
                errors.append({'code':'REPORT_LINK_MISSING','detail':path})
    try:
        from delivery_index import render_index
        if (out/'交付入口.md').read_text(encoding='utf-8')!=render_index(out):
            raise ValueError('交付入口与当前产物不一致')
    except (OSError,ValueError,TypeError,KeyError) as exc:
        errors.append({'code':'DELIVERY_INDEX_INVALID','detail':str(exc)[:200]})
    result={'complete':not errors,'checkType':'local-artifact-contract','productionStatisticsVerified':False,
            'violations':errors,'next':'使用 final_check.py 统一检查；本地协议检查不验证生产统计，判断质量仍须按 focus.md 复核'}
    (out/'delivery-check.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',required=True);args=parser.parse_args()
    try:
        result=check_delivery(args.out)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        print(json.dumps({'complete':False,'error':str(exc)[:200]},ensure_ascii=False));return 1
    print(json.dumps(result,ensure_ascii=False));return 0 if result['complete'] else 1


if __name__=='__main__':
    raise SystemExit(main())
