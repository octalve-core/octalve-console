"use strict";
const fs=require("node:fs"),path=require("node:path");
const root=path.resolve(__dirname,"../src/components/design-system");
const names=["ActionButton.tsx","ActionLink.tsx","Panel.tsx","SectionHeading.tsx","StatusBadge.tsx",
 "EmptyState.tsx","TextField.tsx","SelectField.tsx","TextAreaField.tsx","ConfirmDialog.tsx",
 "ResponsiveTable.tsx","WorkspaceNavTabs.tsx","WorkspaceLayout.tsx","action-styles.ts","index.ts"];
for(const file of names){
 const source=fs.readFileSync(path.join(root,file),"utf8");
 if(!source.trim())throw Error(file+" is empty");
 if(/(?:import|require)\s*(?:\(|[^;]*from\s*)["'][^"']+\.css["']/.test(source))throw Error(file+": CSS imports prohibited");
 if(/\bfetch\s*\(|\baxios\b|\blocalStorage\b/.test(source))throw Error(file+": UI primitives must not perform data/API operations");
}
function requires(file,tokens){
 const content=fs.readFileSync(path.join(root,file),"utf8");
 for(const token of tokens)if(!content.includes(token))throw Error(file+": missing "+token);
}
const configPath=path.resolve(__dirname,"../tailwind.config.ts");
const activeConfig=fs.readFileSync(configPath,"utf8");
// Public site reference: octalve-core/octalve-cloud@5be66c1, src/app/layout.tsx,
// src/app/globals.css and tailwind.config.ts. No bespoke weight or smoothing.
const assert=require("node:assert/strict");
const defaultTheme=require("tailwindcss/defaultTheme");
const theme=require("tailwindcss/resolveConfig")(require("tailwindcss/loadConfig")(configPath)).theme;
const publicSans=["var(--font-inter)",...defaultTheme.fontFamily.sans];
assert.deepEqual(theme.fontFamily.sans,publicSans);
assert.deepEqual(theme.fontFamily.console,publicSans);
for(const key of ["fontWeight","letterSpacing","lineHeight"])
 assert.deepEqual(theme[key],defaultTheme[key],"Public typography scale drift: "+key);
for(const [key,value] of Object.entries(defaultTheme.fontSize))
 assert.deepEqual(theme.fontSize[key],value,"Public font size drift: "+key);
assert.deepEqual(theme.fontSize["console-caption"],defaultTheme.fontSize.xs);
assert.deepEqual(theme.fontSize["console-body"],defaultTheme.fontSize.sm);
const rootLayout=fs.readFileSync(path.resolve(__dirname,"../src/app/layout.tsx"),"utf8");
const globalCss=fs.readFileSync(path.resolve(__dirname,"../src/app/globals.css"),"utf8");
const authCss=fs.readFileSync(path.resolve(__dirname,"../src/features/auth/components/AuthLayout.module.css"),"utf8");
assert.match(rootLayout,/className="font-sans font-normal"/);
assert.match(rootLayout,/weight:\s*"variable"/);
assert.match(rootLayout,/variable:\s*"--font-inter"/);
assert.match(globalCss,/font-synthesis-weight:\s*none/);
assert.doesNotMatch(globalCss,/font-(?:family|weight|size|smoothing)\s*:|letter-spacing\s*:|line-height\s*:/);
assert.doesNotMatch(authCss,/font-weight:\s*450\b/);
if(fs.existsSync(path.resolve(__dirname,"../tailwind.config.js")))throw Error("Batch 8: duplicate Tailwind config must not return");
for(const token of ["#0064E0","#0052B8","#071425","#64748B","#000A16","#F8FAFC","#E5EBF3"]){
 if(!activeConfig.includes(token))throw Error("Canonical TypeScript Tailwind brand token missing: "+token);
}
for(const required of ['"bg-console-primary"','"text-console-ink"','"border-console-line"','"min-h-36"']){
 if(!activeConfig.includes(required))throw Error("Unregistered foundation Tailwind safelist token "+required);
}
requires("action-styles.ts",["bg-console-primary","hover:bg-console-hover","focus-visible:ring-console-primary","h-12"]);
requires("TextField.tsx",["useId","htmlFor={controlId}","aria-invalid","aria-describedby","min-h-12"]);
requires("SelectField.tsx",["useId","htmlFor={controlId}","aria-invalid","options.map","min-h-12"]);
requires("TextAreaField.tsx",["useId","htmlFor={controlId}","aria-invalid","min-h-36"]);
requires("ConfirmDialog.tsx",["showModal()","onCancel","aria-labelledby","onConfirm"]);
requires("ResponsiveTable.tsx",["md:hidden","md:block",'scope="col"',"getRowKey(row)"]);
requires("WorkspaceNavTabs.tsx",["aria-current","overflow-x-auto","min-h-11","focus-visible:ring-console-primary","href={tab.href}"]);
requires("WorkspaceLayout.tsx",["max-w-console-content","px-page-gutter","md:py-section-lg"]);

if(process.argv.includes("--built")){
 const dir=path.resolve(__dirname,"../.next/static");
 const css=[];
 function walk(folder){if(!fs.existsSync(folder))return;for(const e of fs.readdirSync(folder,{withFileTypes:true})){
  const name=path.join(folder,e.name);if(e.isDirectory())walk(name);else if(name.endsWith(".css"))css.push(name);
 }}
 walk(dir);if(!css.length)throw Error("No generated Tailwind stylesheets");
 const output=css.map(p=>fs.readFileSync(p,"utf8")).join("\n");
 for(const selector of [".bg-console-primary",".text-console-ink",".border-console-line",".min-h-36"])
  if(!output.includes(selector))throw Error("Missing built Tailwind class "+selector);
}
console.log("PASS: Console design-system source and emitted Tailwind utilities");
