const assert=require("node:assert/strict");
const {themeFor,foreground}=require("./extension/palette.js");
const roles=["background","text","textSecondary","textMuted","warning","error","accent","accentBright","accentDeep","selection","surface","surfaceRaised","surfaceHover","border"];
const colors=Object.fromEntries(roles.map(k=>[k,"#123456"]));
assert.equal(themeFor({schemaVersion:1,appearance:"dark",colors}).colors.tab_line,"#123456");
assert.equal(themeFor({schemaVersion:2,appearance:"dark",colors}),null);
assert.equal(foreground("#FFFF00","#E4E8E5"),"#000000");
assert.equal(foreground("#000000","#E4E8E5"),"#E4E8E5");
console.log("Firefox palette mapping PASS");
