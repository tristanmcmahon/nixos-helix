/* Only documented browser theme colours. No page access. */
"use strict";
const roles=["background","text","textSecondary","textMuted","warning","error","accent","accentBright","accentDeep","selection","surface","surfaceRaised","surfaceHover","border"];
function foreground(bg,preferred){
  const lum=h=>{const a=h.slice(1).match(/../g).map(v=>parseInt(v,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return .2126*a[0]+.7152*a[1]+.0722*a[2];};
  const ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
  return ratio(bg,preferred)>=4.5?preferred:ratio(bg,"#FFFFFF")>=ratio(bg,"#000000")?"#FFFFFF":"#000000";
}
function themeFor(p){
  if(!p||p.schemaVersion!==1||!["light","dark"].includes(p.appearance)||!p.colors||!roles.every(k=>typeof p.colors[k]==="string"&&/^#[0-9a-f]{6}$/i.test(p.colors[k])))return null;
  const c=p.colors, fg=bg=>foreground(bg,c.text);
  return {colors:{
    frame:c.surface,frame_inactive:c.background,tab_background_text:fg(c.surface),
    tab_selected:c.surfaceRaised,tab_text:fg(c.surfaceRaised),tab_line:c.accent,
    toolbar:c.surface,toolbar_text:fg(c.surface),bookmark_text:fg(c.surface),
    toolbar_field:c.background,toolbar_field_text:fg(c.background),
    toolbar_field_border:c.border,toolbar_field_focus:c.surfaceRaised,
    toolbar_field_text_focus:fg(c.surfaceRaised),toolbar_field_border_focus:c.accent,
    toolbar_bottom_separator:c.border,toolbar_top_separator:c.border,
    sidebar:c.surface,sidebar_text:fg(c.surface),sidebar_border:c.border,
    popup:c.surfaceRaised,popup_text:fg(c.surfaceRaised),popup_border:c.border,
    icons:fg(c.surface),icons_attention:c.accentBright
  },properties:{color_scheme:p.appearance,content_color_scheme:"system"}};
}
if(typeof module!=="undefined")module.exports={themeFor,foreground};
