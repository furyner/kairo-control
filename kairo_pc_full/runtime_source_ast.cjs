// Read-only, bounded syntax inspection. No execution of supplied source.
"use strict";
const fs=require("node:fs");
const path=require("node:path");
const ts=require(path.resolve(__dirname,"..","node_modules","typescript","lib","typescript.js"));
const input=JSON.parse(fs.readFileSync(0,"utf8"));
const sf=ts.createSourceFile("generated.js",input.source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
const sites=[];let count=0,visited=0,indirect=0,outputBytes=0,budgetExceeded=false;
function candidates(n,budget,depth=0){
 if(!n||depth>32||--budget.left<0)return null;
 if(ts.isStringLiteralLike(n))return n.text.length<=4096?[n.text]:null;
 if(ts.isParenthesizedExpression(n))return candidates(n.expression,budget,depth+1);
 function combine(a,b){
   if(!a||!b||a.length*b.length>32)return null;
   const result=[...new Set(a.flatMap(x=>b.map(y=>x+y)))];
   return result.every(x=>x.length<=4096)?result:null;
 }
 if(ts.isConditionalExpression(n)){
   const a=candidates(n.whenTrue,budget,depth+1),b=candidates(n.whenFalse,budget,depth+1);
   return a&&b&&a.length+b.length<=32?[...new Set([...a,...b])]:null;
 }
 if(ts.isBinaryExpression(n)&&n.operatorToken.kind===ts.SyntaxKind.PlusToken)
   return combine(candidates(n.left,budget,depth+1),candidates(n.right,budget,depth+1));
 if(ts.isTemplateExpression(n)){
   let a=[n.head.text];
   for(const s of n.templateSpans){
     a=combine(combine(a,candidates(s.expression,budget,depth+1)),[s.literal.text]);
     if(!a)return null;
   }
   return a;
 }
 return null;
}
function site(n,kind,arg){
 count++;
 if(sites.length>=1000)return;
 const offset=n.getStart(sf),pos=sf.getLineAndCharacterOfPosition(offset);
 const choices=candidates(arg,{left:128});
 const row={offset,line:pos.line+1,column:pos.character+1,kind,candidates:choices};
 const bytes=Buffer.byteLength(JSON.stringify(row));
 if(outputBytes+bytes>2_000_000){budgetExceeded=true;return;}
 outputBytes+=bytes;sites.push(row);
}
const stack=[sf];
while(stack.length){
 const n=stack.pop();
 if(++visited>200000)break;
 if(ts.isImportDeclaration(n)||ts.isExportDeclaration(n)){
   if(n.moduleSpecifier)site(n,"static",n.moduleSpecifier);
 }
 if(ts.isCallExpression(n)){
   const e=n.expression;
   if(e.kind===ts.SyntaxKind.ImportKeyword)site(n,"dynamic",n.arguments[0]);
   else if(ts.isIdentifier(e)&&e.text==="require")site(n,"require_candidate",n.arguments[0]);
   else if(ts.isPropertyAccessExpression(e)&&e.name.text==="glob"&&ts.isMetaProperty(e.expression)&&e.expression.keywordToken===ts.SyntaxKind.ImportKeyword)site(n,"vite_glob",null);
   else if(ts.isIdentifier(e)&&["eval","Function"].includes(e.text))indirect++;
 }
 if(ts.isNewExpression(n)&&ts.isIdentifier(n.expression)&&n.expression.text==="Function")indirect++;
 const children=[];ts.forEachChild(n,x=>{children.push(x);});for(let i=children.length-1;i>=0;i--)stack.push(children[i]);
}
process.stdout.write(JSON.stringify({sites,count,indirect_code_markers:indirect,syntax_errors:sf.parseDiagnostics.length,truncated:budgetExceeded||stack.length>0||count>sites.length||visited>200000}));
