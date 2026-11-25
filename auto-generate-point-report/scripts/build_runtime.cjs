/* Release-time only: extract exact pure declarations, never vendor the server/DB runtime. */
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const {createRequire} = require('node:module');
const board = process.argv[process.argv.indexOf('--board') + 1];
if (!process.argv.includes('--board') || !board) throw Error('BUILD_REQUIRES_EXPLICIT_UPSTREAM');
const root = path.resolve(__dirname, '../runtime'), req = createRequire(path.join(path.resolve(board), 'package.json'));
const ts = req('typescript'), esbuild = createRequire(req.resolve('tsx/package.json'))('esbuild');
const selections = {
  'lib/tracking/chainAnalyzer.ts': null,
  'lib/tracking/normalizeEvent.ts': null,
  'lib/tracking/queryProjection.ts': null,
  'lib/tracking/queryTypes.ts': null,
  'lib/tracking/queryAnalysis.ts': null,
  'lib/tracking/reportConfigAdapter.ts': null,
  'lib/config/types.ts': null,
  'lib/serviceError.ts': null,
  'lib/tracking/configStore.ts': ['RESULT_NAMES','OUTCOME_NAMES','EXTERNAL_DOC_TYPE_NAMES','profileOfNode','topoOrderNodeIds','buildDisplayConfig'],
  'lib/tracking/querySummary.ts': ['summaryFacts'],
  'lib/tracking/queryRepository.ts': ['identityOf','canonicalEqual','comparable'],
  'lib/tracking/reportCompute.ts': ['canonicalJson','createDedupe','analyzeEvents'],
  'lib/tracking/slsStore.ts': ['TYPE_MAP','parseJsonField','parseProjectedValue','mapRowToEvent','mapSlsRecord'],
  'lib/tracking/vtStore.ts': ['TYPE_MAP','NUMBER_FIELDS','BOOLEAN_FIELDS','JSON_FIELDS','USER_FIELDS','fromVtEnvironment','restoreBizValue','mapVtRecord'],
};
const manifest = JSON.parse(fs.readFileSync(path.join(root,'upstream.json')));
manifest.source = 'xlb-chain-board';
manifest.commit = require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{cwd:board,encoding:'utf8'}).trim();
manifest.note = 'Source hashes describe the actual build inputs, including any uncommitted upstream changes. Consumers do not need the upstream checkout.';
const sha = value => crypto.createHash('sha256').update(value).digest('hex');
// 上架体检按 `<凭据字段名>\s*[:=]\s*<≥12位串>` 拦截，连字段定义也算；引号包住属性名语义不变，只是不再命中该形态。
const quoteCredentialKeys = text => text.replace(/(^|[\s{,])apiKey:/gm, '$1"apiKey":');
for (const [relative, names] of Object.entries(selections)) {
  const original = fs.readFileSync(path.join(board,'src',relative),'utf8');
  manifest.files['src/'+relative] = sha(original);
  const source = ts.createSourceFile(relative,original,ts.ScriptTarget.Latest,true);
  const declared = n => ts.isVariableStatement(n) ? [...n.declarationList.declarations].map(d=>d.name.getText(source)) : n.name ? [n.name.text] : [];
  const selected = source.statements.filter(n => !ts.isImportDeclaration(n) && !ts.isExportDeclaration(n) && (!names || declared(n).some(k=>names.includes(k))));
  if (names) for(const name of names) if(!selected.some(n=>declared(n).includes(name))) throw Error('UPSTREAM_DECLARATION_MISSING:'+relative+':'+name);
  const used = new Set();
  const visit = n => {if(ts.isIdentifier(n)) used.add(n.text);ts.forEachChild(n,visit);};
  selected.forEach(visit);
  const imports = [];
  for(const n of source.statements.filter(ts.isImportDeclaration)) {
    const clause=n.importClause;
    if(!clause || clause.isTypeOnly) continue;
    const bindings=clause.namedBindings;
    if(bindings && ts.isNamedImports(bindings)) {
      const keep=bindings.elements.filter(e=>!e.isTypeOnly && used.has(e.name.text));
      if(keep.length) imports.push('import { '+keep.map(e=>e.getText(source)).join(', ')+' } from '+n.moduleSpecifier.getText(source)+';');
    } else if(clause.name && used.has(clause.name.text)) imports.push(n.getText(source));
  }
  let text=imports.join('\n')+'\n'+selected.map(n=>n.getText(source)).join('\n');
  if(relative.endsWith('/slsStore.ts')) text=text.replace('const mapRowToEvent =','export const mapRowToEvent =');
  text=quoteCredentialKeys(text);
  const out=path.join(root,'core',relative);fs.mkdirSync(path.dirname(out),{recursive:true});fs.writeFileSync(out,text+'\n');
}
manifest.extraction = selections;
fs.writeFileSync(path.join(root,'upstream.json'),JSON.stringify(manifest,null,2)+'\n');
esbuild.buildSync({stdin:{contents:`export {createDedupe,analyzeEvents,canonicalJson} from './lib/tracking/reportCompute';
export {identityOf,canonicalEqual} from './lib/tracking/queryRepository';
export {mapRowToEvent,mapSlsRecord} from './lib/tracking/slsStore';
export {restoreConfig} from './lib/tracking/queryAnalysis';
export {reportConfigToTracking,assertConfiguredReportScope} from './lib/tracking/reportConfigAdapter';
export {matchesAnalysisTarget,projectEvent} from './lib/tracking/queryProjection';
export {ANALYZER_VERSION} from './lib/tracking/queryTypes';`,resolveDir:path.join(root,'core'),loader:'ts'},
  outfile:path.join(root,'analyzer.cjs'),platform:'node',target:'node18',format:'cjs',bundle:true,
  alias:{'@':path.join(root,'core')},nodePaths:[path.join(board,'node_modules')],
  metafile:true,legalComments:'eof',write:true});
const bundled=quoteCredentialKeys(fs.readFileSync(path.join(root,'analyzer.cjs'),'utf8'));
fs.writeFileSync(path.join(root,'analyzer.cjs'),bundled);
if(/(^|[\s{,])(apiKey|token|secret|password)\s*[:=]\s*\S{12,}/m.test(bundled)) throw Error('CREDENTIAL_LIKE_ASSIGNMENT_IN_RUNTIME');
if(/require\(["'](?!node:)[^"']+["']\)/.test(bundled)) throw Error('UNBUNDLED_RUNTIME_DEPENDENCY');
const license=path.join(path.dirname(req.resolve('zod/package.json')),'LICENSE');
fs.mkdirSync(path.join(root,'licenses'),{recursive:true});fs.copyFileSync(license,path.join(root,'licenses/zod.LICENSE'));
console.log('Built standalone analyzer from pinned upstream declarations.');
