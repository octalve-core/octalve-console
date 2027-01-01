"use strict";
/* Verify the approved decorative sculpture and the original, shared official logo. */
const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto");
const frontend=path.resolve(__dirname,"..");
const asset=path.join(frontend,"public/branding/octalve-auth-sculpture.webp");
const style=fs.readFileSync(path.join(frontend,"src/features/auth/components/AuthLayout.module.css"),"utf8");
const presentation=fs.readFileSync(path.join(frontend,"src/features/auth/components/AuthAppearance.tsx"),"utf8");
if(!fs.existsSync(asset))throw Error("User-approved Cloud sculpture missing");
const bytes=fs.readFileSync(asset);
if(bytes.length!==82706)throw Error("Approved optimized sculpture changed");
if(bytes.toString("ascii",0,4)!=="RIFF"||bytes.toString("ascii",8,12)!=="WEBP"||bytes.readUInt32LE(4)!==bytes.length-8)
 throw Error("Invalid WebP container");
if(bytes.toString("ascii",12,16)!=="VP8X"||(bytes[20]&16)===0)throw Error("Sculpture must preserve alpha transparency");
const sha=crypto.createHash("sha1").update("blob "+bytes.length+"\0").update(bytes).digest("hex");
if(sha!=="274489a6d17f0f0f3ebe6ba6f877227000472522")throw Error("Sculpture differs from qualified asset");
for(const token of ['src="/branding/octalve-auth-sculpture.webp"','alt=""','width={960}','height={960}','data-auth-theme={background}','useState<Background>("dark")','bg-[#07111f]','bg-white','max-[750px]:flex-none','type="button"','preferenceKey="octalve.auth.background"']){
 if(!presentation.includes(token))throw Error("Artwork presentation contract lost: "+token);
}
if((style+presentation).includes("data:image/")||(style+presentation).includes("octalve-auth-background.webp"))
 throw Error("Old or inline scenery returned");
if(/\bfetch\s*\(|axios\.|authApi\.|clientApi\.|document\.cookie|sessionStorage/.test(presentation))
 throw Error("Appearance must not acquire authentication or API authority");
const logo=path.join(frontend,"public/branding/octalve-cloud-logo.png");
if(!fs.existsSync(logo))throw Error("Dashboard/auth Cloud logo missing");
const logoSrc=fs.readFileSync(path.join(frontend,"src/components/branding/CloudBrandLogo.tsx"),"utf8");
if(!logoSrc.includes('"/branding/octalve-cloud-logo.png"'))throw Error("Auth logo diverged from dashboard");
console.log("PASS: exact 82,706-byte alpha WebP, dark default, light option, scoped responsive artwork and shared official logo.");
