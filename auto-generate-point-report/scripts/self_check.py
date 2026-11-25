"""标准库与随包 Node 核心自检；不导入外部看板、不调用网络。"""
import sys
import unittest
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
if __name__=='__main__':
    from contracts import report_template,reference
    root=Path(__file__).resolve().parents[1]
    if (root/'templates/report.md').read_text(encoding='utf-8')!=report_template() or (root/'references/generated-contract.md').read_text(encoding='utf-8')!=reference():
        raise SystemExit('协议生成物不同步，请运行 sync_contract.py')
    suite=unittest.defaultTestLoader.loadTestsFromNames(['test_context','test_tracking_tasks','test_offline_example','test_repository_discovery','test_artifact_contract','test_refactor','test_output_layout','test_evidence_gate','test_source_guard','test_standalone','test_bundled_sls','test_launcher','test_start_session','test_collection_time'])
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
