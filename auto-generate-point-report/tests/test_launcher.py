import hashlib,importlib.util,io,json,tarfile,tempfile,unittest,sys
from pathlib import Path
from unittest.mock import patch

SKILL=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('ai_launcher',SKILL/'scripts/run.py')
launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)

class LauncherTests(unittest.TestCase):
    def archive(self):
        data=io.BytesIO()
        with tarfile.open(fileobj=data,mode='w:gz') as tar:
            member=tarfile.TarInfo('node-v22.21.1-linux-x64/bin/node');body=b'fixture-node-binary';member.size=len(body);tar.addfile(member,io.BytesIO(body))
        return data.getvalue()

    def test_download_is_verified_before_extracting_only_node_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'runtime').mkdir();payload=self.archive()
            config={'nodeVersion':'22.21.1','artifacts':{'linux-x64':{'sha256':hashlib.sha256(payload).hexdigest(),'extension':'tar.gz'}}}
            (root/'runtime/toolchains.json').write_text(json.dumps(config));cache=root/'cache';cache.mkdir()
            with patch.object(launcher,'SKILL',root),patch.object(launcher.platform,'system',return_value='Linux'),patch.object(launcher.platform,'machine',return_value='x86_64'),patch.object(launcher,'usable_node',side_effect=[False,True]):
                node=launcher.install_node(cache,lambda url,out:out.write_bytes(payload))
            self.assertEqual(node.read_bytes(),b'fixture-node-binary')

    def test_checksum_mismatch_stops_before_binary_can_be_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'runtime').mkdir();(root/'runtime/toolchains.json').write_text(json.dumps({'nodeVersion':'22.21.1','artifacts':{'linux-x64':{'sha256':'0'*64,'extension':'tar.gz'}}}));cache=root/'cache';cache.mkdir()
            with patch.object(launcher,'SKILL',root),patch.object(launcher.platform,'system',return_value='Linux'),patch.object(launcher.platform,'machine',return_value='x86_64'),patch.object(launcher,'usable_node',return_value=False),self.assertRaisesRegex(ValueError,'CHECKSUM_MISMATCH'):
                launcher.install_node(cache,lambda url,out:out.write_bytes(self.archive()))
            self.assertFalse((cache/'node-v22.21.1-linux-x64/node').exists())

    def test_launcher_rejects_parent_path_and_does_not_prepare_dependencies(self):
        with self.assertRaisesRegex(ValueError,'INVALID_SKILL_COMMAND'):launcher.main(['--script','../outside.py'])
        self.assertFalse(hasattr(launcher,'ensure_python'))

    def test_host_interpreter_runs_script_without_venv(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(launcher,'usable_node',return_value=True),patch.object(launcher.shutil,'which',return_value='/fixture/node'),patch.object(launcher.subprocess,'run') as run:
            run.return_value.returncode=0
            self.assertEqual(launcher.main(['--cache',tmp,'--script','self_check.py']),0)
            self.assertEqual(run.call_args[0][0][0],sys.executable)
            self.assertEqual(list(Path(tmp).iterdir()),[])

    def test_download_cache_defaults_to_host_cache_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)/'auto-generate-point-report/runtime'
            with patch.dict(launcher.os.environ,{'XDG_CACHE_HOME':tmp}), \
                    patch.object(launcher.shutil,'which',return_value=None), \
                    patch.object(launcher,'install_node',return_value=cache/'node') as install, \
                    patch.object(launcher.subprocess,'run') as run:
                run.return_value.returncode=0
                self.assertEqual(launcher.main(['--script','self_check.py']),0)
                install.assert_called_once_with(cache)
                self.assertTrue(cache.is_dir())
