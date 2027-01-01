"use strict";
const fs=require("node:fs"),path=require("node:path");
const root=path.resolve(__dirname,"../src");
const read=file=>fs.readFileSync(path.join(root,file),"utf8");
function must(file,parts){const body=read(file);for(const item of parts)if(!body.includes(item))throw Error(file+": missing "+item);}
must("components/layout/DashboardShell.tsx",["ConsoleMobileDrawer","DashboardSidebar","DashboardHeader","href=\"#console-main\"","m.skip","id=\"console-main\"","min-h-dvh"]);
must("components/layout/DashboardSidebar.tsx",["getDashboardNavGroups(role)","ConsoleNavigationGroup","bg-console-sidebar","CloudBrandLogo"]);
must("components/layout/DashboardSidebar.tsx",["[scrollbar-width:none]","[&::-webkit-scrollbar]:hidden"]);
must("components/layout/DashboardShell.tsx",["ConsoleMobileBottomNav role={role}","pb-[calc(7rem+env(safe-area-inset-bottom))] lg:pb-4","onMore={()=>setSidebarOpen(true)}"]);
must("features/shell/components/ConsoleMobileBottomNav.tsx",["getDashboardNavGroups(role)","primary[role]","aria-current","aria-haspopup=\"dialog\"","pb-[max(0.65rem,env(safe-area-inset-bottom))]","onClick={onMore}","grid-cols-5"]);
must("features/shell/lib/navigation-icons.ts",["navigationIcons","DashboardNavIcon","LucideIcon"]);
must("features/shell/components/ConsoleNavigationGroup.tsx",["navigationIcons[item.icon]"]);
must("components/data/WorkspaceQuickActions.tsx",["WorkspaceGrid variant=\"quickActions\"","role:DashboardRole","/client/domains/register","ConsoleIconTile","translateNavigationLabel"]);
must("components/data/WorkspaceMetricTile.tsx",["Panel","ConsoleIconTile","text-xl font-medium"]);
must("components/design-system/WorkspaceGrid.tsx",["variants[variant]","2xl:grid-cols-6","2xl:grid-cols-5","sm:grid-cols-4"]);
must("features/admin/views/AdminResourceListView.tsx",["DirectoryLoadingSkeleton","adminResourceConfig","config.loader()","unwrapAdminList"]);
must("components/design-system/DirectoryLoadingSkeleton.tsx",["aria-busy=","animate-pulse","motion-reduce:animate-none","md:hidden","hidden p-4 md:block"]);
must("components/shared-commerce/CloudLoader.tsx",['<picture','data-cloud-loader','aria-hidden="true"','media="(prefers-reduced-motion: no-preference)"','srcSet="/branding/octalve-cloud-loader.gif"','src="/branding/octalve-cloud-loader.svg"','alt=""']);
must("components/design-system/ActionButton.tsx",["<CloudLoader","disabled={disabled||loading}","aria-busy={loading||undefined}"]);
must("components/feedback/LoadingState.tsx",["<CloudLoader","role=\"status\"","aria-busy=\"true\""]);
must("features/auth/views/LoginPageClient.tsx",["<CloudLoader","disabled={isSubmitting||retrySeconds>0}"]);
must("features/shell/components/ConsoleNavigationGroup.tsx",["aria-current","DashboardNavGroup","onNavigate","item.href"]);
must("features/shell/components/ConsoleMobileDrawer.tsx",['role="dialog"','aria-modal="true"','event.key==="Escape"','event.key!=="Tab"','document.body.style.overflow']);
must("features/shell/components/ConsolePageSearch.tsx",["getDashboardNavGroups(role)","m.searchResults","aria-label={m.searchLabel}","translateNavigationLabel(page.label,locale)","event.key===\"Escape\""]);
must("features/shell/components/ConsoleAccountMenu.tsx",["useAuth","onLogout();","aria-expanded={open}","event.key===\"Escape\""]);
must("features/auth/components/AuthLayout.tsx",["AuthBrandLogo","styles.art","styles.frame","https://cloud.octalve.com","https://octalve.com","authFieldIcons"]);
must("features/auth/components/AuthFormControls.tsx",["AuthPasswordInput","AuthInput","AuthButton","useId","aria-invalid","aria-describedby","Show password"]);
must("components/layout/RoleGuard.tsx",["useAuth","allowed.includes(user.role)","router.replace"]);
must("lib/i18n/dictionary.ts",["skip: \"Skip to main content\"","skip: \"Aller au contenu principal\"","searchResults: \"Console search results\"","searchResults: \"Résultats de la recherche\""]);
for(const file of ["LoginPageClient.tsx","SignupPageClient.tsx","ForgotPasswordPageClient.tsx","ResetPasswordConfirmPageClient.tsx"]){
 const body=read("features/auth/views/"+file);
 if(/className="auth-(?:form|terms|inline|secondary|submit|helper)/.test(body))throw Error(file+": legacy auth form classes still required");
 if(!body.includes("AuthLayout"))throw Error(file+": auth frame missing");
}
// Batch C: approved private auth-frame CSS replaces global .grid dependence.
const approvedAuthModule="features/auth/components/AuthLayout.module.css";
if(!fs.existsSync(path.join(root,approvedAuthModule)))throw Error("Approved auth frame CSS Module missing");
const authCss=read(approvedAuthModule);
for(const token of [".frame",".art","--auth-brand","@media (max-width:750px)"])
 if(!authCss.includes(token))throw Error("Approved auth CSS incomplete: "+token);
if(authCss.includes(":global("))throw Error("Auth Module must not create global CSS");
for(const file of ["components/layout/DashboardHeader.tsx","components/layout/DashboardSidebar.tsx","components/layout/DashboardShell.tsx","features/auth/components/AuthLayout.tsx","features/auth/components/AuthFormControls.tsx"]){
 const source=read(file);
 const imports=[...source.matchAll(/from\s*["']([^"']+\.css)["']/g)].map(match=>match[1]);
 const allowed=(file==="features/auth/components/AuthLayout.tsx"||file==="features/auth/components/AuthFormControls.tsx")?["./AuthLayout.module.css"]:[];
 if(JSON.stringify(imports)!==JSON.stringify(allowed)||source.includes('className="oct-'))
  throw Error(file+": unreviewed stylesheet import or legacy auth selector");
 if(file==="features/auth/components/AuthLayout.tsx"&&source.includes('className="grid '))
  throw Error("Auth frame still relies on conflicting global .grid");
}
const navigations=read("lib/navigation/dashboard-nav.ts");
for(const role of ["adminNavGroups","staffNavGroups","clientNavGroups"])if(!navigations.includes("export const "+role))throw Error("Lost role navigation: "+role);
if(process.argv.includes("--built")){
 const dir=path.resolve(__dirname,"../.next/static");
 const css=[];
 function walk(folder){if(!fs.existsSync(folder))return;for(const item of fs.readdirSync(folder,{withFileTypes:true})){
  const name=path.join(folder,item.name);if(item.isDirectory())walk(name);else if(name.endsWith(".css"))css.push(name);
 }}
 walk(dir);if(!css.length)throw Error("No generated CSS assets");
 const output=css.map(name=>fs.readFileSync(name,"utf8")).join("\n");
 for(const selector of [".bg-console-sidebar",".bg-console-canvas",".text-console-ink",".text-console-primary"])
  if(!output.includes(selector))throw Error("Shell Tailwind token not emitted: "+selector);
}
console.log("PASS: Batch 2 role shell, keyboard mobile drawer, login/signup/reset styling and Tailwind output");

must("components/design-system/Panel.tsx",["shadow-console-surface"]);
