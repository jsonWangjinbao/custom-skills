"""显式整理已停止的旧平铺运行目录；不重新取数、不删除底稿。"""
import argparse
import json
import os
from pathlib import Path
from output_layout import work_dir,publish,LAYOUT

def organize(root):
    root=Path(root).absolute();out=work_dir(root)
    if out.exists():raise ValueError('已有 .work，拒绝与旧目录合并')
    if not (root/'actions.json').is_file() or not (root/'scope.snapshot.json').is_file():
        raise ValueError('未确认是旧报告运行目录，拒绝搬动')
    lock=root/'.run.lock'
    if lock.exists():
        state=json.loads(lock.read_text());pid=state.get('pid')
        if not isinstance(pid,int) or pid<=0:raise ValueError('无法确认运行已停止')
        try:os.kill(pid,0)
        except ProcessLookupError:pass
        else:raise ValueError('取数进程仍在运行，请停止后再整理')
    # 仅整理已识别的运行产物，未知文件保留并报错，不能混入业务代码或随手删除。
    from contracts import CONTRACT
    known=set(CONTRACT['evidenceFiles']+CONTRACT['codeReviewFiles'])
    for mode in CONTRACT['modes'].values():known.update(mode['requiredFiles'])
    known.update(('request.json','audit-evidence','dictionary.json','scope.json','scope.snapshot.json','runtime.json','draft-templates.json',
      'kpi.sha256','evidence.sqlite','quality.json','validation.json','delivery-check.json','final-check.json',
      'tracking-tasks.json','AI-补点任务.md','acceptance','repository-map.json',
      'compute.checkpoints','fetch.checkpoints','compute.log','fetch.log','.run.lock','sample-business'))
    entries=list(root.iterdir())
    if any(e.is_symlink() or e.name not in known for e in entries):
        raise ValueError('含未知文件或链接，未搬动：'+','.join(e.name for e in entries if e.is_symlink() or e.name not in known))
    out.mkdir();moved=[]
    try:
        for source in entries:
            source.rename(out/source.name);moved.append(source.name)
    except OSError:
        for name in reversed(moved):(out/name).rename(root/name)
        out.rmdir();raise
    # 旧记录仅归档；重新执行最终检查后才可声称这次交付通过。
    from delivery_index import render_index
    (out/'交付入口.md').write_text(render_index(out),encoding='utf-8')
    report=publish(out) if (out/'request.json').is_file() else None
    return {'report':str(report) if report else None,'work':str(out),'movedFiles':len(moved),'requiresFinalCheck':True,'requiresIntentReview':not (out/'request.json').is_file()}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--run',required=True);args=parser.parse_args()
    try:print(json.dumps(organize(args.run),ensure_ascii=False))
    except (OSError,ValueError) as exc:parser.exit(1,str(exc)+'\n')
