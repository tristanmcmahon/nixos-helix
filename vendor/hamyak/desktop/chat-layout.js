/* Google Chat: remove chrome at its layout boundaries, not by slicing pixels.
 * Runs in the isolated JS world. No message extraction or remote calls. */
(() => {
  if(location.origin !== "https://chat.google.com") return {ok:false};
  if(!document.head || !document.body) return {ok:false,reason:"document-not-ready"};
  const enabled=COMPACT;
  const fill="data-hamyak-fill";
  const reclaim="data-hamyak-reclaim";
  const base="data-hamyak-compact";
  const attr="data-hamyak-chrome";
  const square="data-hamyak-square";
  let style=document.getElementById("hamyak-layout");
  if(!style){
    style=document.createElement("style");style.id="hamyak-layout";
    document.head.append(style);
  }
  style.textContent='[data-hamyak-chrome]{display:none!important}[data-hamyak-square]{border-radius:0!important} html[data-hamyak-compact],html[data-hamyak-compact] body{background:CANVAS_BACKGROUND!important}[data-hamyak-fill]{height:var(--hamyak-fill-height)!important;min-height:var(--hamyak-fill-height)!important;max-height:none!important}[data-hamyak-reclaim]{margin-inline-start:0!important;padding-inline-start:0!important}[data-hamyak-pair]{display:flex!important;flex-direction:row!important}[data-hamyak-pair]>[data-hamyak-pane=conversation]{order:2!important;flex:1 1 0!important;min-width:0!important;max-width:none!important}[data-hamyak-pair]>[data-hamyak-pane=divider]{order:1!important}[data-hamyak-pair]>[data-hamyak-pane=recent]{order:0!important;flex:0 0 var(--hamyak-recent-width)!important;min-width:0!important;max-width:none!important}[data-hamyak-nav-reserve]{display:none!important}[data-hamyak-flow-expand]{margin-left:var(--hamyak-flow-margin)!important;width:var(--hamyak-flow-width)!important;max-width:none!important;min-width:0!important;flex:1 1 var(--hamyak-flow-width)!important;box-sizing:border-box!important}';
  const old=document.getElementById("hamyak-square-canvas");
  if(old)old.remove();
  // Measure natural layout with the previous edits temporarily lifted.
  document.querySelectorAll("["+attr+"],["+square+"],["+fill+"],["+reclaim+"],["+base+"]").forEach(e=>{
    e.removeAttribute(attr);e.removeAttribute(square);e.removeAttribute(fill);e.removeAttribute(reclaim);e.removeAttribute(base);e.style.removeProperty("--hamyak-fill-height");
  });
  document.querySelectorAll("[data-hamyak-pair],[data-hamyak-pane],[data-hamyak-wide],[data-hamyak-nav-reserve],[data-hamyak-flow-expand]").forEach(e=>{
    for(const a of ["data-hamyak-pair","data-hamyak-pane","data-hamyak-wide","data-hamyak-nav-reserve","data-hamyak-flow-expand"])e.removeAttribute(a);
    for(const p of ["--hamyak-recent-width","--hamyak-pair-top","--hamyak-pair-width","--hamyak-pair-height","--hamyak-flow-margin","--hamyak-flow-width"])e.style.removeProperty(p);
  });
  document.querySelectorAll("[data-hamyak-tone]").forEach(e=>e.removeAttribute("data-hamyak-tone"));
  if(!enabled)return {ok:true,mode:"full"};
  document.documentElement.setAttribute(base,"");
  const W=innerWidth,H=innerHeight;
  const rect=e=>e.getBoundingClientRect();
  const visible=e=>{const r=rect(e);return r.width>0&&r.height>0&&getComputedStyle(e).visibility!=="hidden"};
  const ancestors=e=>{const a=[];for(;e&&e!==document.body&&e!==document.documentElement;e=e.parentElement)a.push(e);return a};
  const unique=a=>[...new Set(a)];
  // At narrower widths Google replaces the search input with a button.
  // Only use top-row controls as header anchors.
  const topControl=e=>{const r=rect(e);return visible(e)&&r.top>=-2&&r.top<100&&r.bottom<=135;};
  const search=unique([
    ...document.querySelectorAll('input[placeholder="Search chat" i],input[aria-label="Search chat" i],[role="combobox"][aria-label="Search chat" i]'),
    ...[...document.querySelectorAll('button,[role="button"],[role="search"],[role="searchbox"]')].filter(e=>
      /^(search|search chat|search in chat|search messages)(?:\s*\([^)]*\))?$/i.test((e.getAttribute("aria-label")||e.getAttribute("title")||e.getAttribute("data-tooltip")||"").trim()))
  ]).filter(topControl);
  const banner=[...document.querySelectorAll('header,[role="banner"]')].filter(topControl);
  const exactText=(text)=>[...document.querySelectorAll('h1,h2,h3,[role="heading"],span,div')].filter(e=>e.childElementCount===0&&e.textContent.trim()===text&&visible(e));
  const today=exactText("Today"),earlier=exactText("Earlier");
  // A recent-list heading is the guard: do not hide an ancestor of it.
  const headings=[...today,...earlier];
  const hasHeading=e=>headings.some(h=>e.contains(h));
  const sections=[...document.querySelectorAll('[data-section-type="1"],[data-section-type="2"],[data-section-type="10"]')].filter(visible);
  const newChat=[...document.querySelectorAll('[aria-label],[title]')].filter(e=>visible(e)&&/^(new chat|start a chat|start new chat)$/i.test((e.getAttribute('aria-label')||e.title||'').trim()));
  const navSeeds=[...sections,...newChat];
  const nav=unique(navSeeds.flatMap(ancestors)).filter(e=>{
    const r=rect(e);
    return r.left<24&&r.width>=36&&r.width<=Math.min(360,W*.46)&&r.height>=H*.55&&r.top<150&&!hasHeading(e)&&!search.some(s=>e.contains(s));
  }).sort((a,b)=>rect(b).width-rect(a).width||rect(b).height-rect(a).height)[0];
  const header=unique([...search,...banner].flatMap(ancestors)).filter(e=>{
    const r=rect(e);return r.top>=-2&&r.top<18&&r.height>=30&&r.height<=125&&r.width>=W*.75&&!hasHeading(e);
  }).sort((a,b)=>rect(b).width-rect(a).width||rect(b).height-rect(a).height)[0];
  const sideSeeds=[...document.querySelectorAll('[aria-label],[title]')].filter(e=>visible(e)&&/^(google calendar|calendar|google keep|keep|google tasks|tasks|contacts|google contacts|side panel)$/i.test((e.getAttribute('aria-label')||e.title||'').trim()));
  const side=unique(sideSeeds.flatMap(ancestors)).filter(e=>{
    const r=rect(e);return r.right>=W-24&&r.width>=24&&r.width<=100&&r.height>=H*.5&&!hasHeading(e);
  }).sort((a,b)=>rect(b).width-rect(a).width||rect(b).height-rect(a).height)[0];
  // Never remove an ancestor of the actual conversation composer.
  const composers=[...document.querySelectorAll('[contenteditable="true"],textarea,[role="textbox"]')].filter(e=>visible(e)&&rect(e).top>H*.35);
  const safe=e=>e&&!composers.some(c=>e.contains(c));
  if(safe(nav))nav.setAttribute(attr,"navigation");
  if(safe(header))header.setAttribute(attr,"header");
  if(safe(side))side.setAttribute(attr,"side");
  // Removing the header can leave the original calc(100vh - header)
  // height on the content shell. Identify the common recent-list/conversation
  // container by live geometry, and reclaim only the missing vertical space.
  const lower=composers.filter(e=>rect(e).left>W*.35);
  const recent=unique(headings.flatMap(ancestors));
  const broad=recent.filter(e=>{
    const r=rect(e);
    return r.top>=-2&&r.top<24&&r.left>=-2&&r.left<120&&r.right>=W-90&&
      r.width>=W*.72&&r.height>=H*.6&&H-r.bottom>=16&&H-r.bottom<=145&&
      (!lower.length||lower.some(c=>e.contains(c)));
  });
  const shell=broad.sort((a,b)=>rect(b).width-rect(a).width||rect(b).height-rect(a).height)[0];
  let gap=0;
  if(shell){
    const r=rect(shell);gap=Math.round(H-r.bottom);
    shell.style.setProperty("--hamyak-fill-height",Math.floor(H-Math.max(0,r.top))+"px");
    shell.setAttribute(fill,"");
  }
  // Reclaim an actual reserved left inset on a broad content ancestor,
  // not the recent-list padding or any message/composer container.
  const inset=recent.filter(e=>{
    const r=rect(e),s=getComputedStyle(e);
    return r.top<36&&r.right>=W-90&&r.width>=W*.72&&r.height>=H*.6&&
      ((parseFloat(s.marginInlineStart)>=35&&parseFloat(s.marginInlineStart)<=120)||
       (parseFloat(s.paddingInlineStart)>=35&&parseFloat(s.paddingInlineStart)<=120));
  }).sort((a,b)=>rect(b).width-rect(a).width)[0];
  if(inset)inset.setAttribute(reclaim,"");
  // Attended geometry (1043 x 552): flex row at x=250, width 777;
  // direct children list=320, divider=8, conversation=449. The prior
  // two-child matcher rejected the real three-child row.
  const recentAnchor=headings.find(e=>visible(e));
  const empty=exactText("Select a conversation to view").filter(visible);
  const conversationAnchors=unique([...composers.filter(e=>visible(e)),...empty]);
  let pairMatched=false,gutterReclaimed=false,pairBounds=null,pairReason="no-match";
  let actualList=null,actualPair=null;
  const expansionAttempts=[];
  const bounds=e=>{const r=rect(e);return [r.x,r.y,r.width,r.height].map(Math.round);};
  const accessible=e=>{
    const r=rect(e);
    // Ensure at least one interior point is actually hit-testable, not clipped.
    return [.25,.5,.75].some(f=>{
      const x=r.left+r.width*.5,y=r.top+r.height*f;
      if(x<0||x>=W||y<0||y>=H)return false;
      const hit=document.elementFromPoint(x,y);
      return hit&&(hit===e||e.contains(hit));
    });
  };
  if(recentAnchor && W>=680){
    for(const parent of ancestors(recentAnchor).slice(1)){
      const pr=rect(parent),ps=getComputedStyle(parent);
      if(ps.display!=="flex"||pr.width<W*.55||pr.height<H*.55)continue;
      const children=[...parent.children].filter(e=>visible(e)&&!["absolute","fixed"].includes(getComputedStyle(e).position));
      if(children.length!==2&&children.length!==3)continue;
      const list=children.find(e=>e.contains(recentAnchor));
      if(!list)continue;
      const l=rect(list);
      // A real recent list must own its scrolling content.
      if(![list,...list.querySelectorAll("div,section")].some(e=>{
        const s=getComputedStyle(e),r=rect(e);
        return /^(auto|scroll)$/.test(s.overflowY)&&r.height>H*.25;
      }))continue;
      const others=children.filter(e=>e!==list);
      const divider=others.find(e=>{
        const r=rect(e);
        return r.width>=1&&r.width<=18&&r.height>=l.height*.85&&Math.abs(r.top-l.top)<12;
      });
      const candidates=others.filter(e=>e!==divider);
      if(candidates.length!==1)continue;
      const conversation=candidates[0],c=rect(conversation);
      if(l.width<200||c.width<200||l.height<H*.45||c.height<H*.45||
         l.right>c.left+8||Math.abs(l.top-c.top)>12||Math.abs(l.height-c.height)>24||
         Math.abs(l.left-pr.left)>12||Math.abs(c.right-pr.right)>16)continue;
      if(divider){
        const d=rect(divider);
        if(Math.abs(d.left-l.right)>4||Math.abs(c.left-d.right)>4)continue;
      }
      // A three-part row with the observed thin divider is strong structural
      // evidence even if Google's conversation prompt is not a leaf node.
      if(conversationAnchors.some(a=>list.contains(a)))continue;
      if(!divider&&!conversationAnchors.some(a=>conversation.contains(a)))continue;
      parent.setAttribute("data-hamyak-pair","");
      list.setAttribute("data-hamyak-pane","recent");
      conversation.setAttribute("data-hamyak-pane","conversation");
      if(divider)divider.setAttribute("data-hamyak-pane","divider");
      parent.style.setProperty("--hamyak-recent-width",Math.round(l.width)+"px");
      const valid=()=>{
        const nl=rect(list),nc=rect(conversation);
        return nc.width>=200&&nl.width>=200&&nl.right<=nc.left+4&&
          nl.left>=-2&&nc.right<=W+4&&
          accessible(list)&&accessible(conversation);
      };
      if(!valid()){
        parent.removeAttribute("data-hamyak-pair");
        parent.style.removeProperty("--hamyak-recent-width");
        for(const child of children)child.removeAttribute("data-hamyak-pane");
        pairReason="pair-geometry-rejected";continue;
      }
      pairMatched=true;actualList=list;pairReason="original-order";
      actualPair=parent;
      // Reclaim the layout allocation at its boundary. Keep the conversation
      // row in flow, so ancestor clipping/containing blocks cannot strand it.
      if(safe(header)&&pr.left>=40&&pr.left<=W*.4&&pr.right<=W+4){
        const baselineRight=pr.right, baselineHeight=pr.height;
        const fits=()=>{
          const r=rect(parent);
          return valid()&&Math.abs(r.left)<=4&&
            r.right>=baselineRight-8&&r.right<=W+4&&
            r.width>=pr.width+pr.left-10&&r.height>=baselineHeight-12;
        };
        const record=(method,e)=>{
          if(expansionAttempts.length>=12)return;
          expansionAttempts.push({method,target:e.tagName.toLowerCase(),targetBox:bounds(e),
            row:bounds(parent),list:bounds(list),conversation:bounds(conversation),
            listHit:accessible(list),conversationHit:accessible(conversation)});
        };
        // First collapse the reserved wrapper of the already hidden nav,
        // but only if it occupies precisely the unused left strip and has
        // no remaining visible controls. No unrelated sibling is hidden.
        if(nav&&nav.hasAttribute(attr)){
          for(const wrapper of ancestors(nav).slice(1)){
            const r=rect(wrapper);
            if(wrapper.contains(parent)||wrapper.contains(recentAnchor))break;
            if(r.left<-2||r.left>12||Math.abs(r.right-pr.left)>16||
               r.height<pr.height*.8||r.width<40)continue;
            if([...wrapper.querySelectorAll('button,a,input,textarea,[role="button"],[role="link"],[contenteditable="true"]')].some(visible))continue;
            wrapper.setAttribute("data-hamyak-nav-reserve","");
            record("collapse-hidden-nav-wrapper",wrapper);
            if(fits()){
              gutterReclaimed=true;pairReason="navigation-reserve-collapsed";break;
            }
            wrapper.removeAttribute("data-hamyak-nav-reserve");
          }
        }
        // If the content is explicitly offset instead of sharing a flex
        // sibling, adjust the outermost content box at the observed boundary.
        // Only try boxes with the same measured left/right edges as the row,
        // whose parent spans the freed space. Roll back on any failed check.
        if(!gutterReclaimed){
          const chain=ancestors(parent).reverse();
          for(const target of chain){
            const r=rect(target),p=target.parentElement;
            if(!p||target===document.body||target===document.documentElement)continue;
            const b=rect(p),s=getComputedStyle(target);
            if(Math.abs(r.left-pr.left)>8||Math.abs(r.right-pr.right)>16||
               r.height<pr.height*.8||b.left>8||b.right<pr.right-8||
               s.display==="inline"||s.display==="contents"||
               s.position==="absolute"||s.position==="fixed")continue;
            const gap=r.left-Math.max(0,b.left);
            const margin=parseFloat(s.marginLeft)||0;
            target.style.setProperty("--hamyak-flow-margin",Math.round(margin-gap)+"px");
            target.style.setProperty("--hamyak-flow-width",Math.round(r.width+gap)+"px");
            target.setAttribute("data-hamyak-flow-expand","");
            record("expand-content-boundary",target);
            if(fits()){
              gutterReclaimed=true;pairReason="content-boundary-expanded";break;
            }
            target.removeAttribute("data-hamyak-flow-expand");
            target.style.removeProperty("--hamyak-flow-margin");
            target.style.removeProperty("--hamyak-flow-width");
          }
        }
        if(!gutterReclaimed)pairReason="in-flow-expansion-rejected";
      }
      pairBounds={row:bounds(parent),list:bounds(list),conversation:bounds(conversation),divider:divider?bounds(divider):null};
      break;
    }
  }
  // Cosmetic only: the native layout and Google sizing rules are unchanged.
  // Short recent-list group cards can be less than 180px high. Limit the
  // smaller threshold to the left column, within a recent heading ancestor.
  const recentColumn=actualList||recent.filter(e=>{
    const r=rect(e);
    return r.width>=200&&r.width<=Math.min(650,W*.45)&&r.height>=H*.5&&
      r.left>=0&&r.left<W*.45&&headings.every(h=>e.contains(h))&&
      !composers.some(c=>e.contains(c));
  }).sort((a,b)=>rect(a).width-rect(b).width)[0];
  if(recentColumn){
    const p=rect(recentColumn);
    for(const e of recentColumn.querySelectorAll('div,section,ul')){
      const r=rect(e),cs=getComputedStyle(e);
      if(r.width>=p.width*.72&&r.height>=75&&r.height<180&&
         !headings.some(h=>e.contains(h))&&
         !e.closest('[role="dialog"],[role="menu"],[role="tooltip"]')&&
         [cs.borderTopLeftRadius,cs.borderTopRightRadius,cs.borderBottomLeftRadius,cs.borderBottomRightRadius].some(v=>parseFloat(v)>=8))
        e.setAttribute(square,"");
    }
  }
  // Only square substantial panels. Keep message bubbles, avatars and menus.
  for(const e of document.querySelectorAll('div,section,main')){
    const r=rect(e);
    if(r.width<180||r.height<180||e.closest('[role="dialog"],[role="menu"],[role="tooltip"]'))continue;
    const cs=getComputedStyle(e);
    if([cs.borderTopLeftRadius,cs.borderTopRightRadius,cs.borderBottomLeftRadius,cs.borderBottomRightRadius].some(v=>parseFloat(v)>=8))e.setAttribute(square,"");
  }
  // Palette-only pass. Never alter layout, DOM ownership, messages, links,
  // arbitrary sites, or account pages. Apply only to the qualified pair.
  const palette=HELIX_PALETTE;
  let themedSurfaces=0;
  const rgb=value=>{
    if(typeof value!=="string")return null;
    if(/^#[0-9a-f]{6}$/i.test(value))return value.slice(1).match(/../g).map(v=>parseInt(v,16));
    const m=value.match(/^rgba?\(\s*(\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\s*\)$/);
    return m&&(!m[4]||Number(m[4])===1)?m.slice(1,4).map(Number):null;
  };
  const lum=a=>{
    const v=a.map(n=>n/255).map(n=>n<=.04045?n/12.92:((n+.055)/1.055)**2.4);
    return .2126*v[0]+.7152*v[1]+.0722*v[2];
  };
  const contrast=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
  const hexRole=(role,fg)=>{
    const color=rgb(palette[role]),bg=rgb(palette.background);
    // The deliberately extreme Hot Dog palette has bright surfaces. Do not
    // force Google's existing light labels onto them.
    return color&&lum(color)<.15&&(!fg||contrast(color,fg)>=4.5)?role:
      bg&&(!fg||contrast(bg,fg)>=4.5)?"background":null;
  };
  if(pairMatched&&actualPair){
    const semanticExclusion='[role="dialog"],[role="menu"],[role="tooltip"],[role="alert"],[role="status"],[role="button"],[role="checkbox"],[role="switch"],[role="progressbar"],button,a,img,svg,video,[contenteditable="true"]';
    const candidates=[actualPair,...actualPair.querySelectorAll("div,section,main,article,ul")];
    for(const e of candidates){
      if(e.closest(semanticExclusion))continue;
      const r=rect(e),cs=getComputedStyle(e),original=rgb(cs.backgroundColor),fg=rgb(cs.color);
      if(r.width<60||r.height<24||r.bottom<0||r.top>H||!original||
          cs.backgroundImage!=="none"||Math.max(...original)-Math.min(...original)>12||
          lum(original)>.15)continue;
      const v=original.reduce((a,b)=>a+b,0)/3;
      let role=v<22?"background":v<41?"surface":v<62?"surfaceRaised":"surfaceHover";
      role=hexRole(role,fg);
      if(!role)continue;
      // Avoid making previously readable descendant labels less readable.
      const bg=rgb(palette[role]);
      const labels=[...e.querySelectorAll("span,p,h1,h2,h3,label")].slice(0,100).filter(n=>n.childElementCount===0&&visible(n));
      if(labels.some(n=>{
        const text=rgb(getComputedStyle(n).color);
        return text&&contrast(original,text)>=4.5&&contrast(bg,text)<4.5;
      }))continue;
      e.setAttribute("data-hamyak-tone",role);themedSurfaces++;
      if(actualList&&actualList.contains(e)&&r.width>=rect(actualList).width*.72&&r.height>=75&&!headings.some(h=>e.contains(h)))e.setAttribute(square,"");
    }
    const roleRules=["background","surface","surfaceRaised","surfaceHover"].map(k=>
      '[data-hamyak-pair][data-hamyak-tone="'+k+'"],[data-hamyak-pair] [data-hamyak-tone="'+k+'"]{background-color:'+palette[k]+'!important}').join("");
    const sel=rgb(palette.selection),text=rgb(palette.text);
    const selectionText=contrast(sel,text)>=4.5?palette.text:contrast(sel,[255,255,255])>=contrast(sel,[0,0,0])?"#FFFFFF":"#000000";
    style.textContent+=roleRules+'[data-hamyak-pair] ::selection{background:'+palette.selection+';color:'+selectionText+'}'+
      '[data-hamyak-pair]>[data-hamyak-pane=recent],[data-hamyak-pair]>[data-hamyak-pane=conversation],[data-hamyak-pair]>[data-hamyak-pane=recent] [data-hamyak-tone]{background-color:'+palette.background+'!important}'+
      '[data-hamyak-pair]>[data-hamyak-pane=divider]{background:linear-gradient(to right, transparent calc(50% - .5px), '+palette.border+' calc(50% - .5px), '+palette.border+' calc(50% + .5px), transparent calc(50% + .5px))!important;border-color:transparent!important;box-shadow:none!important}'+
      '[data-hamyak-pair]>[data-hamyak-pane=divider] *{opacity:0!important}';
  }
  // Geometry only: no names, messages, IDs, URLs or markup.
  const box=e=>{
    const r=rect(e),s=getComputedStyle(e);
    return {tag:e.tagName.toLowerCase(),box:[r.x,r.y,r.width,r.height].map(Math.round),
      display:s.display,position:s.position,overflow:[s.overflowX,s.overflowY],
      scroll:[e.clientWidth,e.scrollWidth,e.clientHeight,e.scrollHeight],
      margin:[s.marginLeft,s.marginRight],padding:[s.paddingLeft,s.paddingRight],
      width:s.width,minWidth:s.minWidth,maxWidth:s.maxWidth,left:s.left,right:s.right,
      flex:[s.flexBasis,s.flexGrow,s.flexShrink],grid:s.gridTemplateColumns,
      hidden:e.hasAttribute(attr),fill:e.hasAttribute(fill),inset:e.hasAttribute(reclaim)};
  };
  const firstHeading=headings.find(h=>rect(h).left>=0);
  const geometry=!gutterReclaimed&&firstHeading&&rect(firstHeading).left>55?ancestors(actualPair||firstHeading).slice(0,18).map(e=>({
    ...box(e),siblings:e.parentElement?[...e.parentElement.children].filter(c=>c!==e).slice(0,5).map(box):[]
  })):null;
  return {ok:true,mode:"compact",themedSurfaces,pairMatched,gutterReclaimed,pairReason,pairBounds,expansionAttempts,geometry,header:!!safe(header),navigation:!!safe(nav),side:!!safe(side),sections:sections.length,searchAnchors:search.length,bannerAnchors:banner.length,recentHeadings:headings.length,verticalGap:gap,fill:!!shell,reclaimedInset:!!inset,viewport:[W,H],recentPane:headings.length?Math.round(rect(headings[0]).left):null};
})()
