"use strict";
let port=null,pending=false,last="",apply=Promise.resolve(),sentAt=0;
async function reportInitial(){
  try{const t=await browser.theme.getCurrent();console.info("Helix Appearance: initial native/theme colors",t.colors||{});}catch(_){}
}
function connect(){
  if(port)return;
  try{
    const p=browser.runtime.connectNative("org.helix.appearance");
    port=p;
    p.onMessage.addListener(message=>{
      if(port!==p)return;
      pending=false;
      const t=themeFor(message&&message.palette);
      if(!t)return; // missing/invalid: last good remains
      const key=JSON.stringify(t);
      apply=apply.catch(()=>{}).then(async()=>{
        if(key===last)return;
        await browser.theme.update(t);
        last=key;
        console.info("Helix Appearance: applied",message.palette.id);
      }).catch(()=>console.warn("Helix Appearance: theme update failed"));
    });
    p.onDisconnect.addListener(()=>{if(port===p){port=null;pending=false;}});
  }catch(_){port=null;pending=false;}
}
function poll(){
  connect();
  if(port&&pending&&Date.now()-sentAt>10000){const old=port;port=null;pending=false;old.disconnect();connect();}
  if(!port||pending)return;
  try{pending=true;sentAt=Date.now();port.postMessage({op:"palette"});}catch(_){pending=false;port=null;}
}
reportInitial().finally(()=>{poll();setInterval(poll,2000);});
