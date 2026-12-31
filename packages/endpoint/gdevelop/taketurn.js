// TakeTurn endpoint 1.0.0 for GDevelop 5. MIT license. Does nothing unless the game is started with ?taketurn=1.
// This goes, whole, into one "JavaScript code" event. The steps are in README.md, beside this file.
const game = runtimeScene.getGame();
if (game.taketurn || new URLSearchParams(location.search).get("taketurn") !== "1") return; // this event runs every frame
game.taketurn = true;

// ---- Change this part to fit your game ----

// The scene where play starts. When this code sits in a title scene, write the name of the other one: "Level 1"
const PLAY = runtimeScene.getName();
// Your game's keys, by number. Shift is 1016, Control is 1017
const KEYS = { left: 37, up: 38, right: 39, down: 40, jump: 32 };

const share = () => ({
  player: first("Player"),
  enemies: every("Enemy"),
  score: variable("Score"),
  over: false, // such as: variable("Lives") === 0
});
const about = { "player.x": "Pixels from the left", "player.z": "Pixels from the top" };

const actions = {
  move: { about: "Walk. x and z from -1 to 1. Holds until changed. 0 stops", args: { x: number(), z: number() }, run: move },
  jump: { about: "Jump, if on the ground", run: () => tap(KEYS.jump) },
};

// ---- The rest stays as it is ----

/** The scene that plays. Null while the next one loads. */
function scene() { return game.getSceneStack().getCurrentScene(); }
/** Every object with this name. z is what GDevelop calls Y. */
function every(name) { return (scene().getInstancesOf(name) ?? []).map((one) => ({ x: one.getX(), z: one.getY() })); }
function first(name) { return every(name)[0] ?? null; }
/** A scene variable, or a global one. Null when there is none. */
function variable(name) {
  const home = [scene().getVariables(), game.getVariables()].find((one) => one.has(name));
  return home ? home.get(name).toJSObject() : null;
}
function number() { return { type: "number", default: 0 }; }

// The keys go through the game's own input, so its rules still apply.
const input = game.getInputManager(), down = new Set();
function hold(key, yes) {
  if (yes === down.has(key)) return; // asked again while it is down, it is the same press
  if (yes) down.add(key); else down.delete(key);
  if (yes) input.onKeyPressed(key); else input.onKeyReleased(key);
}
function tap(key) {
  if (down.has(key)) return;
  hold(key, true);
  setTimeout(hold, 100, key, false);
}
function letGo() { for (const key of [...down]) hold(key, false); }
function move({ x, z }) {
  const most = Math.max(Math.abs(x), Math.abs(z)); // a small part of a slanted direction is no key
  for (const [key, much] of [[KEYS.left, -x], [KEYS.right, x], [KEYS.up, -z], [KEYS.down, z]]) hold(key, much > 0 && much >= most / 2);
}

async function reset() {
  const old = scene();
  letGo();
  if (!old || !game.getSceneAndExtensionsData(PLAY)) throw new Error(`No scene named ${PLAY}, or one is still loading`);
  game.getVariables().initFrom(game.getGameData().variables);
  gdjs.evtTools.runtimeScene.replaceScene(old, PLAY, true);
  for (const end = Date.now() + 10000; !scene() || scene() === old; await new Promise((go) => setTimeout(go, 20))) {
    if (Date.now() > end) throw new Error("The scene did not start in 10 s. Call reload");
  }
}

let last = {};
const link = endpoint()({
  name: game.getGameData().properties.name || "GDevelop game",
  state: () => (scene() ? (last = { scene: scene().getName(), time: scene().getTimeManager().getTimeFromStart() / 1000, ...share() }) : last),
  about,
  actions,
  tools: { reset: { about: "Restart and go straight into play", run: reset } },
});
setInterval(() => { if (!link.connected) letGo(); }, 50); // nobody steers any more

// ---- taketurn-endpoint.js, the same file every browser game uses. What it does: https://taketurn.favur.dev/docs/game ----
function endpoint() {
const pe=5e3,l=JSON.stringify,{entries:L,keys:te}=Object,se=["driver","keys","both"],oe=(a,u)=>Object.fromEntries(L(a).map(([d,i])=>[d,u(i)])),N=a=>a===null?"null":Array.isArray(a)?"array":typeof a;function ne(a,u){const d=i=>{throw{code:-32602,message:`Invalid params: ${i}`}};N(u)!=="object"&&d("arguments must be an object");for(const[i,y]of L(a)){const g=u[i],m=[].concat(y.type??[]);g===void 0?("default"in y||d(`missing '${i}'`),u[i]=y.default):m[0]&&!m.some(b=>b==="integer"?Number.isInteger(g):b===N(g))&&d(`'${i}' must be of type ${m.join(" or ")}`)}}function we({name:a,version:u="0",state:d,about:i={},actions:y={},tools:g={},resources:m=[],ready:b,round:z,staysAwake:re,letGo:B}){const h={acts:"driver",connected:!1},M=new URLSearchParams(globalThis.location?.search);if(M.get("taketurn")!=="1")return h;const ae={},v=e=>{ae[e]||=[console.log(`TakeTurn: ${e}`)]},p=setTimeout,j=clearTimeout,P=addEventListener;let _,w,$,f=null;const ie=(e,t)=>typeof t=="number"&&z>=0?+t.toFixed(z):t,U=()=>{let e=_;try{e=d()}catch(t){W(t)}return(!w||e!==_||!Object.isFrozen(e))&&(w=l({...e,crash:f},ie)),_=e,w},W=(e,t={})=>{if(w="",f){f.more=(f.more??0)+1;return}let o=_;try{o=d()}catch{}const s=/[^(\s]*?([^/\\(\s?]+)(\?[^:\s]*)?:(\d+):\d+/.exec(t.filename?`${t.filename}:${t.lineno}:${t.colno}`:e?.stack);f={message:String(e??t.message),where:s&&`${s[1]}:${s[3]}`,at:s?.[0],step:e?.step??o?.step??null,t:o?.time??null}};if(P("error",e=>/^ResizeObserver/.test(e.message)||W(e.error,e)),P("unhandledrejection",e=>W(e.reason)),re)for(const e of["blur","visibilitychange"])P(e,t=>$&&h.acts!=="keys"&&!t.target.tagName&&t.stopImmediatePropagation(),!0);const D=e=>oe(e,t=>({...t,args:oe(t.args??{},o=>typeof o=="string"?{type:o}:o),run:o=>t.run(o)})),F=()=>(p(()=>location.reload(),50),{reloading:!0}),S={actions:D(y),tools:D({reset:{about:"Restart the page",run:F},...g})},{reset:A}=S.tools,ce=A.run;A.run=async e=>{B?.();const t=await ce(e);return w=f=null,t};const O={"taketurn.readiness":{about:"Ready?",run:async()=>!b||await b()?{ready:!0}:{ready:!1,detail:"loading"}},"taketurn.state":{about:"Under state",raw:()=>`{"state":${U()}}`}};g.reset&&(O["taketurn.reset"]={about:"By seed",args:{seed:{type:"integer",default:0}},run:async e=>(ne(A.args,e),await A.run(e),{reset:!0})});const J={__proto__:null,...S.tools,...S.actions,get_state:{about:"The game now",raw:U},describe:{about:"Its values and actions",run:()=>({name:a,version:u,about:i,...S,profile:te(O),notes:["State moves between reads unless the game is held, paused or over"]})},set_acts:{about:"Who presses",args:{acts:{type:"string",enum:se}},run:({acts:e})=>{if(!se.includes(e))throw"acts is driver, keys or both";return h.acts=e,{acts:e}}},reload:{about:"Reload",run:F},...O},K=(e,t)=>{throw{code:-32601,message:`${e} not found: ${t}`}},V={__proto__:null,"tools/list":()=>l({tools:L(J).map(([e,{about:t="",args:o={}}])=>({name:e,description:t,inputSchema:{type:"object",properties:o,required:te(o).filter(s=>!("default"in o[s]))}}))}),"resources/list":()=>l({resources:m}),"resources/read":async({uri:e})=>l({contents:[{uri:e,text:await m.find(t=>t.uri===e).read()}]}),"tools/call":async({name:e,arguments:t={}})=>{const o=J[e];o||K("Tool",e);let s,r,n=!1;try{ne(o.args??{},t),e==="play_tape"&&(w=f=null),s=await(o.raw??o.run)(t),o.raw||(s=l(s===void 0?{}:N(s)==="object"?s:{value:s})),r=s;const c=Math.ceil(new TextEncoder().encode(s).length/1024);if(c>900)throw`${e} answered ${c} KB. The limit is 900 KB`;c>64&&(r="Long answer. Read structuredContent")}catch(c){if(c?.code===-32602)throw c;r=String(c?.message||c),s=l({error:r}),n=!0}return`{"content":[{"type":"text","text":${l(r)}}],"structuredContent":${s},"isError":${n}}`}},le=async({id:e,method:t,params:o})=>{let s;try{V[t]||K("Method",t),s=`"result":${await V[t](o??{})}`}catch({code:r=-32603,message:n}){s=`"error":${l({code:r,message:n})}`}return`{"jsonrpc":"2.0","id":${l(e)},${s}}`},k=/^(127\.[\d.]+|\[::1]|(.+\.)?localhost)$/.test(location.hostname),ue=Math.random().toString(36).slice(2);let I=1,H=!1,C="";const Q=()=>k?0:p(v,4e3,"Chrome is asking if this page may reach your computer. Choose Allow."),X=e=>{C+e&&(document.title=document.title.replace(C,"")+e),C=e},de=e=>new Promise((t,o)=>{let s=!0;const r=()=>s&&fetch(e,{cache:"no-store",signal:k?AbortSignal.timeout(1e4):null}).then(n=>n.json()).then(t,o).finally(()=>{s=!1});r(),k||navigator.permissions?.query({name:"loopback-network"}).then(n=>{n.onchange=()=>n.state==="granted"&&p(r,5e3)},()=>{})}),E=+M.get("taketurn_port"),fe=async()=>{for(let e=E||47800;e<(E?E+1:47810);e++){const t=Q(),o=new URLSearchParams({name:a,title:document.title,page:ue,try:I,...H&&{waiting:"prompt"}});try{const s=await de(`http://127.0.0.1:${e}/connect?${o}`);if(s.url||s.error)return s}catch{}finally{j(t)}}return{}},ge=({url:e,session:t,token:o})=>new Promise(s=>{const r=Date.now(),n=new WebSocket(e);let c,Y=Promise.resolve(),x=k?p(()=>T(),5e3):Q();const Z=()=>c??=!k&&Date.now()-r>5e3,T=(R=$?"served":Z()?"waited":"failed")=>{j(x),h.connected=$=!1,n.onmessage=n.onclose=null,n.close(),s(R),R==="served"&&B?.()};n.onclose=()=>T(),n.onopen=()=>{Z(),j(x),x=p(()=>T(),5e3),n.send(l({jsonrpc:"2.0",id:1,method:"taketurn/register",params:{sessionId:t,token:o,protocolVersion:[1],application:{name:a,version:u,language:"javascript"}}}))},n.onmessage=({data:R})=>{let q;try{q=JSON.parse(R)}catch{}const{id:G,method:me,result:he,error:ee}=q??{};me?G!=null&&(Y=Y.then(async()=>n.send(await le(q)))):G===1&&!$&&(he?.status==="registered"?(j(x),h.connected=$=!0,X("")):ee?.code===-32600?(v(`The host refused this file: ${ee.message}`),T("stop")):T())}});return(async()=>{for(;;){const e=await fe(),{error:t}=e;let o={ambiguous:250,starting:1e3}[t]??2e3;if(t==="replaced")return;if(t==="ambiguous"&&X(` ${e.code}`),e.fix&&(v(`This address is not allowed yet. Run: ${e.fix}`),o=1e4),e.url){const s=await ge(e).catch(()=>"failed");if(s==="stop")return;H=s==="waited",o=250,s==="served"&&(I=1),s==="failed"&&(I<3?I++:o=2e3)}await new Promise(s=>p(s,o))}})(),h}return we;
}
