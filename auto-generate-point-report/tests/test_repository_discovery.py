import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]/'scripts'))
from discover_repositories import discover
from repository_context import validate_repositories


class RepositoryDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
        self.dictionary=self.root/'dictionary.json'
        self.dictionary.write_text(json.dumps({'nodes':[{'nodeKey':'quality_report','name':'商品自检自查','pages':[{'platform':'pc','pageCode':'qualityOrder'},{'platform':'rn','pageCode':'qualityReportAdd'}]}]}))
        self.pc=self.make('pc','web',"export const route='qualityOrder';\n", "export const api='quality_report';\n")
        self.rn=self.make('mobile','mobile',"export const page='qualityReportAdd';\n", "export const api='quality_report';\n",True)
        self.make('quality_report-name-only','unrelated','export const nothing=1;','export const unrelated=2;')
        (self.pc/'node_modules').mkdir();(self.pc/'node_modules/fake.ts').write_text('quality_report secret')

    def tearDown(self):self.tmp.cleanup()

    def make(self,folder,name,route,api,rn=False):
        repo=self.root/folder;repo.mkdir();(repo/'package.json').write_text(json.dumps({'name':name,'dependencies':{'react-native':'x'} if rn else {}}))
        (repo/'route.ts').write_text(route);(repo/'api.ts').write_text(api);return repo

    def write_context(self,result,status='confirmed'):
        out=self.root/'out';out.mkdir(exist_ok=True);(out/'repository-discovery.json').write_text(json.dumps(result))
        (out/'scope.snapshot.json').write_text(json.dumps({'scope':{'nodeKeys':['quality_report']}}))
        platforms=[]
        for platform,path in [('pc',self.pc),('rn',self.rn)]:
            candidate=next(c for c in result['candidates'] if c['path']==str(path))
            refs=[{'file':name,'kind':kind,'symbol':symbol,'sha256':hashlib.sha256((path/name).read_bytes()).hexdigest()} for name,kind,symbol in [('route.ts','route','qualityOrder' if platform=='pc' else 'qualityReportAdd'),('api.ts','api','quality_report')]]
            platforms.append({'platform':platform,'status':status,'reason':'路由与业务接口已核实，部署未知','repositories':[{'candidateId':candidate['id'],'evidence':refs}] if status=='confirmed' else []})
        selection={'schemaVersion':1,'nodeKey':'quality_report','discoveryDigest':hashlib.sha256((out/'repository-discovery.json').read_bytes()).hexdigest(),'platforms':platforms}
        (out/'repository-selection.json').write_text(json.dumps(selection));return out,selection

    def test_finds_multiple_platforms_but_not_repository_name_only(self):
        result=discover(self.dictionary,'quality_report',[self.root])
        self.assertEqual({c['path'] for c in result['candidates']},{str(self.pc),str(self.rn)})
        self.assertEqual(result['expectedPlatforms'],['pc','rn'])
        self.assertTrue(result['selectionRequired'])
        for candidate in result['candidates']:
            self.assertTrue(all('node_modules' not in e['file'] for e in candidate['evidence']))
        out,_=self.write_context(result);validate_repositories(out)

    def test_missing_platform_and_stale_source_rejected(self):
        result=discover(self.dictionary,'quality_report',[self.root]);out,selection=self.write_context(result)
        selection['platforms'].pop();(out/'repository-selection.json').write_text(json.dumps(selection))
        with self.assertRaises(ValueError):validate_repositories(out)
        out,_=self.write_context(result);(self.pc/'api.ts').write_text('changed')
        with self.assertRaises(ValueError):validate_repositories(out)

    def test_cache_revalidated_and_unavailable_is_explicit(self):
        mapping=self.root/'map.json';mapping.write_text(json.dumps({'schemaVersion':1,'nodes':{'quality_report':[str(self.pc)]}}))
        result=discover(self.dictionary,'quality_report',mapping=mapping)
        self.assertEqual(result['candidates'][0]['origin'],'mapping')
        (self.pc/'route.ts').write_text('no route');(self.pc/'api.ts').write_text('no node')
        result=discover(self.dictionary,'quality_report',mapping=mapping);self.assertEqual(result['status'],'not-found')
        result['expectedPlatforms']=['pc']
        out=self.root/'limited';out.mkdir();(out/'repository-discovery.json').write_text(json.dumps(result));(out/'scope.snapshot.json').write_text(json.dumps({'scope':{'nodeKeys':['quality_report']}}))
        (out/'repository-selection.json').write_text(json.dumps({'schemaVersion':1,'nodeKey':'quality_report','discoveryDigest':hashlib.sha256((out/'repository-discovery.json').read_bytes()).hexdigest(),'platforms':[{'platform':'pc','status':'unavailable','repositories':[],'reason':'缓存仓库无匹配代码'}]}))
        validate_repositories(out)

    def test_rejects_single_name_clue_and_whole_home_scan(self):
        result=discover(self.dictionary,'quality_report',[self.root]);out,selection=self.write_context(result)
        selection['platforms'][0]['repositories'][0]['evidence'].pop();(out/'repository-selection.json').write_text(json.dumps(selection))
        with self.assertRaises(ValueError):validate_repositories(out)
        with self.assertRaises(ValueError):discover(self.dictionary,'quality_report',[Path.home()])

    def test_home_alias_cannot_bypass_the_whole_home_scan_guard(self):
        from unittest.mock import patch
        from discover_repositories import roots_to_repos
        home=self.root/'actual-home';home.mkdir();alias=self.root/'home-alias';alias.symlink_to(home,target_is_directory=True)
        with patch('discover_repositories.Path.home',return_value=alias):
            with self.assertRaises(ValueError):roots_to_repos([home],[])
            with self.assertRaises(ValueError):roots_to_repos([], [home])
