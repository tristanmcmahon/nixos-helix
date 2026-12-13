"use strict";
function color(value) {
  if (typeof value === "string" && /^#[\da-f]{6}$/i.test(value)) return value.toUpperCase();
  if (Array.isArray(value) && (value.length === 3 || (value.length === 4 && value[3] === 1)) &&
      value.slice(0, 3).every(x => Number.isInteger(x) && x >= 0 && x <= 255))
    return "#" + value.slice(0, 3).map(x => x.toString(16).padStart(2,"0")).join("").toUpperCase();
  if (typeof value === "string") {
    const m = value.match(/^rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$/i);
    if (m) return color(m.slice(1).map(Number));
  }
  return null;
}

function luminance(hex) {
  const [r,g,b] = hex.slice(1).match(/../g).map(x => parseInt(x,16)/255)
    .map(x => x <= .04045 ? x/12.92 : ((x+.055)/1.055)**2.4);
  return .2126*r+.7152*g+.0722*b;
}

function contrast(a,b) {
  const x=luminance(a), y=luminance(b);
  return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);
}

function pageCSS(theme) {
  const c=theme && theme.colors;
  if (!c) return "";
  const keys=["frame","toolbar","popup","toolbar_field_text","tab_background_text",
              "toolbar_field_border","toolbar_field_border_focus","toolbar_field_highlight"];
  const v={};
  for (const key of keys) {
    v[key]=color(c[key]); if (!v[key]) return "";
  }
  const bg=v.frame, ink=v.toolbar_field_text;
  if (luminance(bg)>.15 || contrast(bg,ink)<4.5) return "";
  const safeSurface=x=>contrast(x,ink)>=4.5 ? x : bg;
  const secondary=contrast(bg,v.tab_background_text)>=4.5?v.tab_background_text:ink;
  const selection=safeSurface(v.toolbar_field_highlight);
  const roles={
    "--main-surface-primary":bg,
    "--main-surface-secondary":safeSurface(v.toolbar),
    "--main-surface-tertiary":safeSurface(v.popup),
    "--sidebar-surface-primary":safeSurface(v.toolbar),
    "--sidebar-surface-secondary":safeSurface(v.popup),
    "--sidebar-surface-tertiary":safeSurface(v.popup),
    "--composer-surface":safeSurface(v.toolbar),
    "--message-surface":selection,
    "--text-primary":ink,
    "--text-secondary":secondary,
    "--border-light":v.toolbar_field_border,
    "--border-medium":v.toolbar_field_border
  };
  return "html.dark, html[data-theme=\"dark\"], body.dark {\n" +
    Object.entries(roles).map(([k,x])=>`  ${k}: ${x} !important;`).join("\n") +
    "\n}";
}
if (typeof module !== 'undefined') module.exports={pageCSS,color,contrast};
