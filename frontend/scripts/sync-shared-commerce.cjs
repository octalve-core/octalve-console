"use strict";
const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto");
const root=path.resolve(__dirname,".."),lockPath=path.join(root,"shared-commerce.lock.json");
const source="octalve-core/octalve-cloud";
const files=["CommerceUI.tsx","DomainPicker.tsx","domain-picker-model.ts","types.ts","PublishedPackageCard.tsx","DomainCommerce.tsx","hosting-offers.ts","CloudLoader.tsx"];
const assets=["octalve-cloud-loader.gif","octalve-cloud-loader.svg"];
const groups=[
 {key:"files",names:files,from:"src/features/cloud/commerce",to:"src/components/shared-commerce"},
 {key:"assets",names:assets,from:"public/branding",to:"public/branding"},
];
const blobId=bytes=>crypto.createHash("sha1").update("blob "+bytes.length+"\0").update(bytes).digest("hex");
function check(){
 const lock=JSON.parse(fs.readFileSync(lockPath,"utf8"));
 if(lock.source!==source||!/^[a-f0-9]{40}$/.test(lock.revision))throw Error("Invalid shared source lock");
 for(const group of groups){
  if(!lock[group.key]||Object.keys(lock[group.key]).sort().join()!==[...group.names].sort().join())throw Error("Invalid shared "+group.key+" lock");
  for(const name of group.names){
   const bytes=fs.readFileSync(path.join(root,group.to,name));
   if(blobId(bytes)!==lock[group.key][name])throw Error("Shared commerce drift: "+name);
  }
 }
 console.log("PASS shared commerce source and branding assets "+lock.revision);
}
async function sync(revision){
 if(!/^[a-f0-9]{40}$/.test(revision||""))throw Error("Supply an exact reviewed storefront commit SHA");
 const lock={source,revision,files:{},assets:{}};
 const downloads=await Promise.all(groups.flatMap(group=>group.names.map(async name=>{
  const url="https://api.github.com/repos/"+source+"/contents/"+group.from+"/"+name+"?ref="+revision;
  const r=await fetch(url,{headers:{Accept:"application/vnd.github+json"},redirect:"error",signal:AbortSignal.timeout(15000)});
  if(!r.ok)throw Error("Source fetch failed "+name);
  const data=await r.json();
  if(data.encoding!=="base64"||typeof data.content!=="string")throw Error("Invalid source "+name);
  const bytes=Buffer.from(data.content,"base64");
  if(blobId(bytes)!==data.sha)throw Error("Git blob integrity failed "+name);
  lock[group.key][name]=data.sha;
  return [path.join(root,group.to,name),bytes];
 })));
 for(const [file,bytes] of downloads){fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,bytes);}
 fs.writeFileSync(lockPath,JSON.stringify(lock,null,2)+"\n");
 check();
}
if(process.argv[2]==="--check")check();else if(process.argv[2]==="--sync")sync(process.argv[3]).catch(e=>{console.error(e.message);process.exitCode=1;});else throw Error("Use --check or --sync <reviewed SHA>");
