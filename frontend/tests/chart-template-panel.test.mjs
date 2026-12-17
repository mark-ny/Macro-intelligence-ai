import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import ts from "typescript";

const parse=name=>ts.createSourceFile(name,readFileSync(new URL("../src/app/ict-workspace/"+name,import.meta.url),"utf8"),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
function find(root,predicate){
 const found=[];
 function visit(node){if(predicate(node))found.push(node);ts.forEachChild(node,visit)}
 visit(root);return found;
}
test("only one account template panel is mounted by an explicit toolbar toggle",()=>{
 const chart=parse("NativeChart.tsx");
 const mounts=find(chart,n=>ts.isJsxSelfClosingElement(n)&&n.tagName.getText(chart)==="ChartTemplates");
 assert.equal(mounts.length,1);
 let ancestor=mounts[0].parent,guarded=false;
 while(ancestor){
  if(ts.isBinaryExpression(ancestor)&&ancestor.operatorToken.kind===ts.SyntaxKind.AmpersandAmpersandToken&&ancestor.left.getText(chart)==="templatesOpen")guarded=true;
  ancestor=ancestor.parent;
 }
 assert.ok(guarded,"cloud template UI must not mount on live chart renders unless opened");
 assert.match(chart.getFullText(),/\[templatesOpen,setTemplatesOpen\]=useState\(false\)/);
 assert.match(chart.getFullText(),/aria-expanded=\{templatesOpen\}/);
});
test("template content has no independent persistent accordion",()=>{
 const panel=parse("ChartTemplates.tsx");
 assert.equal(find(panel,n=>ts.isJsxOpeningElement(n)&&n.tagName.getText(panel)==="details").length,0);
});
