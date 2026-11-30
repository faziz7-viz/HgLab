import assert from "node:assert/strict";
import test from "node:test";
const module=await import("../src/lib/citation-drawer-focus.ts").catch(()=>({})) as Record<string,any>;
function control(label:string,visible=true,inert=false){return {label,getClientRects:()=>visible?[{}]:[],closest:()=>inert?{}:null,focus(){focused=label;}};}
let focused="";
test("citation drawer wraps Tab from canonical link to Close and ShiftTab from Close to canonical link",()=>{
 assert.equal(typeof module.containCitationDrawerFocus,"function");const close=control("Close"),link=control("canonical link"),hidden=control("hidden",false),inert=control("inert",true,true);let prevented=0;
 const event=(shiftKey:boolean)=>({key:"Tab",shiftKey,preventDefault(){prevented++;},currentTarget:{querySelectorAll:()=>[close,hidden,inert,link]}});
 module.containCitationDrawerFocus(event(false),link);assert.equal(focused,"Close");
 module.containCitationDrawerFocus(event(true),close);assert.equal(focused,"canonical link");
 module.containCitationDrawerFocus(event(false),close);assert.equal(focused,"canonical link");
 module.containCitationDrawerFocus(event(true),link);assert.equal(focused,"Close");assert.equal(prevented,4);
});
test("citation drawer keeps its sole Close button focused when no canonical URL is supplied and leaves Escape native",()=>{
 const close=control("Close");let prevented=0;const event={key:"Tab",shiftKey:false,preventDefault(){prevented++;},currentTarget:{querySelectorAll:()=>[close]}};
 module.containCitationDrawerFocus(event,close);assert.equal(focused,"Close");assert.equal(prevented,1);
 module.containCitationDrawerFocus({...event,key:"Escape"},close);assert.equal(prevented,1);
});

test("Tab and ShiftTab from a focused form message use surrounding controls",()=>{
 const close=control("Close"),before=control("Previous field"),after=control("Next action"),later=control("Later link");
 const active={compareDocumentPosition:(target:unknown)=>target===close||target===before?2:4};
 const event=(shiftKey:boolean)=>({key:"Tab",shiftKey,preventDefault(){},currentTarget:{querySelectorAll:()=>[close,before,after,later]}});
 module.containCitationDrawerFocus(event(false),active);assert.equal(focused,"Next action");
 module.containCitationDrawerFocus(event(true),active);assert.equal(focused,"Previous field");
});

test("closing a source drawer focuses the library fallback if its source row leaves the search",()=>{
 const opener={isConnected:false,closest:()=>null,dataset:{drawerOpener:"library:source"}};
 const fallback={isConnected:true,focus(){focused="Library search";}};
 const restore=module.captureDrawerOpener(opener,()=>fallback);
 assert.equal(restore(),fallback);
});

test("closing a source drawer returns focus to its exact opener after the modal is removed",()=>{
 const events:string[]=[],frames:(()=>void)[]=[];
 const drawer={open:false,showModal(){this.open=true;events.push("open");},close(){this.open=false;events.push("close");}};
 const opener={isConnected:true,focus(){assert.equal(drawer.open,false);events.push("exact opener");}};
 const cleanup=module.openSourceDrawer(drawer,opener,(callback:()=>void)=>frames.push(callback));
 cleanup();
 assert.deepEqual(events,["open","close"]);
 frames[0]();
 assert.deepEqual(events,["open","close","exact opener"]);
});

test("drawers skip stale focus restoration when reopened or the opener is removed",()=>{
 let restored=0;
 const drawer={open:false,showModal(){this.open=true;},close(){this.open=false;}};
 const opener={isConnected:true,focus(){restored++;}},frames:(()=>void)[]=[];
 const schedule=(callback:()=>void)=>frames.push(callback);
 module.openSourceDrawer(drawer,opener,schedule)();
 drawer.showModal();
 frames.shift()!();
 drawer.close();
 module.openSourceDrawer(drawer,opener,schedule)();
 opener.isConnected=false;
 frames.shift()!();
 assert.equal(restored,0);
});

test("a remounted assertion opens its own disclosure and restores the exact matching slot",()=>{
 const events:string[]=[],frames:(()=>void)[]=[];
 const drawer={open:false,showModal(){this.open=true;},close(){this.open=false;}};
 const outer={open:false,parentElement:null},details={open:false,parentElement:{closest:()=>outer}};
 const owner={isConnected:true,contains:(item:unknown)=>[outer,details].includes(item as typeof details),querySelectorAll:()=>[otherAppearance,nestedOwner,exact]};
 const trigger=(drawerOpener:string,label:string,scope:unknown=owner)=>({
  isConnected:true,dataset:{drawerOpener},
  closest:(selector:string)=>selector==="details"?details:scope,
  focus(){assert.equal(details.open,true);assert.equal(outer.open,true);events.push(label);},
 });
 const original=trigger("result:pinned:assertion","original");
 const exact=trigger("result:pinned:assertion","replacement");
 const otherAppearance=trigger("result:edge:assertion","assertion in a different slot");
 const nestedOwner=trigger("result:pinned:assertion","a nested scope",{isConnected:true});
 const opener=module.captureDrawerOpener(original);
 original.isConnected=false;
 module.openSourceDrawer(drawer,opener,(callback:()=>void)=>frames.push(callback))();
 assert.equal(details.open,false);
 frames.shift()!();
 assert.equal(details.open,true);
 assert.equal(outer.open,true);
 assert.deepEqual(events,[]);
 frames.shift()!();
 assert.deepEqual(events,["replacement"]);
});

test("a remounted opener stays outside the focus path when its inspection owner is gone",()=>{
 let focused=false;
 const owner={isConnected:true,querySelectorAll(){throw Error("A detached owner has no replacement lookup.");}};
 const original={isConnected:true,dataset:{drawerOpener:"registry:record:assertion"},closest:()=>owner,focus(){focused=true;}};
 const resolve=module.captureDrawerOpener(original);
 original.isConnected=false;
 owner.isConnected=false;
 assert.equal(resolve(),null);
 assert.equal(focused,false);
});
