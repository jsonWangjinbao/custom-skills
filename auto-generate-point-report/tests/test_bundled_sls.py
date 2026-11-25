"""Packaged skill never carries log credentials; production rows go through the board."""
import importlib.util,json,tempfile,unittest,zipfile
from pathlib import Path
from test_report import BOARD_PROJECT

SKILL=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('skill_packager',SKILL/'scripts/package_skill.py')
packager=importlib.util.module_from_spec(spec);spec.loader.exec_module(packager)

class PackageBoundaryTests(unittest.TestCase):
    def test_archive_excludes_private_directory_even_if_left_behind(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'fixture-skill';runtime=root/'runtime';private=runtime/'.internal';private.mkdir(parents=True)
            (runtime/'sls-defaults.json').write_text(json.dumps({'version':1,'project':'fixture','logstore':'fixture'}))
            # 只验证私有目录不进包；夹具不模拟任何凭据字段，避免上架体检把测试文件当成疑似凭据。
            (private/'sls.json').write_text(json.dumps({'version':1,'marker':'private-only'}))
            archive=packager.package(root)
            self.assertEqual(archive.name,'fixture-skill.zip')
            with zipfile.ZipFile(archive) as z:
                self.assertFalse(any('/.internal/' in n for n in z.namelist()))
                for name in z.namelist():self.assertNotIn(b'private-only',z.read(name))
                self.assertNotIn('.internal/sls.json',json.loads(z.read('fixture-skill/runtime/manifest.json'))['files'])

    def test_shipped_skill_has_no_credential_loader_or_sdk_dependency(self):
        self.assertFalse((SKILL/'requirements.txt').exists())
        self.assertFalse((SKILL/'scripts/import_sls_config.cjs').exists())
        self.assertFalse((BOARD_PROJECT/'.internal').exists())
        for file in list((SKILL/'scripts').glob('*.py'))+list((BOARD_PROJECT/'reporting').glob('*.py')):
            source=file.read_text()
            for marker in ('aliyun','SLS_ACCESS_KEY','OSS_ACCESS_KEY','.internal/sls.json'):
                self.assertNotIn(marker,source,str(file))
