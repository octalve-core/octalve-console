"use client";
import {useEffect,useId,useRef,useState,type InputHTMLAttributes} from "react";
import {Eye,EyeOff} from "lucide-react";

type SecretProps=Omit<InputHTMLAttributes<HTMLInputElement>,"type"|"id"|"value"|"defaultValue"> & {label:string;help?:string};
const field="mt-1 min-h-11 w-full rounded-lg border border-console-line bg-white px-3 text-sm text-console-ink focus-visible:outline-2 focus-visible:outline-console-primary";

/** Only reveals unsaved input. Never accepts a saved credential as a value. */
export function CredentialInput({label,help,className,...props}:SecretProps){
 const id=useId(),input=useRef<HTMLInputElement>(null),[visible,setVisible]=useState(false);
 useEffect(()=>{
  const node=input.current,form=node?.form;
  const hide=()=>{if(node)node.type="password";setVisible(false);};
  form?.addEventListener("reset",hide);form?.addEventListener("submit",hide);
  const visibility=()=>{if(document.hidden)hide();};
  document.addEventListener("visibilitychange",visibility);
  return()=>{form?.removeEventListener("reset",hide);form?.removeEventListener("submit",hide);document.removeEventListener("visibilitychange",visibility);};
 },[]);
 return <div className="min-w-0">
  <label htmlFor={id} className="block text-xs text-console-ink">{label}</label>
  <div className="relative">
   <input {...props} ref={input} id={id} type={visible?"text":"password"} spellCheck={false} autoCapitalize="none" autoCorrect="off" aria-describedby={help?id+"-help":undefined} className={(className??field)+" pr-12"}/>
   <button type="button" aria-label={(visible?"Hide ":"Show ")+label} aria-controls={id} onClick={()=>setVisible(v=>!v)} className="absolute inset-y-1 right-1 flex min-w-10 items-center justify-center rounded-md text-console-muted hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-console-primary">
    {visible?<EyeOff aria-hidden="true" className="size-4"/>:<Eye aria-hidden="true" className="size-4"/>}
   </button>
  </div>
  {help?<p id={id+"-help"} className="mt-1 text-xs leading-5 text-console-muted">{help}</p>:null}
 </div>;
}

/** One accessible native input, two visual groups. FormData always has six raw digits. */
export function AuthenticatorInput({name,label="Authenticator code",value,onValueChange}:{name:string;label?:string;value?:string;onValueChange?:(value:string)=>void}){
 const id=useId(),input=useRef<HTMLInputElement>(null);
 const [local,setLocal]=useState(""),[focused,setFocused]=useState(false),[caret,setCaret]=useState(0);
 const digits=value??local;
 const setDigits=(next:string)=>{setLocal(next);onValueChange?.(next);};
 useEffect(()=>{
  const form=input.current?.form;
  const clear=()=>{setLocal("");setCaret(0);};
  form?.addEventListener("reset",clear);
  return()=>form?.removeEventListener("reset",clear);
 },[]);
 return <div className="min-w-0">
  <label htmlFor={id} className="block text-xs text-console-ink">{label}</label>
  <div className="relative mt-1 inline-flex max-w-full rounded-lg">
   <div aria-hidden="true" className="pointer-events-none flex min-w-0 gap-2.5">
    {[0,3].map(start=><div key={start} className="flex min-w-0 gap-1">
     {[0,1,2].map(offset=>{const i=start+offset;return <span key={i} className={"flex h-11 w-9 min-w-0 items-center justify-center rounded-md border bg-white text-lg tabular-nums sm:w-10 "+(focused&&Math.min(caret,5)===i?"border-console-primary ring-2 ring-blue-100":"border-console-line")}>{digits[i]??""}</span>;})}
    </div>)}
   </div>
   <input ref={input} id={id} name={name} type="text" inputMode="numeric" autoComplete="one-time-code" required pattern="[0-9]{6}" maxLength={6} spellCheck={false} autoCapitalize="off" value={digits}
    onChange={e=>{const value=e.currentTarget.value.replace(/[^0-9]/g,"").slice(0,6);setDigits(value);setCaret(e.currentTarget.selectionStart??value.length);}}
    onPaste={e=>{const value=e.clipboardData.getData("text").trim();if(/^[0-9]{3}[\s-]?[0-9]{3}$/.test(value)){e.preventDefault();setDigits(value.replace(/\D/g,""));setCaret(6);}}}
    onFocus={()=>{setFocused(true);setCaret(input.current?.selectionStart??digits.length);}} onBlur={()=>setFocused(false)} onSelect={e=>setCaret(e.currentTarget.selectionStart??digits.length)}
    className="absolute inset-0 h-full w-full cursor-text rounded-lg border-0 bg-transparent text-transparent caret-transparent selection:bg-transparent focus:outline-none focus-visible:ring-2 focus-visible:ring-console-primary"
   />
  </div>
 </div>;
}
