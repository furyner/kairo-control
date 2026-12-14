// Local AST parser. The input files are parsed as text, not loaded as modules.
"use strict";
const fs=require("node:fs");
const path=require("node:path");
const ts=require(path.resolve(__dirname,"..","node_modules","typescript","lib","typescript.js"));
const input=JSON.parse(fs.readFileSync(0,"utf8"));
const symbols=[],imports=[],errors=[],files=[];
let symbol_count=0,import_count=0,error_count=0;
const q=input.query.toLowerCase(),limit=input.limit;
const graphOnly=input.graphOnly===true;
const graphImportLimit=30000;
let graphImportBytes=0;
const computedExamples=[];
const graphImportByteLimit=8_000_000;
for(const f of input.files){
 const sf=ts.createSourceFile(f.path,f.source,ts.ScriptTarget.Latest,true);
 let ns=0,ni=0,unknown=0;
 function line(n){return sf.getLineAndCharacterOfPosition(n.getStart(sf)).line+1;}
 function symbol(n,name,kind,scope){
   if(!name||name.length>200)return;
   ns++;
   const qualified=[...scope,name].join(".");
   if(q&&!qualified.toLowerCase().includes(q))return;
   symbol_count++;
   if(symbols.length<limit)symbols.push({path:f.path,name,qualified,kind,line:line(n),end_line:sf.getLineAndCharacterOfPosition(n.getEnd()).line+1});
 }
 // Bounded AST-only string folding. No bindings, calls, coercion or evaluation.
 function constantString(n,budget,depth=0){
   if(!n||depth>32||--budget.left<0)return null;
   if(ts.isStringLiteralLike(n))return n.text.length<=4096?n.text:null;
   if(ts.isParenthesizedExpression(n))return constantString(n.expression,budget,depth+1);
   if(ts.isBinaryExpression(n)&&n.operatorToken.kind===ts.SyntaxKind.PlusToken){
     const a=constantString(n.left,budget,depth+1),b=constantString(n.right,budget,depth+1);
     return a!==null&&b!==null&&a.length+b.length<=4096?a+b:null;
   }
   if(ts.isTemplateExpression(n)){
     let value=n.head.text;
     for(const span of n.templateSpans){
       const part=constantString(span.expression,budget,depth+1);
       if(part===null||value.length+part.length+span.literal.text.length>4096)return null;
       value+=part+span.literal.text;
     }
     return value;
   }
   return null;
 }
 function unknownImport(n,kind,detail={}){
   unknown++;
   if(computedExamples.length<300)computedExamples.push({path:f.path,line:line(n),offset:n.getStart(sf),kind,...detail});
 }
 function imp(n,m,fold=false){
   if(!m)return;
   let text=ts.isStringLiteralLike(m)?m.text:null;
   if(text===null&&graphOnly&&fold)text=constantString(m,{left:128});
   if(text===null){
     if(graphOnly&&fold){
       let runtime_kind="unknown";
       if(ts.isBinaryExpression(m)&&m.operatorToken.kind===ts.SyntaxKind.PlusToken&&ts.isStringLiteralLike(m.left)&&m.left.text.startsWith("data:"))runtime_kind="data_url_expression";
       if(ts.isIdentifier(m)){
         // Only identify a directly preceding immutable local declaration; no evaluation.
         let st=n;
         while(st.parent&&!ts.isStatement(st))st=st.parent;
         // Other scopes/branches are intentionally not inferred.
         // A direct try block can refer to a declaration immediately before it.
         // Refuse this classification if a local declaration shadows the name.
         if(st.parent&&ts.isBlock(st.parent)&&st.parent.parent&&ts.isTryStatement(st.parent.parent)&&st.parent.parent.tryBlock===st.parent){
           const shadow=st.parent.statements.some(x=>ts.isVariableStatement(x)&&x.declarationList.declarations.some(d=>ts.isIdentifier(d.name)&&d.name.text===m.text));
           if(!shadow)st=st.parent.parent;
         }
         if(st.parent&&ts.isBlock(st.parent)){
           const i=st.parent.statements.indexOf(st);
           for(const prior of st.parent.statements.slice(0,Math.max(i,0))){
             if(!ts.isVariableStatement(prior)||!(prior.declarationList.flags&ts.NodeFlags.Const))continue;
             for(const d of prior.declarationList.declarations){
               const v=d.initializer;
               if(ts.isIdentifier(d.name)&&d.name.text===m.text&&v&&ts.isCallExpression(v)&&ts.isPropertyAccessExpression(v.expression)&&ts.isIdentifier(v.expression.expression)&&v.expression.expression.text==="URL"&&v.expression.name.text==="createObjectURL")runtime_kind="object_url_expression_candidate";
             }
           }
         }
       }
       unknownImport(n,"computed_import",{runtime_kind});
     }
     return;
   }
   ni++;
   if(q&&!text.toLowerCase().includes(q))return;
   import_count++;
   if(graphOnly){
     const bytes=Buffer.byteLength(f.path)+Buffer.byteLength(text)+64;
     if(imports.length<graphImportLimit&&text.length<=4096&&graphImportBytes+bytes<=graphImportByteLimit){
       imports.push({path:f.path,module:text,line:line(n)});
       graphImportBytes+=bytes;
     }
   } else if(imports.length<limit)imports.push({path:f.path,module:Array.from(text).slice(0,240).join(""),line:line(n)});
 }
 function walk(n,scope){
   let name=n.name&&ts.isIdentifier(n.name)?n.name.text:null,kind=null;
   if(ts.isFunctionDeclaration(n))kind="function";
   else if(ts.isClassDeclaration(n))kind="class";
   else if(ts.isInterfaceDeclaration(n))kind="interface";
   else if(ts.isTypeAliasDeclaration(n))kind="type";
   else if(ts.isEnumDeclaration(n))kind="enum";
   else if(ts.isMethodDeclaration(n))kind="method";
   else if(ts.isVariableDeclaration(n)&&n.initializer&&(ts.isArrowFunction(n.initializer)||ts.isFunctionExpression(n.initializer)))kind="function_variable";
   if(kind&&name){symbol(n,name,kind,scope);scope=[...scope,name];}
   if(ts.isImportDeclaration(n)||ts.isExportDeclaration(n))imp(n,n.moduleSpecifier);
   if(ts.isImportEqualsDeclaration(n)&&ts.isExternalModuleReference(n.moduleReference))imp(n,n.moduleReference.expression);
   if(ts.isImportTypeNode(n)&&ts.isLiteralTypeNode(n.argument))imp(n,n.argument.literal);
   if(ts.isCallExpression(n)){
     const e=n.expression, dynamic=e.kind===ts.SyntaxKind.ImportKeyword;
     const requireCall=ts.isIdentifier(e)&&e.text==="require";
     if(dynamic||requireCall){
       if(graphOnly){
         if(n.arguments.length===1||(dynamic&&n.arguments.length===2))imp(n,n.arguments[0],true);
         else unknownImport(n,"unsupported_import_arguments");
       }else if(n.arguments.length===1)imp(n,n.arguments[0]);
     }
     if(graphOnly&&ts.isPropertyAccessExpression(e)&&e.name.text==="glob"&&ts.isMetaProperty(e.expression)&&e.expression.keywordToken===ts.SyntaxKind.ImportKeyword&&e.expression.name.text==="meta"){
       const a=n.arguments[0],o=n.arguments[1];
       const patterns=a&&ts.isStringLiteralLike(a)?[a.text]:a&&ts.isArrayLiteralExpression(a)&&a.elements.every(ts.isStringLiteralLike)?a.elements.map(x=>x.text):null;
       let options_supported=n.arguments.length>=1&&n.arguments.length<=2;
       if(o){
         options_supported=options_supported&&ts.isObjectLiteralExpression(o)&&o.properties.every(p=>{
           if(!ts.isPropertyAssignment(p)||!ts.isIdentifier(p.name))return false;
           const k=p.name.text,v=p.initializer;
           if(k==="eager")return v.kind===ts.SyntaxKind.TrueKeyword||v.kind===ts.SyntaxKind.FalseKeyword;
           if(k==="query")return ts.isStringLiteralLike(v)&&["?raw","?url","?no-inline"].includes(v.text);
           if(k==="import")return ts.isStringLiteralLike(v)&&v.text==="default";
           return false;
         });
       }
       unknownImport(n,"vite_glob",{patterns:patterns&&patterns.length<=32&&patterns.every(x=>x.length<=512)?patterns:null,options_supported:!!options_supported});
     }
   }
   ts.forEachChild(n,c=>walk(c,scope));
 }
 walk(sf,[]);
 for(const d of sf.parseDiagnostics||[]){
   error_count++;
   if(errors.length<50)errors.push({path:f.path,code:d.code,line:sf.getLineAndCharacterOfPosition(d.start||0).line+1});
 }
 files.push({path:f.path,symbols:ns,imports:ni,syntax_errors:(sf.parseDiagnostics||[]).length,...(graphOnly?{computed_imports_unresolved:unknown}:{})});
}
process.stdout.write(JSON.stringify({parser_version:ts.version,...(graphOnly?{computed_examples:computedExamples}:{}),files:graphOnly?files:files.slice(0,limit),files_scanned:files.length,symbols,imports,errors,error_count,symbol_matches:symbol_count,import_matches:import_count,results_truncated:symbol_count>symbols.length||import_count>imports.length||(!graphOnly&&files.length>limit)}));
