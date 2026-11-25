"""从已落盘的产物生成单一入口，不复制原始日志或自动打包上传。"""
import argparse
import json
from pathlib import Path
from contracts import required_files,mode
from output_layout import work_dir,publish


def render_index(out):
    out=Path(out);plan=json.loads((out/'actions.json').read_text(encoding='utf-8'))
    lines=['# 报告交付入口','','先看 [业务报告](report.md)，了解本期建议作出的决定、依据及验收办法。','']
    if (out/'AI-补点任务.md').is_file():
        pack=json.loads((out/'tracking-tasks.json').read_text(encoding='utf-8'))
        ready=sum(t['status']=='ready' for t in pack['tasks']);blocked=sum(t['status']=='blocked' for t in pack['tasks'])
        lines+=['需要补点时，将 [AI 实施任务](AI-补点任务.md) 交给目标仓库的编码 AI。',f'当前可执行 {ready} 项，待补证据 {blocked} 项；可执行不代表已实施或已获发布授权。','']
    else:lines+=['本次没有可交接的补点任务，不额外制造任务。','']
    links=['[行动底稿](actions.json)','[业务依据](business-model.md)','[验证记录](validation.json)']
    if (out/'tracking-audit.md').is_file():links.append('[埋点审计](tracking-audit.md)')
    lines+=['需要核实时查看 '+'、'.join(links)+'。', '',
            '原始日志、数据库、凭据和完整源码未包含在本入口中。入口链接仍指向本机文件；对外分享前应按实际授权选择材料并检查脱敏，未自动生成对外共享包。','']
    return '\n'.join(lines)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',required=True);args=parser.parse_args();out=work_dir(args.out)
    plan=json.loads((out/'actions.json').read_text(encoding='utf-8'))
    for name in required_files(plan):
        if name=='交付入口.md':continue
        if not (out/name).is_file():parser.exit(1,'缺交付文件 '+name+'\n')
    (out/'交付入口.md').write_text(render_index(out),encoding='utf-8')
    from delivery_check import check_delivery
    result=check_delivery(out)
    if not result['complete']:parser.exit(1,'底稿未通过本地产物检查，未发布交付副本\n')
    print(publish(out))


if __name__=='__main__':main()
