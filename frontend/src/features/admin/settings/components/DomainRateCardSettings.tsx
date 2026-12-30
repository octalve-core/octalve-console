"use client";
import Link from "next/link";
import {useRouter} from "next/navigation";
import {useEffect,useRef,useState,type FormEvent} from "react";
import {Globe2,Search,Plus,RefreshCcw,PlugZap,Pencil,SlidersHorizontal,ArrowDownToLine,ArrowLeft,ChevronDown} from "lucide-react";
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
type RateCard={tld:string;description:string;currency:"NGN";registration:Prices;renewal:Prices;transfer_price:string;revision:number;publication:"inactive_draft";checkout_enabled:false;published_registration_terms?:Prices;published_prices?:{registration:string;renewal:string;transfer:string}|null;published_registrar?:{connection_id:string;credential_version:number;revision:number}|null;supplier_import?:Supplier|null;published_supplier_cost?:PublishedCost|null;markup_rule?:{mode:"percent"|"fixed";amount:string}|null};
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
const registrarAdapters=["cloudflare-registrar","cloudflare-registrar-live","resellerclub","namecheap","opensrs","spaceship","dynadot"];
const publicationAdapters=["cloudflare-registrar-live","resellerclub","namecheap","opensrs","spaceship","dynadot"];
const registrarStatus=(r:DraftConnection)=>r.adapter_key==="cloudflare-registrar"?"Sandbox only":r.environment==="test"?"Test account":r.verification_status==="verified"?"Verified":r.verification_status==="recheck_required"?"Recheck required":"Awaiting verification";
const editorHref=(tld:string)=>"/admin/domain-pricing?edit="+encodeURIComponent(tld);
export function DomainRateCardSettings({editTld}:{editTld?:string}){
 const router=useRouter();
 const [manual,setManual]=useState(false),[refreshCost,setRefreshCost]=useState(false);
 const [publicationQuote,setPublicationQuote]=useState(""),[action,setAction]=useState<"draft"|"publish"|"unpublish">("draft");
 const [baseline,setBaseline]=useState<RateCard|null>(null);
 const [cards,setCards]=useState<RateCard[]>([]),[search,setSearch]=useState(""),[filter,setFilter]=useState("all"),[term,setTerm]=useState<Period>("1");
 const [draft,setDraft]=useState<RateCard|null>(null),[rule,setRule]=useState<MarkupRule|null>(null),[registrars,setRegistrars]=useState<DraftConnection[]>([]),[registrarId,setRegistrarId]=useState("");
 const [loading,setLoading]=useState(true),[saving,setSaving]=useState(false),[confirm,setConfirm]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState(""),[truncated,setTruncated]=useState(false),[tools,setTools]=useState<"markup"|"import"|null>(null);
 const [individual,setIndividual]=useState<MarkupRule|null>(null);
 const [discounts,setDiscounts]=useState<Partial<Record<string,string>>>({});
 const [connectionError,setConnectionError]=useState(""),[connectionsTruncated,setConnectionsTruncated]=useState(false);
 const [switchCard,setSwitchCard]=useState<RateCard|null>(null),[switchId,setSwitchId]=useState("");
 const [page,setPage]=useState(1);
 const switchDialog=useRef<HTMLDialogElement>(null);
 const currentPage=Math.min(page,Math.max(1,Math.ceil(cards.filter(c=>c.tld.includes(search.toLowerCase().trim())&&(filter==="all"||(filter==="published"?!!c.published_prices:!c.published_prices))).length/25)));
 useEffect(()=>{const d=switchDialog.current;if(switchCard&&d&&!d.open)d.showModal();if(!switchCard&&d?.open)d.close();},[switchCard]);
 async function load(){
  setLoading(true);setError("");
  try{const result=await api.get<RateResponse>("/domains/admin/tld-price-cards/");if(!Array.isArray(result.results)||result.currency!=="NGN"||result.checkout_enabled!==false)throw Error();setCards(result.results);setTruncated(result.truncated);
   if(editTld){const selected=editTld==="new"?blank():result.results.find(c=>c.tld===editTld);if(selected)edit(selected);else setError("Extension not found. Return to the pricing directory.");}}
  catch{setError("Unable to load domain prices. Refresh to retry.");}finally{setLoading(false);}
 }
 useEffect(()=>{void load();void api.get<MarkupRule>("/domains/admin/markup/domains/").then(setRule).catch(()=>{});void readConnectionOverview("registrars").then(({connections,truncated})=>{setRegistrars(connections.filter(c=>registrarAdapters.includes(c.adapter_key)&&c.state==="draft"&&c.credential_configured));setConnectionsTruncated(truncated);}).catch(()=>setConnectionError("Saved registrar connections could not be loaded. Refresh or open Integrations."));},[]);
 useEffect(()=>{if(rule&&draft)setIndividual({...rule,...draft.markup_rule});},[rule,draft?.tld]);
 const liveRegistrars=registrars.filter(r=>r.environment==="live"&&r.adapter_key!=="cloudflare-registrar");
 function edit(card:RateCard){setBaseline(card);setDiscounts({});setDraft({...card,registration:{...card.registration},renewal:{...card.renewal}});setIndividual(rule?{...rule,...card.markup_rule}:null);setRegistrarId(supplier(card)?.connection_id||card.published_registrar?.connection_id||"");setNotice("");setError("");}
 function applyMarkup(chosen:MarkupRule|null){if(!draft||!chosen)return;const s=supplier(draft);if(!s||s.connection_id!==registrarId)return;
  const next={...draft,markup_rule:{mode:chosen.mode,amount:chosen.amount},registration:{...draft.registration,"1":markup(s.costs.registration,s.ngn_per_unit,chosen)},renewal:{...draft.renewal,"1":markup(s.costs.renewal,s.ngn_per_unit,chosen)},transfer_price:markup(s.costs.transfer,s.ngn_per_unit,chosen)??draft.transfer_price};
  for(const op of ["registration","renewal"] as const) for(const t of TERMS.slice(1)) next[op][t]=calculateTerm(next[op]["1"],t,discounts[op+t]??"",next.renewal["1"]);
  setDraft(next);
 }
 function calculateTerm(annual:string|null|undefined,years:Period,discount:string,following=annual):string|null{
  // Integer kobo and basis points; no floating-point multiplication of prices.
  const cents=(value:string)=>{if(!/^\d{1,8}(\.\d{1,2})?$/.test(value))return null;const [whole,fraction=""]=value.split(".");return Number(whole)*100+Number(fraction.padEnd(2,"0"));};
  const base=annual?cents(annual):null,renew=following?cents(following):null,basis=cents(discount||"0");
  if(base===null||base<=0||renew===null||renew<=0||basis===null||basis>=10000)return null;
  const result=Number(((BigInt(base)+BigInt(renew)*BigInt(Number(years)-1))*BigInt(10000-basis)+BigInt(9999))/BigInt(10000));
  return result>0&&result<=9999999999?(result/100).toFixed(2):null;
 }
 function generateTerms(){
  if(!draft)return;
  const next={...draft};
  for(const op of ["registration","renewal"] as const){
   next[op]={...draft[op]};
   for(const t of TERMS.slice(1)){const total=calculateTerm(draft[op]["1"],t,discounts[op+t]??"",draft.renewal["1"]);if(total!==null)next[op][t]=total;}
  }
  setDraft(next);
 }
 function adjustTerm(op:"registration"|"renewal",t:Period,value:string){
  if(!draft)return;
  setDiscounts(old=>({...old,[op+t]:value}));
  if(value!==""&&calculateTerm(draft[op]["1"],t,value,draft.renewal["1"])===null)return;
  setDraft({...draft,[op]:{...draft[op],[t]:calculateTerm(draft[op]["1"],t,value,draft.renewal["1"])}});
 }
 function prepare(e:FormEvent<HTMLFormElement>){e.preventDefault();if(!draft||!/^\.[a-z0-9-]+(?:\.[a-z0-9-]+)*$/.test(draft.tld)){setError("Enter a valid extension.");return;}const intended=(e.nativeEvent as SubmitEvent).submitter?.getAttribute("value")==="publish"?"publish":"draft";setAction(intended);setError("");setConfirm(true);}
 function editTerm(op:"registration"|"renewal",term:Period,value:string){
  if(!draft)return;const prices={...draft[op],[term]:value};
  const next={...draft,[op]:prices};
  if(term==="1"){
   for(const operation of ["registration","renewal"] as const){
    next[operation]={...next[operation]};
    for(const t of TERMS.slice(1)){const amount=calculateTerm(next[operation]["1"],t,discounts[operation+t]??"",next.renewal["1"]);if(amount!==null)next[operation][t]=amount;}
   }
  }else setDiscounts(old=>({...old,[op+term]:""}));
  setDraft(next);
 }
 async function save(auth:StepUpCredentials){
  if(!draft||saving)return;setSaving(true);setError("");
  const cleanup=(p:Prices)=>Object.fromEntries(TERMS.map(t=>[t,p[t]?.trim()?Number(p[t]).toFixed(2):null]));
  const prices={description:draft.description,registration:cleanup(draft.registration),renewal:cleanup(draft.renewal),transfer_price:Number(draft.transfer_price)>0?Number(draft.transfer_price).toFixed(2):null,markup_rule:draft.markup_rule??null};
  const common={tld:draft.tld.trim(),expected_revision:draft.revision,...auth};
  try{const saved=action==="draft"?await api.post<RateCard>("/domains/admin/tld-price-cards/",{...common,...prices}):await api.post<RateCard>("/domains/admin/tld-price-cards/publication/",{...common,action,...(action==="publish"?{supplier_connection_id:registrarId,supplier_currency:currentSupplier?.supplier_currency,ngn_per_supplier_unit:currentSupplier?.ngn_per_unit,pricing_mode:"fixed",draft_prices:prices}:{})});
   if(saved.checkout_enabled!==false||saved.revision!==draft.revision+1)throw Error("Unexpected save response");
   setCards(old=>[saved,...old.filter(c=>c.tld!==saved.tld)].sort((a,b)=>a.tld.localeCompare(b.tld)));setDraft(saved);setBaseline(saved);setConfirm(false);if(action!=="draft")setPublicationQuote("");if(editTld==="new")router.replace(editorHref(saved.tld));setNotice(action==="publish"?"Prices saved and published. Customer price lists refresh automatically.":action==="unpublish"?"Extension unpublished.":"Prices saved. Public prices remain unchanged until publication.");
  }catch(e){setError(e instanceof Error?e.message:"Could not save prices. Refresh and check your credentials.");}finally{setSaving(false);}
 }
 const visible=cards.filter(c=>c.tld.includes(search.toLowerCase().trim())&&(filter==="all"||(filter==="published"?!!c.published_prices:!c.published_prices)));
 const choice=liveRegistrars.find(r=>r.id===registrarId);
 const currentSupplier=draft&&supplier(draft)?.connection_id===registrarId?supplier(draft):null;
 const canPublish=!!draft&&draft.revision>0&&!!currentSupplier&&!!choice&&publicationAdapters.includes(choice.adapter_key);
 const dirty=!!draft&&JSON.stringify(draft)!==JSON.stringify(baseline);
 const savedPriceChanges=!!draft?.published_prices&&(
  Number(draft.registration["1"]??0)!==Number(draft.published_prices.registration)||
  Number(draft.renewal["1"]??0)!==Number(draft.published_prices.renewal)||
  Number(draft.transfer_price??0)!==Number(draft.published_supplier_cost?.transfer_cost?draft.published_prices.transfer:0));

 return <section className="min-w-0 space-y-5">
  {editTld?<Link href="/admin/domain-pricing" className={button}><ArrowLeft className="size-4"/>Back to Domain TLDs</Link>:<>
  <header className="flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-3"><span className="grid size-11 place-items-center rounded-xl bg-blue-50 text-console-primary"><Globe2 className="size-6"/></span><div><h1 className="text-2xl font-medium tracking-tight">Domain TLD pricing</h1><p className="mt-1 text-sm text-console-muted">Manage extensions, wholesale costs and customer prices.</p></div></div><Link href="/admin/integrations?category=Domains" className={button}><PlugZap className="size-4"/>Manage registrars</Link></header>
  <div className="grid grid-cols-2 gap-3 sm:grid-cols-2">{[["Extensions",cards.length],["Published prices",cards.filter(c=>c.published_prices).length]].map(([label,value])=><div key={label} className="rounded-xl border border-console-line bg-white p-4"><p className="text-xs text-console-muted">{label}</p><p className="mt-1 text-2xl font-medium tabular-nums">{loading?"—":value}</p></div>)}</div>
  {connectionError?<p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{connectionError}</p>:null}
  {connectionsTruncated?<p className="text-xs text-console-muted">More connections may be available in Integrations.</p>:null}
  <div className="rounded-xl border border-console-line bg-white">
   <div className="flex flex-wrap items-center gap-2 border-b border-console-line p-4"><label className="relative min-w-40 flex-1"><span className="sr-only">Search extensions</span><Search className="absolute left-3 top-3.5 size-4 text-console-muted"/><input className={field+" pl-9"} placeholder="Search .com, .ng…" value={search} onChange={e=>{setSearch(e.target.value);setPage(1);}}/></label>
    <label><span className="sr-only">Publication status</span><select className={field} value={filter} onChange={e=>{setFilter(e.target.value);setPage(1);}}><option value="all">All statuses</option><option value="published">Published</option><option value="draft">Draft</option></select></label>
    <label><span className="sr-only">Price term</span><select className={field} value={term} onChange={e=>setTerm(e.target.value as Period)}>{TERMS.map(t=><option key={t} value={t}>{t} {t==="1"?"year":"years"}</option>)}</select></label>
    <button type="button" className={button} onClick={()=>setTools(tools==="markup"?null:"markup")}><SlidersHorizontal className="size-4"/>Markup</button><button type="button" className={button} onClick={()=>setTools(tools==="import"?null:"import")}><ArrowDownToLine className="size-4"/>Import</button><button type="button" className={button+" px-2"} aria-label="Refresh prices" onClick={()=>void load()}><RefreshCcw className="size-4"/></button><Link href={editorHref("new")} className={primary}><Plus className="size-4"/>Add TLD</Link>
   </div>
   {tools==="markup"?<div className="border-b border-console-line p-4"><GlobalMarkupRule scope="domains" onRule={setRule}/></div>:null}
   {tools==="import"?<div className="space-y-3 border-b border-console-line p-4"><label className="block text-sm">Registrar<select value={registrarId} onChange={e=>setRegistrarId(e.target.value)} className={field+" mt-1"}><option value="">Select live registrar</option>{liveRegistrars.filter(r=>["cloudflare-registrar-live","resellerclub","namecheap","opensrs","spaceship","dynadot"].includes(r.adapter_key)).map(r=><option key={r.id} value={r.id}>{r.label} · {registrarStatus(r)}</option>)}</select></label><BulkRegistrarPricing key={registrarId} registrarId={registrarId} cards={cards} allowCatalogue={liveRegistrars.some(r=>r.id===registrarId&&["namecheap","cloudflare-registrar-live","resellerclub","opensrs","spaceship","dynadot"].includes(r.adapter_key))} onImported={()=>void load()}/></div>:null}
   <div className="overflow-x-auto"><table className="w-full min-w-[850px] border-collapse text-left text-sm"><thead className="bg-slate-50 text-xs text-console-muted"><tr><th className="p-4 font-medium">Extension / registrar</th><th className="p-4 font-medium">Supplier costs · 1 yr<br/><span className="font-normal">Register / renew / transfer</span></th><th className="p-4 font-medium">Registration · {term} yr</th><th className="p-4 font-medium">Renewal · {term} yr</th><th className="p-4 font-medium">Transfer · 1 yr</th><th className="p-4 font-medium">Status</th><th className="p-4"><span className="sr-only">Actions</span></th></tr></thead><tbody>
    {visible.slice((currentPage-1)*25,currentPage*25).map(c=>{const s=supplier(c),r=registrars.find(r=>r.id===(c.published_registrar?.connection_id||s?.connection_id));const changes=!!c.published_prices&&(term!=="1"?Number(c.registration[term]??0)!==Number(c.published_registration_terms?.[term]??0)||!!c.renewal[term]:Number(c.registration["1"])!==Number(c.published_prices.registration)||Number(c.renewal["1"])!==Number(c.published_prices.renewal)||Number(c.transfer_price)!==Number(c.published_supplier_cost?.transfer_cost?c.published_prices.transfer:0));return <tr key={c.tld} className="border-t border-console-line hover:bg-slate-50"><td className="p-4"><p className="text-base font-medium">{c.tld}</p><button type="button" className="mt-1 inline-flex items-center gap-1 text-left text-xs text-console-primary" onClick={()=>{setSwitchCard(c);setSwitchId(c.published_registrar?.connection_id||s?.connection_id||"");}}>{r?.label??(s||c.published_registrar?"Saved supplier":"Choose registrar")}<ChevronDown className="size-3"/></button>{c.published_registrar&&s&&s.connection_id!==c.published_registrar.connection_id?<p className="text-xs text-console-muted">Wholesale draft: {registrars.find(r=>r.id===s?.connection_id)?.label??"Different supplier"}</p>:null}</td><td className="p-4 text-xs tabular-nums">{s?<>{money(s.costs.registration,s.supplier_currency)} / {money(s.costs.renewal,s.supplier_currency)} / {money(s.costs.transfer,s.supplier_currency)}</>:<span className="text-console-muted">Not imported</span>}</td>
    {(["registration","renewal","transfer"] as const).map(op=>{const value=op==="transfer"?c.transfer_price:c[op][term];const pub=(op==="transfer"&&c.published_registrar&&!c.published_supplier_cost?.transfer_cost)?null:term==="1"||op==="transfer"?c.published_prices?.[op]:op==="registration"?c.published_registration_terms?.[term]:null;const changed=!!c.published_prices&&Number(pub??0)!==Number(value??0);return <td key={op} className="p-4 tabular-nums"><p className="font-medium">{money(value)}</p>{changed?<p className="mt-1 text-xs text-console-muted">Live: {money(pub)} · Saved draft</p>:!pub&&Number(value)>0?<p className="mt-1 text-xs text-console-muted">Draft</p>:null}</td>})}
    <td className="p-4"><span className={"rounded-full px-2.5 py-1 text-xs font-medium "+(c.published_prices?"bg-emerald-50 text-emerald-700":"bg-amber-50 text-amber-800")}>{changes?"Published · Draft changes":c.published_prices?"Published":"Draft"}</span></td><td className="p-4"><Link className={button} href={editorHref(c.tld)}><Pencil className="size-3.5"/>Edit</Link></td></tr>})}
    {!visible.length?<tr><td colSpan={7} className="p-10 text-center text-console-muted">{loading?"Loading domain prices…":"No matching extensions."}</td></tr>:null}</tbody></table></div>
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-console-line px-4 py-3 text-xs text-console-muted"><span>{visible.length?((currentPage-1)*25+1)+"–"+Math.min(currentPage*25,visible.length)+" of "+visible.length:"0"} extensions{truncated?" · Additional extensions not loaded":""}</span><div className="flex gap-2"><button type="button" className={button} disabled={currentPage<=1} onClick={()=>setPage(currentPage-1)}>Previous</button><button type="button" className={button} disabled={currentPage*25>=visible.length} onClick={()=>setPage(currentPage+1)}>Next</button></div></div>
  </div>
  <dialog ref={switchDialog} onCancel={e=>{e.preventDefault();setSwitchCard(null);}} className="m-auto max-h-[90vh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-xl border border-console-line bg-white p-5 shadow-xl backdrop:bg-slate-950/60" aria-label="Change registrar">
   {switchCard?<div className="space-y-3"><div className="flex items-center justify-between"><h2 className="text-lg font-medium">Change registrar · {switchCard.tld}</h2><button type="button" className={button} onClick={()=>setSwitchCard(null)}>Close</button></div><p className="text-sm text-console-muted">Existing customer domains are not transferred. Only future purchases use the newly published route.</p><label className="block text-sm">Registrar<select className={field+" mt-1"} value={switchId} onChange={e=>setSwitchId(e.target.value)}><option value="">Choose live registrar</option>{liveRegistrars.map(r=><option key={r.id} value={r.id}>{r.label} · {registrarStatus(r)}</option>)}</select></label>{liveRegistrars.some(r=>r.id===switchId&&publicationAdapters.includes(r.adapter_key))?<RegistrarQuotePanel key={switchCard.tld+switchId+switchCard.revision} connectionId={switchId} publication={{tld:switchCard.tld,revision:switchCard.revision,published:false,prices:{registration:switchCard.registration["1"]??"",renewal:switchCard.renewal["1"]??"",transfer:switchCard.transfer_price},fx:supplier(switchCard)?.ngn_per_unit,fxCurrency:supplier(switchCard)?.supplier_currency,onChanged:()=>{setSwitchCard(null);void load();}}}/>:switchId?<p className="text-sm text-console-muted">This registrar is not yet available for publication. You can retain the current route.</p>:null}</div>:null}
  </dialog>
  </>}
  {editTld&&loading?<p className="text-sm text-console-muted">Loading extension…</p>:null}
  {editTld==="new"&&draft?.revision===0&&!manual?<section className="rounded-xl border border-console-line bg-white p-5 space-y-4">
   <h2 className="text-lg font-medium">Add extension</h2>
   <label className="block text-sm">Registrar<select className={field+" mt-1"} value={registrarId} onChange={e=>setRegistrarId(e.target.value)}><option value="">Choose live registrar</option>{liveRegistrars.filter(r=>["cloudflare-registrar-live","resellerclub","namecheap","opensrs","spaceship","dynadot"].includes(r.adapter_key)).map(r=><option key={r.id} value={r.id}>{r.label}</option>)}</select></label>
   <BulkRegistrarPricing registrarId={registrarId} cards={cards} single onImported={tlds=>{if(tlds[0])router.replace(editorHref(tlds[0]));}}/>
   <button type="button" className={button} onClick={()=>setManual(true)}>Enter manual draft instead</button>
  </section>:null}
  {editTld&&draft&&(draft.revision>0||manual||editTld!=="new")?<section id="tld-price-editor" className="scroll-mt-20 rounded-xl border border-console-line bg-white p-4 sm:p-6" aria-label="Edit TLD pricing"><div className="flex items-center justify-between"><h2 className="text-lg font-medium">{draft.tld?draft.tld+" pricing":"New extension"}</h2></div>
   {draft.published_prices?<div role="status" className={"mt-4 rounded-lg border px-4 py-3 text-sm "+(savedPriceChanges?"border-amber-200 bg-amber-50 text-amber-900":"border-emerald-200 bg-emerald-50 text-emerald-900")}><p className="font-medium">{savedPriceChanges?"Unpublished changes — customers still see the previous prices":"Current published annual prices"}</p><p className="mt-1 tabular-nums">Registration: {money(draft.published_prices.registration)} · Renewal: {money(draft.published_prices.renewal)} · Transfer: {money(draft.published_supplier_cost?.transfer_cost?draft.published_prices.transfer:null)}</p>{savedPriceChanges?<p className="mt-1">Use Save &amp; publish or Publish saved prices to update the Client Console and public website.</p>:null}</div>:<p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">Not published. Customers cannot see these prices until publication.</p>}
   <div className="mt-4 space-y-4">
    <div className="grid gap-3 sm:grid-cols-2"><label className="text-sm">Extension<input className={field+" mt-1"} pattern="\\.[a-z0-9.\\-]+" value={draft.tld} disabled={draft.revision>0} required maxLength={50} onChange={e=>setDraft({...draft,tld:e.target.value.toLowerCase()})}/></label><label className="text-sm">Registrar<select className={field+" mt-1"} value={registrarId} onChange={e=>{setRegistrarId(e.target.value);setPublicationQuote("");setRefreshCost(false);}}><option value="">Choose registrar</option>{liveRegistrars.map(r=><option key={r.id} value={r.id}>{r.label} · {registrarStatus(r)}{!publicationAdapters.includes(r.adapter_key)?" (not enabled for orders)":""}</option>)}</select></label></div>
    <div className="rounded-lg border border-console-line bg-slate-50 p-3"><h3 className="text-sm font-medium">Supplier costs · one year</h3><div className="mt-2 grid grid-cols-3 gap-3">{(["registration","renewal","transfer"] as const).map(op=><div key={op}><p className="text-xs capitalize text-console-muted">{op}</p><p className="mt-1 text-sm font-medium">{money(currentSupplier?.costs[op],currentSupplier?.supplier_currency)}</p></div>)}</div>{currentSupplier?<p className="mt-2 text-xs text-console-muted">Exchange rate: ₦{currentSupplier.ngn_per_unit} per {currentSupplier.supplier_currency}</p>:null}</div>
    {draft.revision>0&&choice&&["cloudflare-registrar-live","resellerclub","namecheap","opensrs","spaceship","dynadot"].includes(choice.adapter_key)?<div className="space-y-3"><div className="flex flex-wrap items-center gap-2"><button type="button" className={button} disabled={dirty} onClick={()=>setRefreshCost(v=>!v)}>{refreshCost?"Close supplier check":"Check supplier prices"}</button>{publicationQuote?<span className="text-xs text-emerald-700">Current supplier quote available</span>:null}{dirty?<span className="text-xs text-console-muted">Save edits before refreshing supplier costs.</span>:null}</div>{refreshCost?<BulkRegistrarPricing key={registrarId} registrarId={registrarId} cards={cards} single existingTld={draft.tld} preservePrices initialFx={currentSupplier?{currency:currentSupplier.supplier_currency,rate:currentSupplier.ngn_per_unit}:undefined} onImported={(_,quote)=>{setRefreshCost(false);setPublicationQuote(quote??"");void load();}}/>:null}</div>:null}
    </div>
   <form onSubmit={prepare} className="mt-5"><fieldset disabled={refreshCost||loading} className="space-y-4 disabled:opacity-70">
    {rule&&individual&&currentSupplier?<div className="flex flex-wrap items-end gap-2"><button type="button" className={button} onClick={()=>applyMarkup(rule)}>Apply global: {rule.amount}{rule.mode==="percent"?"%":" NGN"}</button><label className="text-xs">Individual markup<select className={field+" mt-1"} value={individual.mode} onChange={e=>setIndividual({...individual,mode:e.target.value==="fixed"?"fixed":"percent"})}><option value="percent">Percentage</option><option value="fixed">Fixed NGN</option></select></label><label className="w-28 text-xs">Amount<input className={field+" mt-1"} type="number" min="0" step=".01" value={individual.amount} onChange={e=>setIndividual({...individual,amount:e.target.value})}/></label><button type="button" className={button} onClick={()=>applyMarkup(individual)}>Apply and recalculate</button></div>:null}
    <div className="flex flex-wrap items-center justify-between gap-2"><div><h3 className="text-sm font-medium">Multi-year pricing</h3><p className="text-xs text-console-muted">First-year registration plus annual renewals, less the selected discount.</p></div><button type="button" className={button} onClick={generateTerms} disabled={!draft.registration["1"]||!draft.renewal["1"]}>Generate totals</button></div>
    <div className="overflow-x-auto rounded-lg border border-console-line"><table className="w-full min-w-[560px] text-left text-sm"><thead className="bg-slate-50 text-console-muted"><tr><th className="p-3">Term</th><th className="p-3">Registration (NGN)</th><th className="p-3">Renewal (NGN)</th></tr></thead><tbody>{TERMS.map(t=><tr key={t} className="border-t border-console-line"><td className="p-3 font-medium">{t} {t==="1"?"year":"years"}</td>{(["registration","renewal"] as const).map(op=><td key={op} className="p-3"><input aria-label={op+" "+t+" years"} className={field} type="number" min=".01" max="99999999.99" step=".01" required={t==="1"} placeholder="Not offered" value={draft[op][t]??""} onChange={e=>editTerm(op,t,e.target.value)}/>{t!=="1"?<label className="mt-2 flex items-center gap-2 text-xs text-console-muted">Discount (%)<input aria-label={op+" "+t+" year discount percentage"} type="number" min="0" max="99.99" step=".01" className="w-24 rounded-md border border-console-line px-2 py-1 text-sm" value={discounts[op+t]??""} placeholder={draft[op][t]&&draft[op]["1"]?Math.max(0,100*(1-Number(draft[op][t])/((Number(draft[op]["1"])+Number(draft.renewal["1"])*(Number(t)-1))))).toFixed(2):"0"} onChange={e=>adjustTerm(op,t,e.target.value)}/></label>:null}</td>)}</tr>)}</tbody></table></div>
    <label className="block text-sm">Transfer · one year (NGN)<input className={field+" mt-1"} type="number" min=".01" max="99999999.99" step=".01" placeholder="Not offered" value={draft.transfer_price==="0.00"?"":draft.transfer_price} onChange={e=>setDraft({...draft,transfer_price:e.target.value})}/></label>
    <div className="flex flex-wrap items-center justify-between gap-3 sticky bottom-0 z-10 border-t border-console-line bg-white py-4"><div className="text-xs text-console-muted"><p>Publish verified retail prices. Supported, profitable registration terms become available; other totals remain drafts.</p>{canPublish?<p>Supplier costs are checked again automatically when you publish.</p>:<p>Import costs from a supported live registrar to enable publication.</p>}</div><div className="flex flex-wrap gap-2">{draft.published_registrar?<button type="button" className={button+" text-rose-700"} onClick={()=>{setAction("unpublish");setError("");setConfirm(true);}}>Unpublish</button>:null}<button type="submit" value="draft" disabled={saving} className={button}>Save draft</button><button type="submit" value="publish" disabled={saving||!canPublish} className={primary}>{dirty?"Save & publish":draft.published_registrar?"Publish saved prices":"Publish"}</button></div></div>
   </fieldset></form>

  </section>:null}
  {notice?<p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>:null}{error&&!confirm?<p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>:null}
  <SensitiveActionDialog open={confirm} title={action==="publish"?"Save and publish prices":action==="unpublish"?"Unpublish extension":"Save domain prices"} busy={saving} error={error} onClose={()=>setConfirm(false)} onConfirm={auth=>void save(auth)}/>
 </section>;
}

