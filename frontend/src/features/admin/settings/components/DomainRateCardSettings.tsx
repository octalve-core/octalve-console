"use client";
import Link from "next/link";
import {useEffect,useState,type FormEvent} from "react";
import {Globe2,Search,Plus,RefreshCcw,PlugZap,Pencil,SlidersHorizontal,ArrowDownToLine,X} from "lucide-react";
import {api} from "@/lib/api/client";
import {SensitiveActionDialog,type StepUpCredentials} from "@/components/design-system/SensitiveActionDialog";
import {readConnectionOverview,type DraftConnection} from "../../integrations/connection-readback";
import {BulkRegistrarPricing} from "./BulkRegistrarPricing";
import {GlobalMarkupRule,type MarkupRule} from "../../catalog/GlobalMarkupRule";
import {RegistrarQuotePanel} from "../../integrations/RegistrarQuotePanel";

const TERMS=["1","2","3","5","10"] as const;
type Period=typeof TERMS[number];type Prices=Partial<Record<Period,string|null>>;
type Supplier={supplier_currency:string;ngn_per_unit:string;costs:Record<string,string>;connection_id:string;checked_at:string;policy?:MarkupRule};
type PublishedCost={currency:string;ngn_per_unit:string;registration_cost:string;renewal_cost:string;transfer_cost?:string};
type RateCard={tld:string;description:string;currency:"NGN";registration:Prices;renewal:Prices;transfer_price:string;revision:number;publication:"inactive_draft";checkout_enabled:false;published_prices?:{registration:string;renewal:string;transfer:string}|null;published_registrar?:{connection_id:string;credential_version:number;revision:number}|null;supplier_import?:Supplier|null;published_supplier_cost?:PublishedCost|null;markup_rule?:{mode:"percent"|"fixed";amount:string}|null};
type RateResponse={results:RateCard[];truncated:boolean;currency:"NGN";checkout_enabled:false};
const field="min-h-11 w-full rounded-lg border border-console-line bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-console-primary";
const button="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-console-line px-3 text-sm font-medium hover:bg-slate-50 disabled:opacity-50";
const primary="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-console-primary px-4 text-sm font-medium text-white disabled:opacity-50";
const money=(v:string|null|undefined,currency="NGN")=>v!=null&&v!==""&&Number.isFinite(Number(v))&&Number(v)>0?new Intl.NumberFormat("en-NG",{style:"currency",currency,maximumFractionDigits:2}).format(Number(v)):"—";
const blank=():RateCard=>({tld:"",description:"",currency:"NGN",registration:{},renewal:{},transfer_price:"",revision:0,publication:"inactive_draft",checkout_enabled:false});
function supplier(card:RateCard):Supplier|null{
 if(card.supplier_import)return card.supplier_import;
 const cost=card.published_supplier_cost;
 return cost?{supplier_currency:cost.currency,ngn_per_unit:cost.ngn_per_unit,costs:{registration:cost.registration_cost,renewal:cost.renewal_cost,...(cost.transfer_cost?{transfer:cost.transfer_cost}:{})},connection_id:card.published_registrar?.connection_id||"",checked_at:""}:null;
}
function markup(cost:string|undefined,fx:string,rule:MarkupRule):string|null{
 if(!cost||!/^\d+(\.\d+)?$/.test(cost)||!/^\d+(\.\d+)?$/.test(fx)||!/^\d+(\.\d+)?$/.test(rule.amount))return null;
 const value=Number(cost)*Number(fx),amount=Number(rule.amount);
 const result=rule.mode==="percent"?value*(1+amount/100):value+amount;
 return Number.isFinite(result)&&result>0&&result<=99999999.99?(Math.ceil(result*100-1e-7)/100).toFixed(2):null;
}
export function DomainRateCardSettings(){
 const [cards,setCards]=useState<RateCard[]>([]),[search,setSearch]=useState(""),[filter,setFilter]=useState("all"),[term,setTerm]=useState<Period>("1");
 const [draft,setDraft]=useState<RateCard|null>(null),[rule,setRule]=useState<MarkupRule|null>(null),[registrars,setRegistrars]=useState<DraftConnection[]>([]),[registrarId,setRegistrarId]=useState("");
 const [loading,setLoading]=useState(true),[saving,setSaving]=useState(false),[confirm,setConfirm]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState(""),[truncated,setTruncated]=useState(false),[tools,setTools]=useState<"markup"|"import"|null>(null);
 const [individual,setIndividual]=useState<MarkupRule|null>(null);
 async function load(){
  setLoading(true);setError("");
  try{const result=await api.get<RateResponse>("/domains/admin/tld-price-cards/");if(!Array.isArray(result.results)||result.currency!=="NGN"||result.checkout_enabled!==false)throw Error();setCards(result.results);setTruncated(result.truncated);}
  catch{setError("Unable to load domain prices. Refresh to retry.");}finally{setLoading(false);}
 }
 useEffect(()=>{void load();void api.get<MarkupRule>("/domains/admin/markup/domains/").then(setRule).catch(()=>{});void readConnectionOverview().then(({connections})=>setRegistrars(connections.filter(c=>["cloudflare-registrar-live","resellerclub","namecheap","opensrs"].includes(c.adapter_key)&&c.environment==="live"&&c.state==="draft"&&c.credential_configured&&c.verification_status==="verified"))).catch(()=>{});},[]);
 function edit(card:RateCard){setDraft({...card,registration:{...card.registration},renewal:{...card.renewal}});setIndividual(rule?{...rule,...card.markup_rule}:null);setRegistrarId(supplier(card)?.connection_id||card.published_registrar?.connection_id||"");setNotice("");setError("");}
 function applyMarkup(chosen:MarkupRule|null){if(!draft||!chosen)return;const s=supplier(draft);if(!s)return;
  setDraft({...draft,markup_rule:{mode:chosen.mode,amount:chosen.amount},registration:{...draft.registration,"1":markup(s.costs.registration,s.ngn_per_unit,chosen)},renewal:{...draft.renewal,"1":markup(s.costs.renewal,s.ngn_per_unit,chosen)},transfer_price:markup(s.costs.transfer,s.ngn_per_unit,chosen)??draft.transfer_price});
 }
 function prepare(e:FormEvent<HTMLFormElement>){e.preventDefault();if(!draft)return;setError("");setConfirm(true);}
 async function save(auth:StepUpCredentials){
  if(!draft||saving)return;setSaving(true);setError("");
  const cleanup=(p:Prices)=>Object.fromEntries(TERMS.map(t=>[t,p[t]?.trim()?Number(p[t]).toFixed(2):null]));
  try{const saved=await api.post<RateCard>("/domains/admin/tld-price-cards/",{tld:draft.tld.trim(),description:draft.description,registration:cleanup(draft.registration),renewal:cleanup(draft.renewal),transfer_price:Number(draft.transfer_price)>0?Number(draft.transfer_price).toFixed(2):null,markup_rule:draft.markup_rule??null,expected_revision:draft.revision,...auth});
   if(saved.publication!=="inactive_draft"||saved.checkout_enabled!==false||saved.revision!==draft.revision+1)throw Error("Unexpected save response");
   setCards(old=>[saved,...old.filter(c=>c.tld!==saved.tld)].sort((a,b)=>a.tld.localeCompare(b.tld)));setDraft(saved);setConfirm(false);setNotice("Price draft saved. Published prices remain unchanged until you publish.");
  }catch(e){setError(e instanceof Error?e.message:"Could not save prices. Refresh and check your credentials.");}finally{setSaving(false);}
 }
 useEffect(()=>{if(draft)document.getElementById("tld-price-editor")?.scrollIntoView({block:"start"});/* scroll only on selected extension */
 // eslint-disable-next-line react-hooks/exhaustive-deps
 },[draft?.tld,draft?.revision]);
 const visible=cards.filter(c=>c.tld.includes(search.toLowerCase().trim())&&(filter==="all"||(filter==="published"?!!c.published_prices:!c.published_prices)));
 const choice=registrars.find(r=>r.id===registrarId);
 const currentSupplier=draft?supplier(draft):null;
 return <section className="min-w-0 space-y-5">
  <header className="flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-3"><span className="grid size-11 place-items-center rounded-xl bg-blue-50 text-console-primary"><Globe2 className="size-6"/></span><div><h1 className="text-2xl font-semibold tracking-tight">Domain TLD pricing</h1><p className="mt-1 text-sm text-console-muted">Manage extensions, wholesale costs and customer prices.</p></div></div><Link href="/admin/integrations?category=Domains" className={button}><PlugZap className="size-4"/>Connect registrar</Link></header>
  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">{[["Extensions",cards.length],["Published prices",cards.filter(c=>c.published_prices).length],["Verified registrars",registrars.length]].map(([label,value])=><div key={label} className="rounded-xl border border-console-line bg-white p-4"><p className="text-xs text-console-muted">{label}</p><p className="mt-1 text-2xl font-semibold tabular-nums">{loading?"—":value}</p></div>)}</div>
  <div className="rounded-xl border border-console-line bg-white">
   <div className="flex flex-wrap items-center gap-2 border-b border-console-line p-4"><label className="relative min-w-40 flex-1"><span className="sr-only">Search extensions</span><Search className="absolute left-3 top-3.5 size-4 text-console-muted"/><input className={field+" pl-9"} placeholder="Search .com, .ng…" value={search} onChange={e=>setSearch(e.target.value)}/></label>
    <label><span className="sr-only">Publication status</span><select className={field} value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">All statuses</option><option value="published">Published</option><option value="draft">Draft</option></select></label>
    <label><span className="sr-only">Price term</span><select className={field} value={term} onChange={e=>setTerm(e.target.value as Period)}>{TERMS.map(t=><option key={t} value={t}>{t} {t==="1"?"year":"years"}</option>)}</select></label>
    <button type="button" className={button} onClick={()=>setTools(tools==="markup"?null:"markup")}><SlidersHorizontal className="size-4"/>Markup</button><button type="button" className={button} onClick={()=>setTools(tools==="import"?null:"import")}><ArrowDownToLine className="size-4"/>Import</button><button type="button" className={button+" px-2"} aria-label="Refresh prices" onClick={()=>void load()}><RefreshCcw className="size-4"/></button><button type="button" className={primary} onClick={()=>edit(blank())}><Plus className="size-4"/>Add TLD</button>
   </div>
   {tools==="markup"?<div className="border-b border-console-line p-4"><GlobalMarkupRule scope="domains" onRule={setRule}/></div>:null}
   {tools==="import"?<div className="space-y-3 border-b border-console-line p-4"><label className="block text-sm">Registrar<select value={registrarId} onChange={e=>setRegistrarId(e.target.value)} className={field+" mt-1"}><option value="">Select verified registrar</option>{registrars.filter(r=>["cloudflare-registrar-live","resellerclub","namecheap"].includes(r.adapter_key)).map(r=><option key={r.id} value={r.id}>{r.label}</option>)}</select></label><BulkRegistrarPricing registrarId={registrarId} adapter={choice?.adapter_key} cards={cards} onImported={()=>void load()}/></div>:null}
   <div className="overflow-x-auto"><table className="w-full min-w-[850px] border-collapse text-left text-sm"><thead className="bg-slate-50 text-xs text-console-muted"><tr><th className="p-4 font-medium">Extension / registrar</th><th className="p-4 font-medium">Supplier costs · 1 yr<br/><span className="font-normal">Register / renew / transfer</span></th><th className="p-4 font-medium">Registration · {term} yr</th><th className="p-4 font-medium">Renewal · {term} yr</th><th className="p-4 font-medium">Transfer · 1 yr</th><th className="p-4 font-medium">Status</th><th className="p-4"><span className="sr-only">Actions</span></th></tr></thead><tbody>
    {visible.map(c=>{const s=supplier(c),r=registrars.find(r=>r.id===s?.connection_id);return <tr key={c.tld} className="border-t border-console-line hover:bg-slate-50"><td className="p-4"><p className="text-base font-semibold">{c.tld}</p><p className="mt-1 text-xs text-console-muted">{r?.label??(s?"Saved supplier":"Not connected")}</p></td><td className="p-4 text-xs tabular-nums">{s?<>{money(s.costs.registration,s.supplier_currency)} / {money(s.costs.renewal,s.supplier_currency)} / {money(s.costs.transfer,s.supplier_currency)}</>:<span className="text-console-muted">Not imported</span>}</td>
    {(["registration","renewal","transfer"] as const).map(op=>{const value=op==="transfer"?c.transfer_price:c[op][term];const pub=term==="1"||op==="transfer"?c.published_prices?.[op]:null;return <td key={op} className="p-4 tabular-nums"><p className="font-semibold">{money(pub??value)}</p>{pub&&value&&Number(pub)!==Number(value)?<p className="mt-1 text-xs text-console-muted">Draft {money(value)}</p>:!pub&&value?<p className="mt-1 text-xs text-console-muted">Draft</p>:null}</td>})}
    <td className="p-4"><span className={"rounded-full px-2.5 py-1 text-xs font-medium "+(c.published_prices?"bg-emerald-50 text-emerald-700":"bg-amber-50 text-amber-800")}>{c.published_prices?"Published":"Draft"}</span></td><td className="p-4"><button type="button" className={button} onClick={()=>edit(c)}><Pencil className="size-3.5"/>Edit</button></td></tr>})}
    {!visible.length?<tr><td colSpan={7} className="p-10 text-center text-console-muted">{loading?"Loading domain prices…":"No matching extensions."}</td></tr>:null}</tbody></table></div>
    <div className="border-t border-console-line px-4 py-3 text-xs text-console-muted">{visible.length} of {cards.length} extensions{truncated?" · Additional extensions not loaded":""}</div>
  </div>
  {draft?<section id="tld-price-editor" className="scroll-mt-20 rounded-xl border border-console-line bg-white p-4 sm:p-6" aria-label="Edit TLD pricing"><div className="flex items-center justify-between"><h2 className="text-lg font-semibold">{draft.tld?draft.tld+" pricing":"New extension"}</h2><button type="button" aria-label="Close editor" className={button} onClick={()=>setDraft(null)}><X className="size-4"/></button></div>
   <form onSubmit={prepare} className="mt-4 space-y-4">
    <div className="grid gap-3 sm:grid-cols-2"><label className="text-sm">Extension<input className={field+" mt-1"} pattern="\\.[a-z0-9.\\-]+" value={draft.tld} disabled={draft.revision>0} required maxLength={50} onChange={e=>setDraft({...draft,tld:e.target.value.toLowerCase()})}/></label><label className="text-sm">Registrar<select className={field+" mt-1"} value={registrarId} onChange={e=>setRegistrarId(e.target.value)}><option value="">Choose registrar</option>{registrars.map(r=><option key={r.id} value={r.id}>{r.label}{["namecheap","opensrs"].includes(r.adapter_key)?" (not enabled for orders)":""}</option>)}</select></label></div>
    <div className="rounded-lg border border-console-line bg-slate-50 p-3"><h3 className="text-sm font-medium">Supplier costs · one year</h3><div className="mt-2 grid grid-cols-3 gap-3">{(["registration","renewal","transfer"] as const).map(op=><div key={op}><p className="text-xs capitalize text-console-muted">{op}</p><p className="mt-1 text-sm font-semibold">{money(currentSupplier?.costs[op],currentSupplier?.supplier_currency)}</p></div>)}</div>{currentSupplier?<p className="mt-2 text-xs text-console-muted">Exchange rate: ₦{currentSupplier.ngn_per_unit} per {currentSupplier.supplier_currency}</p>:null}</div>
    {rule&&individual&&currentSupplier?<div className="flex flex-wrap items-end gap-2"><button type="button" className={button} onClick={()=>applyMarkup(rule)}>Apply global: {rule.amount}{rule.mode==="percent"?"%":" NGN"}</button><label className="text-xs">Individual markup<select className={field+" mt-1"} value={individual.mode} onChange={e=>setIndividual({...individual,mode:e.target.value==="fixed"?"fixed":"percent"})}><option value="percent">Percentage</option><option value="fixed">Fixed NGN</option></select></label><label className="w-28 text-xs">Amount<input className={field+" mt-1"} type="number" min="0" step=".01" value={individual.amount} onChange={e=>setIndividual({...individual,amount:e.target.value})}/></label><button type="button" className={button} onClick={()=>applyMarkup(individual)}>Apply</button></div>:null}
    <div className="overflow-x-auto rounded-lg border border-console-line"><table className="w-full min-w-[560px] text-left text-sm"><thead className="bg-slate-50 text-console-muted"><tr><th className="p-3">Term</th><th className="p-3">Registration (NGN)</th><th className="p-3">Renewal (NGN)</th></tr></thead><tbody>{TERMS.map(t=><tr key={t} className="border-t border-console-line"><td className="p-3 font-medium">{t} {t==="1"?"year":"years"}</td>{(["registration","renewal"] as const).map(op=><td key={op} className="p-3"><input aria-label={op+" "+t+" years"} className={field} type="number" min=".01" max="99999999.99" step=".01" required={t==="1"} placeholder="Not offered" value={draft[op][t]??""} onChange={e=>setDraft({...draft,[op]:{...draft[op],[t]:e.target.value}})}/></td>)}</tr>)}</tbody></table></div>
    <label className="block text-sm">Transfer · one year (NGN)<input className={field+" mt-1"} type="number" min=".01" max="99999999.99" step=".01" placeholder="Not offered" value={draft.transfer_price==="0.00"?"":draft.transfer_price} onChange={e=>setDraft({...draft,transfer_price:e.target.value})}/></label>
    <div className="flex flex-wrap items-center justify-between gap-2"><p className="text-xs text-console-muted">Multi-year prices are saved as drafts until supplier term support is verified.</p><button type="submit" disabled={saving} className={primary}>Save prices</button></div>
   </form>
   {draft.revision>0&&choice&&["cloudflare-registrar-live","resellerclub"].includes(choice.adapter_key)?<RegistrarQuotePanel key={draft.tld+":"+registrarId+":"+draft.revision} connectionId={registrarId} publication={{tld:draft.tld,revision:draft.revision,published:!!draft.published_registrar,prices:{registration:draft.registration["1"]??"",renewal:draft.renewal["1"]??"",transfer:draft.transfer_price},fx:currentSupplier?.ngn_per_unit,onChanged:()=>{setDraft(null);void load();}}}/>:null}
  </section>:null}
  {notice?<p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>:null}{error&&!confirm?<p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>:null}
  <SensitiveActionDialog open={confirm} title="Save domain prices" busy={saving} error={error} onClose={()=>setConfirm(false)} onConfirm={auth=>void save(auth)}/>
 </section>;
}
