"use client";
export type NameserverOptions={custom:boolean;default:string[]};
export function NameserverChoice({domain,options,value,onChange,disabled=false}:{domain:string;options?:NameserverOptions;value?:string;onChange:(value:string|undefined)=>void;disabled?:boolean}){
 if(!options?.custom)return <p className="text-xs text-console-muted">Nameservers: managed by the selected registrar.</p>;
 const custom=value!==undefined;
 return <fieldset disabled={disabled} className="space-y-2"><legend className="text-sm font-medium">Nameservers · {domain}</legend>
  <div className="grid gap-2 sm:grid-cols-2"><button type="button" aria-pressed={!custom} onClick={()=>onChange(undefined)} className={"rounded-lg border p-3 text-left text-sm "+(!custom?"border-console-primary bg-blue-50":"border-console-line")}>Default nameservers<span className="mt-1 block break-all text-xs text-console-muted">{options.default.join(", ")}</span></button><button type="button" aria-pressed={custom} onClick={()=>onChange(value??options.default.join("\n"))} className={"rounded-lg border p-3 text-left text-sm "+(custom?"border-console-primary bg-blue-50":"border-console-line")}>Custom nameservers</button></div>
  {custom?<label className="block text-sm">Nameservers (one per line)<textarea className="mt-1 min-h-24 w-full rounded-lg border border-console-line p-3 text-sm" value={value} maxLength={3300} onChange={e=>onChange(e.target.value)} placeholder="ns1.example.com" required/></label>:null}
 </fieldset>;
}
export function nameserverSelection(value:string|undefined){return value===undefined?undefined:value.split(/\s+/).filter(Boolean).map(v=>v.toLowerCase());}
