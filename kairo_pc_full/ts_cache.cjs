"use strict";
// Parse supplied source text only. No execution of indexed project modules.
const fs=require("node:fs"),path=require("node:path");
const ts=require(path.resolve(__dirname,"..","node_modules","typescript","lib","typescript.js"));
const input=JSON.parse(fs.readFileSync(0,"utf8"));
const results=[];
for(const f of input){
 const sf=ts.createSourceFile(f.path,f.source,ts.ScriptTarget.Latest,true);
 const symbols=[],imports=[],errors=[];let ns=0,ni=0;
 const line=n=>sf.getLineAndCharacterOfPosition(n.getStart(sf)).line+1;
 function walk(n,scope){
   const name=n.name&&ts.isIdentifier(n.name)?n.name.text:null;
   let kind=null;
   if(ts.isFunctionDeclaration(n))kind="function";
   else if(ts.isClassDeclaration(n))kind="class";
   else if(ts.isInterfaceDeclaration(n))kind="interface";
   else if(ts.isTypeAliasDeclaration(n))kind="type";
   else if(ts.isEnumDeclaration(n))kind="enum";
   else if(ts.isMethodDeclaration(n))kind="method";
   else if(ts.isVariableDeclaration(n)&&n.initializer&&(ts.isArrowFunction(n.initializer)||ts.isFunctionExpression(n.initializer)))kind="function_variable";
   if(kind&&name){
      scope=[...scope,name];
      if(name.length<=200)ns++;
      if(name.length<=200&&symbols.length<3000)symbols.push({name,qualified:scope.join("."),kind,line:line(n),end_line:sf.getLineAndCharacterOfPosition(n.getEnd()).line+1});
   }
   let m=null;
   if(ts.isImportDeclaration(n)||ts.isExportDeclaration(n))m=n.moduleSpecifier;
   if(ts.isImportEqualsDeclaration(n)&&ts.isExternalModuleReference(n.moduleReference))m=n.moduleReference.expression;
   if(ts.isImportTypeNode(n)&&ts.isLiteralTypeNode(n.argument))m=n.argument.literal;
   if(ts.isCallExpression(n)&&(n.expression.kind===ts.SyntaxKind.ImportKeyword||(ts.isIdentifier(n.expression)&&n.expression.text==="require"))&&n.arguments.length===1)m=n.arguments[0];
   if(m&&ts.isStringLiteralLike(m)){
      ni++;
      if(imports.length<1000)imports.push({module:m.text,line:line(n)});
   }
   ts.forEachChild(n,c=>walk(c,scope));
 }
 walk(sf,[]);
 for(const d of (sf.parseDiagnostics||[]).slice(0,50))errors.push({code:d.code,line:sf.getLineAndCharacterOfPosition(d.start||0).line+1});
 results.push({symbols,imports,errors,symbols_total:ns,imports_total:ni,error_count:(sf.parseDiagnostics||[]).length,truncated:ns>symbols.length||ni>imports.length});
}
process.stdout.write(JSON.stringify(results));
