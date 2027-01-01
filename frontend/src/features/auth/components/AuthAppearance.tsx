"use client";

import type {ReactNode} from "react";
import {useEffect,useState} from "react";
import {Moon,Sun} from "lucide-react";

type Background="dark"|"light";
const preferenceKey="octalve.auth.background";

/** Decorative authentication appearance only. No account, session or API authority. */
export function AuthAppearance({className,children}:{className:string;children:ReactNode}){
  const [background,setBackground]=useState<Background>("dark");
  useEffect(()=>{
    try {
      const saved=window.localStorage.getItem(preferenceKey);
      if(saved==="light"||saved==="dark")setBackground(saved);
    } catch { /* Storage unavailable: the dark default remains usable. */ }
  },[]);
  const light=background==="light";
  function toggle(){
    const next=light?"dark":"light";
    setBackground(next);
    try { window.localStorage.setItem(preferenceKey,next); }
    catch { /* The choice still works for this screen. */ }
  }
  return (
    <main id="main" data-auth-theme={background}
      className={`${className} gap-6 overflow-hidden max-[750px]:gap-0 ${light?"bg-white":"bg-[#07111f]"}`}>
      <div aria-hidden="true"
        className={`pointer-events-none absolute inset-0 -z-[1] ${light?"bg-[radial-gradient(ellipse_at_16%_90%,#eaf2fd,transparent_57%)]":"bg-[radial-gradient(ellipse_at_16%_90%,#142d4e,transparent_61%)]"}`}/>
      <button type="button" onClick={toggle}
        aria-label={light?"Switch to dark background":"Switch to light background"}
        title={light?"Switch to dark background":"Switch to light background"}
        className={`absolute right-5 top-5 z-20 inline-flex min-h-11 items-center gap-2 rounded-full border px-3.5 text-xs font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-octalve-blue max-[750px]:right-3.5 max-[750px]:top-3 ${light?"border-slate-200 bg-white text-slate-700 hover:bg-slate-50":"border-white/20 bg-[#122136] text-slate-100 hover:bg-[#20324c]"}`}>
        {light?<Moon className="size-4" aria-hidden="true"/>:<Sun className="size-4" aria-hidden="true"/>}
        {light?"Dark":"Light"}
      </button>
      <div data-auth-artwork aria-hidden="true"
        className="pointer-events-none relative min-w-0 flex-1 self-stretch max-[750px]:h-[clamp(112px,32vw,180px)] max-[750px]:w-full max-[750px]:flex-none">
        {/* eslint-disable-next-line @next/next/no-img-element -- optimized same-origin decorative WebP, shared across both appearances. */}
        <img src="/branding/octalve-auth-sculpture.webp" alt="" width={960} height={960} decoding="async" draggable={false}
          className="absolute -bottom-[48px] -left-[55px] block h-auto translate-y-[6%] max-h-[72dvh] w-[calc(100%+55px)] max-w-[660px] object-contain object-left-bottom max-[750px]:-bottom-3 max-[750px]:left-1/2 max-[750px]:max-h-none max-[750px]:w-[clamp(155px,49vw,225px)] max-[750px]:-translate-x-1/2 max-[750px]:translate-y-0 max-[750px]:object-[center_calc(100%+clamp(6px,1.96vw,9px))]"/>
      </div>
      {children}
    </main>
  );
}
