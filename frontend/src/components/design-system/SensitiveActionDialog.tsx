"use client";
import {useEffect,useId,useRef,type FormEvent} from "react";
import {ShieldCheck} from "lucide-react";
export type StepUpCredentials={confirm_password:string;totp_code:string};
export function SensitiveActionDialog({open,title,busy,error,onClose,onConfirm}:{open:boolean;title:string;busy:boolean;error?:string;onClose:()=>void;onConfirm:(credentials:StepUpCredentials)=>void}){
 const dialog=useRef<HTMLDialogElement>(null),form=useRef<HTMLFormElement>(null),origin=useRef<HTMLElement|null>(null),id=useId();
 useEffect(()=>{
  const el=dialog.current;if(!el)return;
  if(open&&!el.open){origin.current=document.activeElement instanceof HTMLElement?document.activeElement:null;form.current?.reset();el.showModal();}
  if(!open&&el.open){el.close();form.current?.reset();origin.current?.focus({preventScroll:true});}
  return()=>{if(el.open){el.close();form.current?.reset();origin.current?.focus({preventScroll:true});}};
 },[open]);
 function submit(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(busy)return;const data=new FormData(e.currentTarget);
  const credentials={confirm_password:String(data.get("confirm_password")||""),totp_code:String(data.get("totp_code")||"")};
  e.currentTarget.reset();onConfirm(credentials);
 }
 const field="mt-1 w-full rounded-xl border border-console-line px-3 py-3 text-sm focus-visible:outline-2 focus-visible:outline-console-primary";
 return <dialog ref={dialog} aria-labelledby={id} onCancel={e=>{e.preventDefault();if(!busy)onClose();}} className="m-auto w-[calc(100%-2rem)] max-w-md rounded-2xl border border-console-line p-0 text-console-ink shadow-xl backdrop:bg-slate-950/60">
  {open?<form ref={form} onSubmit={submit} className="space-y-4 p-6" autoComplete="off">
   <div className="flex items-center gap-3"><span className="grid size-10 place-items-center rounded-xl bg-blue-50 text-console-primary"><ShieldCheck className="size-5"/></span><h2 id={id} className="text-lg font-semibold">{title}</h2></div>
   <p className="text-sm text-console-muted">Confirm with your account password and a fresh authenticator code.</p>
   <label className="block text-sm">Account password<input className={field} type="password" name="confirm_password" autoComplete="current-password" required maxLength={512}/></label>
   <label className="block text-sm">Authenticator code<input className={field} name="totp_code" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="one-time-code" required/></label>
   {error?<p role="alert" className="text-sm text-rose-700">{error}</p>:null}
   <div className="flex justify-end gap-2"><button type="button" disabled={busy} onClick={onClose} className="rounded-lg border border-console-line px-4 py-2.5 text-sm">Cancel</button><button type="submit" disabled={busy} className="rounded-lg bg-console-primary px-4 py-2.5 text-sm font-medium text-white disabled:opacity-50">{busy?"Confirming…":"Confirm"}</button></div>
  </form>:null}
 </dialog>;
}
