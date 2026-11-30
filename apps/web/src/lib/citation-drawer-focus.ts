type DrawerKeyEvent={key:string;shiftKey:boolean;preventDefault:()=>void;currentTarget:Pick<HTMLDialogElement,"querySelectorAll">};

/** Match the source drawer's explicit loop, including anchors on macOS keyboard settings. */
export function containCitationDrawerFocus(event:DrawerKeyEvent,activeElement:Element|null) {
 if(event.key!=="Tab")return;
 const controls=Array.from(event.currentTarget.querySelectorAll<HTMLElement>('a[href],button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),summary,[tabindex]:not([tabindex="-1"])'))
  .filter(element=>element.getClientRects().length>0&&!element.closest("[inert]"));
 if(!controls.length)return;
 event.preventDefault();
 const current=controls.indexOf(activeElement as HTMLElement);
 if(current>=0){
  const next=(current+(event.shiftKey?-1:1)+controls.length)%controls.length;
  controls[next]?.focus();return;
 }
 const relative=(control:HTMLElement,position:number)=>Boolean((activeElement?.compareDocumentPosition?.(control)??0)&position);
 // DOM document-position flags, relative to a programmatically focused heading or message.
 const preceding=2,following=4;
 const next=event.shiftKey?controls.findLast(control=>relative(control,preceding))??controls.at(-1):controls.find(control=>relative(control,following))??controls[0];
 next?.focus();
}

type FocusTarget=Pick<HTMLElement,"focus"|"isConnected">;
export type DrawerOpener=FocusTarget|(()=>FocusTarget|null)|null;

/** Source revalidation can remount a trigger inside a closed disclosure. */
export function captureDrawerOpener(opener:HTMLButtonElement,fallback:()=>FocusTarget|null=()=>null){
 const owner=opener.closest("[data-drawer-owner]"),slot=opener.dataset.drawerOpener;
 return ()=>{
  if(opener.isConnected)return opener;
  if(!owner?.isConnected||!slot)return fallback();
  const replacement=Array.from(owner.querySelectorAll<HTMLButtonElement>("button[data-drawer-opener]:not(:disabled)"))
   .find(button=>button.dataset.drawerOpener===slot&&button.closest("[data-drawer-owner]")===owner);
  if(!replacement)return fallback();
  for(let details=replacement.closest("details");details&&owner.contains(details);details=details.parentElement?.closest("details")??null)details.open=true;
  return replacement;
 };
}

/** Restore the explicit trigger after the browser clears modal inertness. */
export function openSourceDrawer(
 dialog:Pick<HTMLDialogElement,"showModal"|"close"|"open">,
 opener:DrawerOpener,
 schedule:(callback:()=>void)=>void=callback=>requestAnimationFrame(callback),
){
 dialog.showModal();
 return ()=>{
  dialog.close();
  function restore(target:FocusTarget|null){
   if(!dialog.open&&target?.isConnected)target.focus();
  }
  schedule(()=>{
   if(dialog.open)return;
   if(typeof opener!=="function"){restore(opener);return;}
   const target=opener();
   if(target)schedule(()=>restore(target));
  });
 };
}
