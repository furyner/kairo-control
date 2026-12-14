"use strict";
// Local static resolution. No loading or executing project modules/configuration.
const fs=require("node:fs"), path=require("node:path");
const ts=require(path.resolve(__dirname,"..","node_modules","typescript","lib","typescript.js"));
const input=JSON.parse(fs.readFileSync(0,"utf8"));
const root=path.resolve(input.projectRoot);
const prefix=root.toLowerCase()+path.sep;
const inside=p=>{const q=path.resolve(p).toLowerCase();return q===root.toLowerCase()||q.startsWith(prefix);};
let probes=0, reads=0;
const memo=new Map();
function check(p){
 p=path.resolve(p);
 if(!inside(p))return null;
 if(memo.has(p))return memo.get(p);
 if(++probes>100000)throw Error("resolution probe budget");
 let value=null;
 try{
   if(p!==root){const parent=check(path.dirname(p));if(!parent||!parent.isDirectory())return null;}
   const st=fs.lstatSync(p);
   if(!st.isSymbolicLink()&&inside(fs.realpathSync.native(p)))value=st;
 }catch(e){if(e.code!=="ENOENT"&&e.code!=="ENOTDIR")throw e;}
 memo.set(p,value);return value;
}
function fileExists(p){return !!check(p)?.isFile();}
function directoryExists(p){return !!check(p)?.isDirectory();}
function readFile(p){
 if(!/^(?:package\.json|tsconfig\.json)$/i.test(path.basename(p)))return undefined;
 const s=check(p);if(!s?.isFile()||s.size>1024*1024)return undefined;
 if(++reads>2000)throw Error("manifest read budget");
 const b=fs.readFileSync(p);if(b.length!==s.size)throw Error("manifest changed");
 return b.toString("utf8");
}
const configPath=path.join(root,"tsconfig.json");
const raw=readFile(configPath);
if(raw===undefined)throw Error("tsconfig missing");
const parsed=ts.parseConfigFileTextToJson(configPath,raw);
if(parsed.error||parsed.config.extends)throw Error("invalid or extended tsconfig not supported");
const converted=ts.convertCompilerOptionsFromJson(parsed.config.compilerOptions||{},root,configPath);
if(converted.errors.length)throw Error("invalid compiler options");
const options={...converted.options,allowJs:true};
const host={fileExists,directoryExists,readFile,getCurrentDirectory:()=>root,realpath:p=>path.resolve(p),useCaseSensitiveFileNames:()=>false};
const cache=ts.createModuleResolutionCache(root,s=>s.toLowerCase(),options);
const querySet=new Set(["raw","url","worker","sharedworker","worker&inline","sharedworker&inline"]);
const rel=p=>path.relative(root,p).split(path.sep).join("/");
// Verify the known static Vite virtual-provider pattern without executing config.
function parseFile(relative){
 const f=path.resolve(root,relative), st=check(f);
 if(!st?.isFile()||st.size>1024*1024)return null;
 const b=fs.readFileSync(f);
 if(b.length!==st.size)return null;
 const sf=ts.createSourceFile(f,b.toString("utf8"),ts.ScriptTarget.Latest,true);
 return sf.parseDiagnostics.length?null:sf;
}
function virtualProvider(mod){
 // Explicitly supported local contract. Unknown plugins remain unresolved.
 if(mod!=="virtual:indicator-manifest")return null;
 const provider="scripts/indicator-manifest-plugin.mjs";
 const sf=parseFile(provider), conf=parseFile("vite.config.ts");
 if(!sf||!conf)return null;
 const name=n=>n&&ts.isIdentifier(n)?n.text:null;
 const str=n=>n&&ts.isStringLiteral(n)?n.text:null;
 let id=false,resolved=false,plugin=false,registered=false,imported=false;
 for(const st of sf.statements){
   if(ts.isVariableStatement(st)&&(st.declarationList.flags&ts.NodeFlags.Const)){
     for(const d of st.declarationList.declarations){
       if(name(d.name)==="ID"&&str(d.initializer)===mod)id=true;
       const v=d.initializer;
       if(name(d.name)==="RESOLVED"&&v&&ts.isBinaryExpression(v)&&v.operatorToken.kind===ts.SyntaxKind.PlusToken&&str(v.left)==="\0"&&name(v.right)==="ID")resolved=true;
     }
   }
   if(ts.isFunctionDeclaration(st)&&name(st.name)==="indicatorManifest"&&st.modifiers?.some(m=>m.kind===ts.SyntaxKind.ExportKeyword)){
     const body=st.body?.statements;
     const obj=body?.length===1&&ts.isReturnStatement(body[0])?body[0].expression:null;
     if(!obj||!ts.isObjectLiteralExpression(obj))continue;
     const resolve=obj.properties.find(p=>ts.isMethodDeclaration(p)&&name(p.name)==="resolveId");
     const load=obj.properties.find(p=>ts.isMethodDeclaration(p)&&name(p.name)==="load");
     const rt=resolve?.body?.statements;
     const exp=rt?.length===1&&ts.isReturnStatement(rt[0])?rt[0].expression:null;
     const c=exp&&ts.isConditionalExpression(exp)?exp.condition:null;
     const lp=load?.body?.statements?.[0];
     const lc=lp&&ts.isIfStatement(lp)?lp.expression:null;
     const returned=load?.body?.statements?.at(-1);
     if(c&&ts.isBinaryExpression(c)&&c.operatorToken.kind===ts.SyntaxKind.EqualsEqualsEqualsToken&&name(c.left)==="id"&&name(c.right)==="ID"&&name(exp.whenTrue)==="RESOLVED"&&exp.whenFalse.kind===ts.SyntaxKind.NullKeyword&&name(resolve.parameters[0]?.name)==="id"&&lc&&ts.isBinaryExpression(lc)&&lc.operatorToken.kind===ts.SyntaxKind.ExclamationEqualsEqualsToken&&name(lc.left)==="id"&&name(lc.right)==="RESOLVED"&&name(load.parameters[0]?.name)==="id"&&returned&&ts.isReturnStatement(returned)&&returned.expression&&ts.isTemplateExpression(returned.expression))plugin=true;
   }
 }
 for(const st of conf.statements){
   if(ts.isImportDeclaration(st)&&str(st.moduleSpecifier)==="./"+provider){
     const b=st.importClause?.namedBindings;
     imported=!!(b&&ts.isNamedImports(b)&&b.elements.some(e=>name(e.name)==="indicatorManifest"&&!e.propertyName));
   }
 }
 function walk(n){
   if(ts.isPropertyAssignment(n)&&name(n.name)==="plugins"&&ts.isArrayLiteralExpression(n.initializer)){
     if(n.initializer.elements.some(e=>ts.isCallExpression(e)&&name(e.expression)==="indicatorManifest"&&e.arguments.length===0))registered=true;
   }
   ts.forEachChild(n,walk);
 }
 // Only inspect the exported Vite configuration expression.
 for(const st of conf.statements)if(ts.isExportAssignment(st))walk(st.expression);
 return id&&resolved&&plugin&&imported&&registered?provider:null;
}
const virtualCache=new Map();
const output=[];
for(const row of input.rows){
 let mod=row.module, query="";
 const q=mod.indexOf("?");
 if(q>=0&&querySet.has(mod.slice(q+1))){query=mod.slice(q+1);mod=mod.slice(0,q);}
 const source=path.resolve(root,input.sourceDir,row.path);
 let dest=null, status="unresolved_external",method=null;
 if(!inside(source)||!fileExists(source))status="invalid_source";
 else if(mod.startsWith("virtual:")){
   if(!virtualCache.has(mod))virtualCache.set(mod,virtualProvider(mod));
   const provider=virtualCache.get(mod);
   if(provider){dest=path.join(root,provider);method="static_virtual_provider";}
   else status="virtual_unverified";
 }
 else if(mod.startsWith("node:"))status="builtin_unverified";
 else if(mod.startsWith("./")||mod.startsWith("../")){
   const exact=path.resolve(path.dirname(source),mod);
   if(!inside(exact))status="outside_project";
   else if(fileExists(exact)){dest=exact;method="explicit_file";}
 }
 if(!dest&&status==="unresolved_external"){
   let resolved=ts.resolveModuleName(mod,source,options,host,cache).resolvedModule;
   // Vite allows extensionless worker entrypoints through package wildcard exports.
   // Retry with .js using the same compiler/exports resolver, not a direct path guess.
   if(query.includes("worker")&&(!resolved||/\.d\.[cm]?ts$/i.test(resolved.resolvedFileName))){
     const candidate=ts.resolveModuleName(mod+".js",source,options,host,cache).resolvedModule;
     if(candidate&&!/\.d\.[cm]?ts$/i.test(candidate.resolvedFileName))resolved=candidate;
   }
   if(resolved&&inside(resolved.resolvedFileName)&&fileExists(resolved.resolvedFileName)){
     dest=resolved.resolvedFileName;method="typescript_module_resolution";
   }
 }
 if(dest){
   // Worker URLs need executable source, not a type declaration.
   if(query.includes("worker")&&/\.d\.[cm]?ts$/i.test(dest)){dest=null;status="worker_runtime_unverified";}
   else status=method==="explicit_file"?"external_file_resolved":method==="static_virtual_provider"?"virtual_provider_resolved":"external_module_resolved";
 }
 output.push({path:row.path,module:row.module,line:row.line,status,method,target:dest?rel(dest):null});
}
process.stdout.write(JSON.stringify({rows:output,probes,manifestReads:reads,compilerVersion:ts.version,config:"tsconfig.json"}));
