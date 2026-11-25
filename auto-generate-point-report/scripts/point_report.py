"""独立运行入口：只加载随 skill 打包的 runtime，不定位或执行本地看板仓库。"""
import json
import os
import runpy
import sys
from pathlib import Path
from output_layout import work_dir,internal_file
from source_guard import SOURCE_POLICY, check_capabilities, require_scope_policy, output_scope


def runtime_project():
    return Path(__file__).resolve().parents[1]/'runtime'


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0]=='start':
        from start_session import main as start_main
        return start_main(args[1:] if args else [])
    if args and args[0] == 'report-check':
        from final_check import main as final_main
        return final_main(args[1:])
    # 所有正式取数入口自动将过程路径放进 .work，不能依赖模型记住文件摆放。
    if args:
        command=args[0]
        file_flags={'--dictionary','--scope','--preflight'}
        if command in ('discover','scope'):file_flags.add('--out')
        i=1
        while i < len(args):
            flag,sep,value=args[i].partition('=')
            if flag in file_flags or flag=='--out':
                convert=internal_file if flag in file_flags else work_dir
                if sep:args[i]=flag+'='+str(convert(value))
                elif i+1 < len(args):args[i+1]=str(convert(args[i+1]));i+=1
            i+=1
    project = runtime_project()
    sys.path.insert(0, str(project / "reporting"))
    namespace = runpy.run_path(str(project / "reporting/point_report.py"), run_name="point_report_shared")
    try:
        capabilities = namespace.get('capabilities')
        check_capabilities(capabilities() if callable(capabilities) else None)
        if args and args[0] == 'discover':
            from run_request import initialize
            destination=next((arg.split('=',1)[1] if arg.startswith('--out=') else args[i+1] for i,arg in enumerate(args) if arg.startswith('--out=') or (arg=='--out' and i+1<len(args))),None)
            if destination:
                request_path=Path(destination).parent/'request.json'
                if not request_path.exists():initialize(request_path.parent)
        if args and args[0] == 'scope':
            if '--source-policy' not in args and not any(a.startswith('--source-policy=') for a in args):
                args += ['--source-policy', SOURCE_POLICY]
        if args and args[0] in ('compute', 'fetch'):
            # 使用共享解析器定位路径，既支持 --scope PATH，也支持 --scope=PATH。
            parsed = namespace['parser']().parse_args(args)
            scope = require_scope_policy(namespace['normalize_scope'](namespace['load_json'](parsed.scope)))
            namespace['validate_configured_scope'](scope, namespace['load_json'](Path(parsed.out) / 'dictionary.json'))
        elif args and args[0] in ('analyze', 'check'):
            parsed = namespace['parser']().parse_args(args)
            output_scope(parsed.out)
    except (ValueError, OSError, namespace['ReportError']) as exc:
        error = {'ok': False, 'error': str(exc)}
        if getattr(exc, 'details', None) is not None:error['details'] = exc.details
        print(json.dumps(error, ensure_ascii=False));return 1
    return namespace["main"](args)


if __name__ == "__main__":
    sys.exit(main())
