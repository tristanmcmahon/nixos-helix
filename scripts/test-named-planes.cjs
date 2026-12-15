// Mock KWin surface; this is not live compositor qualification.
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const path = require("node:path");
const output={name:"DP-3",geometry:{x:0,y:0,width:3840,height:2160}};
const desktop={name:"Desktop 1"};
const windows=[];
const actions={};
class QTimer { constructor(){ this.timeout={connect:cb=>this.callback=cb}; } start(){this.running=true;} stop(){this.running=false;} }
const workspace={screens:[output],desktops:[desktop],currentDesktop:desktop,windowList:()=>windows,raiseWindow:()=>{},activeWindow:null};
const registerShortcut=(id,caption,key,cb)=>{actions[id]=cb};
const callDBus=()=>{};
const helixPanelInset=40;
const helixGazeConfig={slots:Array.from({length:4},(_,i)=>({app:"monitor"+i,resourceName:"slot"+i}))};
function makeWindow(app,resourceName,rect,minimized=false) {return {normalWindow:true,resourceClass:app,resourceName,caption:"",output,desktops:[desktop],onAllDesktops:false,moveable:true,resizeable:true,minimizeable:true,maximizeMode:0,tile:null,fullScreen:false,noBorder:false,frameGeometry:rect,minimized};}
const code=fs.readFileSync(path.join(__dirname,"../config/workspace/recall.js"),"utf8");
const ctx=vm.createContext({workspace,QTimer,registerShortcut,callDBus,console,helixPanelInset,helixGazeConfig,makeWindow,windows,desktop,assert});
vm.runInContext(code,ctx);
vm.runInContext(`
for(const spec of layout) windows.push(makeWindow(spec.app,"",{x:spec.x,y:spec.y,width:spec.width,height:spec.height},spec.minimized));
const prime=windows.slice();workspace.activeWindow=prime[8];
for(let i=0;i<4;i++) windows.push(makeWindow("monitor"+i,"slot"+i,{x:0,y:0,width:200,height:200},true));
const gaze=windows.slice(9);
const foreign=makeWindow("other","",{x:10,y:10,width:50,height:50});windows.push(foreign);
assert.ok(enterGaze(),"enter Gaze");
assert.ok(prime.every(w=>w.minimized),"Prime hidden");
assert.ok(gaze.every(w=>!w.minimized&&w.noBorder),"Gaze shown");
assert.equal(gaze[1].frameGeometry.y,40,"top panel inset");
assert.equal(targetRect(layout.find(s=>s.name==="ghostty"),context()).y,40,"Prime shares panel inset");
assert.ok(!foreign.minimized&&workspace.currentDesktop===desktop,"unrelated window and desktop untouched");
assert.ok(leaveGaze(),"return Prime");
assert.ok(prime.every((w,i)=>w.minimized===layout[i].minimized),"prior Prime minimized state restored");
assert.ok(gaze.every(w=>w.minimized&&!w.noBorder&&w.frameGeometry.width===200),"Gaze hidden and geometry/borders restored");
foreign.fullScreen=true;assert.ok(!enterGaze(),"fullscreen guard");foreign.fullScreen=false;
windows.push(makeWindow("monitor0","slot0",{x:0,y:0,width:20,height:20},true));assert.ok(!enterGaze(),"ambiguous identity guard");windows.pop();
enterGaze();gaze[0].frameGeometry.x=3;gazeVerify.callback();assert.equal(activePlane,"Prime","geometry mismatch restores Prime");
`,ctx);
console.log("12 named Plane fixture checks passed");
