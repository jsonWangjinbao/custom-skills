"""随包运行时兼容检查；使用从共享上游构建的分析核心。"""
import json
from pathlib import Path
import subprocess
import sys

SOURCE_POLICY = 'node-key-v2'
DEDUPE_POLICY = 'semantic-app-v1'
UPGRADE_HINT = '重新安装完整 skill 运行包；不需要本地看板仓库，不要绕过检查或让模型重写取数脚本。'


def check_capabilities(value):
    if not isinstance(value, dict) or SOURCE_POLICY not in value.get('sourcePolicies', []) or value.get('applicationBindingRequired') is not False or value.get('strictOrderType') is not True or value.get('topicIsBusinessBoundary') is not False:
        raise ValueError('BOARD_SOURCE_CONTRACT_INCOMPATIBLE: ' + UPGRADE_HINT)
    if value.get('eventDedupePolicy') != DEDUPE_POLICY:
        raise ValueError('BOARD_EVENT_DEDUPE_INCOMPATIBLE: 随 skill 分发的分析器需支持跨 topic 重复事件的 edition 兼容及真实载荷冲突检查。' + UPGRADE_HINT)
    if value.get('standalone') is not True or value.get('singleScan') is not True:
        raise ValueError('STANDALONE_RUNTIME_REQUIRED: '+UPGRADE_HINT)
    if value.get('collectionTimePolicy')!='partition-log-global-event-v1':
        raise ValueError('COLLECTION_TIME_POLICY_INCOMPATIBLE: '+UPGRADE_HINT)
    return value


def inspect_capabilities(board=None):
    board=Path(__file__).resolve().parents[1]/'runtime'
    try:
        run = subprocess.run([sys.executable, str(Path(board) / 'reporting/point_report.py'), 'capabilities'],
                             cwd=board, capture_output=True, text=True, timeout=15)
        result = json.loads(run.stdout)
        if run.returncode or not result.get('ok'):
            raise ValueError()
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise ValueError('BOARD_SOURCE_CONTRACT_INCOMPATIBLE: ' + UPGRADE_HINT) from exc
    return check_capabilities(result.get('data'))


def require_scope_policy(scope):
    if not isinstance(scope, dict) or scope.get('sourcePolicy') != SOURCE_POLICY or len(scope.get('nodeKeys', [])) != 1:
        raise ValueError('CONFIGURED_NODE_SCOPE_REQUIRED: 重新 discover → scope，在新目录按节点标识生成范围；旧 topic 扫描断点不能混用。')
    return scope


def output_scope(out):
    return require_scope_policy(json.loads((Path(out) / 'scope.snapshot.json').read_text(encoding='utf-8'))['scope'])
