/* Legacy Sensor W5 - one PC-first profile, optional Firebase email binding.
 * Pure WebApp UI; never alters camera / tracking / pose / FPS / scoring.
 * Public ranking is READ-ONLY until a trusted cloud publisher is deployed.
 */
(()=>{'use strict';
const $=(id)=>document.getElementById(id);
const toNum=(x)=>{const v=Number(x);return Number.isFinite(v)?Math.max(0,Math.floor(v)):0};
const fmt=(x)=>toNum(x).toLocaleString();
const linked=()=>!!window.LegacyW4?.usePC?.();
const current=()=>window.LegacyW4?.getProfile?.()||null;
const key=()=>{try{const k=sessionStorage.getItem('ls_w3_pairing_key')||'';return /^[a-f0-9]{64}$/.test(k)?k:''}catch(_){return ''}};
let wasLinked=false, lastSignature='';
window.LegacyW5={isLinked:linked,openBoard:()=>{}};

function node(tag,cls,txt){const e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=String(txt);return e}
function message(id,text){const e=$(id);if(e)e.textContent=text}
function badge(label,value){const item=node('div','lsw5-value');item.append(node('b','',value),node('small','',label));return item}
function safeNormalize(s){return String(s||'').split(/[\\/]/).pop().replace(/\.(png|jpe?g|webp)$/i,'').replace(/(?:_p\d+)?_?(?:ava|avatar)$/i,'').replace(/[^a-z0-9]/gi,'').toLowerCase()}
let catalog=null;
async function loadCatalog(){if(catalog)return catalog;try{const r=await fetch('lsw2_assets/catalog.json',{cache:'force-cache'});if(r.ok)catalog=await r.json()}catch(_){}return catalog}
async function decoratePortrait(p){const img=$('lsw5Portrait');if(!img||!p||!linked())return;
 const cat=await loadCatalog();if(!cat||!linked())return;
 const needle=safeNormalize(p.selectedAvatarAsset);if(!needle||needle.length<4)return;
 const matches=[...(cat.avatars||[]),...(cat.styles||[])];
 const exact=matches.find(x=>safeNormalize(x.id)===needle);
 const fuzzy=matches.find(x=>safeNormalize(x.id).startsWith(needle)&&needle.length>=7);
 const chosen=exact||fuzzy;if(chosen?.thumb){img.src='lsw2_assets/'+chosen.thumb;img.alt='Current PC avatar';}
}
function buildProfile(){if($('lsw5Identity')||!$('tab-profile'))return;
 const hero=node('section','lsw5-identity');hero.id='lsw5Identity';
 const left=node('div','lsw5-hero-left');const img=node('img','lsw5-portrait');img.id='lsw5Portrait';img.src='assets/icons/webapp-icon-180.png';img.alt='PC profile';
 const title=node('div','');title.append(node('small','lsw5-kicker','✦ LEGACY PROFILE · WINDOWS + WEBAPP'),node('h3','lsw5-name','PC profile'),node('p','lsw5-sub','One level · One XP balance · One collection'));
 left.append(img,title);
 const numbers=node('div','lsw5-numbers');numbers.id='lsw5Numbers';
 const footer=node('div','lsw5-foot');footer.append(node('span','','Your existing phone save is kept as a backup and is not mixed into PC progress.'));
 hero.append(left,numbers,footer);
 $('profileCardView')?.prepend(hero);
 const css=document.createElement('link');css.rel='stylesheet';css.href='lsw5_assets/single_account.css?v=5';document.head.append(css);
}
function addModeNotes(){
 for(const [tab,id,msg] of [
  ['tab-gift','lsw5GiftNote','Your PC Gift Machine is the source of coins and rewards. Spins on the phone are paused while using the Windows profile, to prevent duplicate spending.'],
  ['tab-home','lsw5HomeNote','PC challenges and XP are the source of progress. Phone-only rewards are paused while linked. Your old phone save is safe.']]){
   const e=$(tab);if(!e||$(id))continue;const note=node('section','lsw5-hold-note',msg);note.id=id;e.querySelector('.top')?.after(note);
  }
}
function refreshView(){const active=linked();const p=current();
 document.body.classList.toggle('lsw5-pc-linked',active);
 if(active&&p){
  const id=$('lsw5Identity');if(id)id.hidden=false;
  const name=id?.querySelector('.lsw5-name');if(name)name.textContent=p.nickname||'Dancer';
  const grid=$('lsw5Numbers');if(grid){const signature=[p.level,p.xp,p.legacyCoins,p.sessions,p.nickname].join('|');if(signature!==lastSignature){grid.replaceChildren(badge('PC LEVEL',fmt(p.level)),badge('PC XP',fmt(p.xp)),badge('LEGACY COINS',fmt(p.legacyCoins)),badge('SESSIONS',fmt(p.sessions)));lastSignature=signature;decoratePortrait(p)}}
  message('lsw4BoardNote','');
  // Prevent the user from interpreting the phone's *local* coin counters as PC money.
  if($('coinBalance'))$('coinBalance').textContent=fmt(p.legacyCoins);
  if($('coinBalanceHome'))$('coinBalanceHome').textContent=fmt(p.legacyCoins);
 }
 if(active!==wasLinked){
  wasLinked=active;if(!active)lastSignature='';
  if(!active){const id=$('lsw5Identity');if(id)id.hidden=true;}
 }
}
function interceptOfflineRewards(e){if(!linked())return;
 const target=e.target?.closest?.('#gmKnob,[data-claim],#profileAvatarEdit,#lswSave');if(!target)return;
 e.preventDefault();e.stopImmediatePropagation();
 const note='PC profile is active. Use Windows for spending rewards; the phone-only wallet is paused.';
 if(target.id==='lswSave')message('lswMessage','PC linked — phone look is preview-only until shared cosmetics sync is enabled.');
 else if(typeof window.lsToast==='function')window.lsToast({title:'PC profile active',msg:note,icon:'✦',ms:3600});
}
function init(){buildProfile();addModeNotes();document.addEventListener('click',interceptOfflineRewards,true);refreshView();
 // UI-only reconciliation; does not touch the video/pose/tracking frame loop.
 setInterval(()=>{if(!document.hidden)refreshView()},2600);
 document.querySelectorAll('.nav-btn[data-tab="tab-profile"]').forEach(e=>e.addEventListener('click',()=>setTimeout(refreshView,110)));
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
