/* global browser, pageCSS */
"use strict";
const origin = "https://chatgpt.com/*";
const applied = new Map();
let queue = Promise.resolve();
function schedule() {
  queue = queue.catch(()=>{}).then(refresh).catch(()=>{});
}
async function refresh() {
  const tabs = await browser.tabs.query({url: origin});
  for (const tab of tabs) {
    if (tab.id === undefined || tab.incognito) continue;
    const css = pageCSS(await browser.theme.getCurrent(tab.windowId));
    const old = applied.get(tab.id);
    if (old === css) continue;
    if (old) await browser.tabs.removeCSS(tab.id,{code:old,cssOrigin:"user"}).catch(()=>{});
    applied.delete(tab.id);
    if (css) {
      try {
        await browser.tabs.insertCSS(tab.id,{code:css,cssOrigin:"user",runAt:"document_end"});
        applied.set(tab.id,css);
      } catch (_) { /* Page navigation or unavailable tab: next event retries. */ }
    }
  }
}
browser.theme.onUpdated.addListener(schedule);
browser.tabs.onUpdated.addListener((id,change)=>{
  if (change.status === "loading") applied.delete(id);
  if (change.status === "complete") schedule();
});
browser.tabs.onRemoved.addListener(id=>applied.delete(id));
schedule();
