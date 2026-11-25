"""从协议生成报告模板及字段参考；--check 只检查，不写文件。"""
import argparse
from pathlib import Path
from contracts import report_template,reference

def main():
    p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');args=p.parse_args();root=Path(__file__).resolve().parents[1]
    outputs={'templates/report.md':report_template(),'references/generated-contract.md':reference()}
    for name,text in outputs.items():
        path=root/name
        if args.check:
            if not path.exists() or path.read_text(encoding='utf-8')!=text:p.exit(1,'协议生成物不同步：'+name+'\n')
        else:path.write_text(text,encoding='utf-8')
    print('协议、模板、字段参考一致')

if __name__=='__main__':main()
