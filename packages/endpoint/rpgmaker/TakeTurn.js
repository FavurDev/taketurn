// TakeTurn endpoint 1.0.0 for RPG Maker MZ. MIT license. Does nothing unless the game is started with ?taketurn=1.
/*:
 * @target MZ
 * @plugindesc Lets your agent read your running game and play it, through TakeTurn.
 * @author Favur
 * @url https://taketurn.favur.dev
 * @help
 * TakeTurn is a free tool that lets an agent such as Claude play and test your
 * game. This plugin is the part that sits in the game. It needs no settings.
 *
 * 1. Save this file as js/plugins/TakeTurn.js. Turn it on in the Plugin Manager,
 *    as the last one, and save the project.
 * 2. Put a file named taketurn.json in the project folder, beside index.html:
 *
 *    {
 *      "url": "http://127.0.0.1:8000",
 *      "start": "uv run --no-project python -m http.server 8000 --bind 127.0.0.1"
 *    }
 *
 * 3. In that folder, run: taketurn-host open
 *    Your game opens in Chrome, and the agent can play.
 *
 * The editor's own playtest and a Windows or Mac build cannot connect yet. Use
 * the steps above. The game is the same one, from the same folder.
 *
 * What the agent sees: the map, the player, the party, the events near the
 * player, the message, the choices and the battle. What it can do: move, ok,
 * cancel, menu, choose, and reset, which starts a new game, on any map you like.
 * All of it presses the game's own buttons, so your rules still apply.
 *
 * To share a value of your own, use a Script command in an event, or a plugin
 * below this one:
 *
 *    TakeTurn.share("keys", () => $gameVariables.value(5), "0 to 3")
 *
 * That is its name, a function that reads it, and what it means. The same name
 * twice is the last one. Good ones to add are "won", true when the game is won,
 * and "killedBy". Not "held", "control" or "crash": those belong to TakeTurn.
 *
 * x and z are tiles. z is what the editor calls Y. Chance is not fixed: two new
 * games may meet different enemies.
 */
(() => {
  "use strict";

  // The maker's own values. This works in every game, so an event that calls it never breaks one.
  const own = {}, about = {
    scene: "The screen that is open: title, map, battle, menu, shop, gameover and so on",
    "player.x": "Tiles from the left of the map",
    "player.z": "Tiles from the top of the map",
    "player.canMove": "False while an event, a message or a menu has the controls",
    "player.canGo": "The directions where the next tile is free",
    events: "Up to 10 tiles away, nearest first. starts: ok is stand before it, face it and call ok. touch is walk into it",
    choices: "What the cursor can pick now, in any window. Answer with choose. Null when there is nothing to pick",
    message: "The message on screen. ok goes on",
    menu: "True while a menu screen is open. cancel closes it",
    battle: "Null outside a battle. choosing is the hero who gets a command now",
    time: "Seconds of play in this game",
    over: "True on the Game Over screen",
  };
  window.TakeTurn = {
    share(name, read, what) {
      own[name] = read;
      if (what) about[name] = what;
    },
  };
  if (new URLSearchParams(location.search).get("taketurn") !== "1") return;

  const NEAR = 10; // tiles
  const FACING = { 2: "down", 4: "left", 6: "right", 8: "up" };
  let link, broke, last;

  // The buttons. They go through the game's own Input, which counts frames, so a tap is never missed.

  const down = new Map(); // button: the frames it still stays down. Infinity is until move changes.
  const letGo = () => down.forEach((_, button) => down.set(button, 0));
  const hold = (button, yes) => (yes || down.has(button)) && down.set(button, yes ? Infinity : 0);
  /** Asked again while it is down, it is the same press. */
  const tap = (button) => { if (!down.has(button)) down.set(button, 3); };

  const update = Input.update;
  Input.update = function () {
    if (!link && booted()) link = connect();
    if (!link?.connected) letGo();
    for (const [button, frames] of down) {
      this._currentState[button] = frames > 0;
      if (frames > 0) down.set(button, frames - 1);
      else down.delete(button);
    }
    return update.call(this);
  };

  // MZ stands still while its window is behind another one. With an agent it usually is.
  SceneManager.isGameActive = () => true;

  // Chrome may keep an old copy of a map that you just changed. A new address each time gets the new one.
  const load = DataManager.loadDataFile;
  DataManager.loadDataFile = function (name, file) { return load.call(this, name, `${file}?${Date.now()}`); };

  // MZ catches the errors of its own loop, so the page never hears of them. state() hands them on.
  const caught = SceneManager.catchException;
  SceneManager.catchException = function (error) {
    broke = Array.isArray(error) ? new Error(`${error[0]}: ${error[1]}`) : error;
    return caught.call(this, error);
  };

  // What the agent reads

  const booted = () => Boolean(SceneManager._scene) && !(SceneManager._scene instanceof Scene_Boot) && Boolean($gamePlayer);

  /** A text as the player sees it, without its codes for color, icons and waits. */
  const plain = (text) => Window_Base.prototype.convertEscapeCharacters(String(text ?? ""))
    .replace(/\x1b([a-z]+(\[[^\]]*\])?|.)/gi, "").trim();

  /** The window that waits for the player to pick something. */
  const asking = () => SceneManager._scene._windowLayer?.children
    .find((one) => one instanceof Window_Selectable && one.isOpenAndActive() && one.maxItems() > 0);

  /** A window lists commands, items, heroes or enemies. Each has its name in another place. */
  const nameOf = (window, index) => {
    if (window.commandName) return plain(window.commandName(index));
    const one = window.itemAt?.(index) ?? window.actor?.(index) ?? window._enemies?.[index];
    return plain(typeof one?.name === "function" ? one.name() : one?.name);
  };

  /** Null for a window without names, such as the one for a number: move and ok work there. */
  const choices = () => {
    const window = asking();
    const names = window ? Array.from({ length: window.maxItems() }, (_, index) => nameOf(window, index)) : [];
    return names.some(Boolean) ? names : null;
  };

  const fighter = (one) => ({
    name: one.name(), hp: one.hp, maxHp: one.mhp, mp: one.mp, maxMp: one.mmp, states: one.states().map((state) => state.name),
  });

  const nearby = () => $gameMap.events()
    .filter((one) => one.event() && one.page()) // an event that is erased or switched off has no page
    .map((one) => ({
      id: one.eventId(), name: one.event().name, x: one.x, z: one.y,
      away: $gameMap.distance($gamePlayer.x, $gamePlayer.y, one.x, one.y),
      starts: ["ok", "touch", "touch", "by itself", "always"][one.page().trigger],
    }))
    .filter((one) => one.away <= NEAR)
    .sort((a, b) => a.away - b.away);

  const read = () => {
    const scene = SceneManager._scene, on = $gameMap.mapId() > 0; // not on a map at the title
    return {
      scene: scene.constructor.name.replace("Scene_", "").toLowerCase(),
      map: on ? { id: $gameMap.mapId(), name: $dataMapInfos[$gameMap.mapId()]?.name ?? "", width: $gameMap.width(), height: $gameMap.height() } : null,
      player: on ? {
        x: $gamePlayer.x, z: $gamePlayer.y, direction: FACING[$gamePlayer.direction()],
        moving: $gamePlayer.isMoving(), canMove: scene instanceof Scene_Map && $gamePlayer.canMove(),
        canGo: [2, 4, 6, 8].filter((way) => $gamePlayer.canPass($gamePlayer.x, $gamePlayer.y, way)).map((way) => FACING[way]),
      } : null,
      party: $gameParty.members().map((one) => ({ ...fighter(one), level: one.level })),
      gold: $gameParty.gold(),
      events: on ? nearby() : [],
      message: $gameMessage.hasText() ? { speaker: plain($gameMessage.speakerName()), text: plain($gameMessage.allText()) } : null,
      choices: choices(),
      menu: scene instanceof Scene_MenuBase,
      battle: $gameParty.inBattle() ? {
        turn: $gameTroop.turnCount(),
        choosing: BattleManager.actor()?.name() ?? null,
        enemies: $gameTroop.members().filter((one) => !one.isHidden()).map(fighter),
      } : null,
      time: Graphics.frameCount / 60,
      over: scene instanceof Scene_Gameover,
      ...Object.fromEntries(Object.entries(own).map(([name, value]) => [name, value()])),
    };
  };

  const state = () => {
    if (broke) {
      const error = broke;
      broke = null;
      throw error; // the endpoint keeps the first one, as crash
    }
    // Between two maps the old one is half gone. What was true just before is the honest answer.
    const between = $gamePlayer.isTransferring() || ($gameMap.mapId() > 0 && !$dataMap);
    if (!last || !between) last = read();
    return last;
  };

  // What the agent does

  const move = ({ x, z }) => {
    const most = Math.max(Math.abs(x), Math.abs(z)); // a small part of a slanted direction is no key
    for (const [button, much] of [["left", -x], ["right", x], ["up", -z], ["down", z]]) hold(button, much > 0 && much >= most / 2);
  };

  const choose = ({ choice }) => {
    const names = choices(), index = typeof choice === "string" ? names?.indexOf(choice) : choice;
    if (!names) throw new Error("There is nothing to choose now");
    if (!names[index]) throw new Error(`No such choice. There are: ${names.join(", ")}`);
    if (down.has("ok")) return; // the same press
    asking().select(index);
    if (!asking().isCurrentItemEnabled()) throw new Error(`${names[index]} cannot be chosen now`);
    tap("ok");
  };

  /** A new game starts from an empty screen, as it does after the title: the old screen is gone by then. */
  class Scene_TakeTurn extends Scene_Base {
    start() {
      super.start();
      AudioManager.stopAll();
      DataManager.setupNewGame();
      const { map, x, z } = Scene_TakeTurn.to;
      if (map !== null) $gamePlayer.reserveTransfer(map, x, z, 2, 0); // facing down, with a black fade
      SceneManager.goto(Scene_Map);
    }
  }

  const reset = async (to) => {
    const { map, x, z } = to, old = SceneManager._scene;
    if ([map, x, z].includes(null) && (map ?? x ?? z) !== null) throw new Error("Give map, x and z together, or none of them");
    if (map !== null && !$dataMapInfos[map]) throw new Error(`There is no map ${map}`);
    letGo();
    Scene_TakeTurn.to = to;
    SceneManager.clearStack();
    SceneManager.goto(Scene_TakeTurn);
    const there = () => SceneManager._scene !== old && SceneManager._scene instanceof Scene_Map
      && SceneManager._scene.isStarted() && !SceneManager.isSceneChanging() && !$gamePlayer.isTransferring();
    for (const end = Date.now() + 10000; !there(); await new Promise((go) => setTimeout(go, 20))) {
      if (Date.now() > end) throw new Error("The new game did not start in 10 s. Call reload");
    }
    broke = null;
  };

  const number = { type: "number", default: 0 }, tile = { type: ["integer", "null"], default: null };
  const connect = () => endpoint()({
    name: $dataSystem.gameTitle || "RPG Maker game",
    state,
    about,
    actions: {
      move: { about: "Walk, or move the cursor in a menu. x and z from -1 to 1. Holds until changed. 0 stops", args: { x: number, z: number }, run: move },
      ok: { about: "Talk, open, go on, confirm", run: () => tap("ok") },
      cancel: { about: "Go back, close", run: () => tap("cancel") },
      menu: { about: "Open the menu, on the map", run: () => tap("menu") },
      choose: { about: "Pick one of choices, by its text or its number. 0 is the first", args: { choice: { type: ["integer", "string"] } }, run: choose },
    },
    tools: {
      reset: { about: "New game, straight onto the map. map, x and z start it at another place", args: { map: tile, x: tile, z: tile }, run: reset },
    },
  });

  // ---- taketurn-endpoint.js, the same file every browser game uses. What it does: https://taketurn.favur.dev/docs/game ----
  function endpoint() {
const pe=5e3,l=JSON.stringify,{entries:L,keys:te}=Object,se=["driver","keys","both"],oe=(a,u)=>Object.fromEntries(L(a).map(([d,i])=>[d,u(i)])),N=a=>a===null?"null":Array.isArray(a)?"array":typeof a;function ne(a,u){const d=i=>{throw{code:-32602,message:`Invalid params: ${i}`}};N(u)!=="object"&&d("arguments must be an object");for(const[i,y]of L(a)){const g=u[i],m=[].concat(y.type??[]);g===void 0?("default"in y||d(`missing '${i}'`),u[i]=y.default):m[0]&&!m.some(b=>b==="integer"?Number.isInteger(g):b===N(g))&&d(`'${i}' must be of type ${m.join(" or ")}`)}}function we({name:a,version:u="0",state:d,about:i={},actions:y={},tools:g={},resources:m=[],ready:b,round:z,staysAwake:re,letGo:B}){const h={acts:"driver",connected:!1},M=new URLSearchParams(globalThis.location?.search);if(M.get("taketurn")!=="1")return h;const ae={},v=e=>{ae[e]||=[console.log(`TakeTurn: ${e}`)]},p=setTimeout,j=clearTimeout,P=addEventListener;let _,w,$,f=null;const ie=(e,t)=>typeof t=="number"&&z>=0?+t.toFixed(z):t,U=()=>{let e=_;try{e=d()}catch(t){W(t)}return(!w||e!==_||!Object.isFrozen(e))&&(w=l({...e,crash:f},ie)),_=e,w},W=(e,t={})=>{if(w="",f){f.more=(f.more??0)+1;return}let o=_;try{o=d()}catch{}const s=/[^(\s]*?([^/\\(\s?]+)(\?[^:\s]*)?:(\d+):\d+/.exec(t.filename?`${t.filename}:${t.lineno}:${t.colno}`:e?.stack);f={message:String(e??t.message),where:s&&`${s[1]}:${s[3]}`,at:s?.[0],step:e?.step??o?.step??null,t:o?.time??null}};if(P("error",e=>/^ResizeObserver/.test(e.message)||W(e.error,e)),P("unhandledrejection",e=>W(e.reason)),re)for(const e of["blur","visibilitychange"])P(e,t=>$&&h.acts!=="keys"&&!t.target.tagName&&t.stopImmediatePropagation(),!0);const D=e=>oe(e,t=>({...t,args:oe(t.args??{},o=>typeof o=="string"?{type:o}:o),run:o=>t.run(o)})),F=()=>(p(()=>location.reload(),50),{reloading:!0}),S={actions:D(y),tools:D({reset:{about:"Restart the page",run:F},...g})},{reset:A}=S.tools,ce=A.run;A.run=async e=>{B?.();const t=await ce(e);return w=f=null,t};const O={"taketurn.readiness":{about:"Ready?",run:async()=>!b||await b()?{ready:!0}:{ready:!1,detail:"loading"}},"taketurn.state":{about:"Under state",raw:()=>`{"state":${U()}}`}};g.reset&&(O["taketurn.reset"]={about:"By seed",args:{seed:{type:"integer",default:0}},run:async e=>(ne(A.args,e),await A.run(e),{reset:!0})});const J={__proto__:null,...S.tools,...S.actions,get_state:{about:"The game now",raw:U},describe:{about:"Its values and actions",run:()=>({name:a,version:u,about:i,...S,profile:te(O),notes:["State moves between reads unless the game is held, paused or over"]})},set_acts:{about:"Who presses",args:{acts:{type:"string",enum:se}},run:({acts:e})=>{if(!se.includes(e))throw"acts is driver, keys or both";return h.acts=e,{acts:e}}},reload:{about:"Reload",run:F},...O},K=(e,t)=>{throw{code:-32601,message:`${e} not found: ${t}`}},V={__proto__:null,"tools/list":()=>l({tools:L(J).map(([e,{about:t="",args:o={}}])=>({name:e,description:t,inputSchema:{type:"object",properties:o,required:te(o).filter(s=>!("default"in o[s]))}}))}),"resources/list":()=>l({resources:m}),"resources/read":async({uri:e})=>l({contents:[{uri:e,text:await m.find(t=>t.uri===e).read()}]}),"tools/call":async({name:e,arguments:t={}})=>{const o=J[e];o||K("Tool",e);let s,r,n=!1;try{ne(o.args??{},t),e==="play_tape"&&(w=f=null),s=await(o.raw??o.run)(t),o.raw||(s=l(s===void 0?{}:N(s)==="object"?s:{value:s})),r=s;const c=Math.ceil(new TextEncoder().encode(s).length/1024);if(c>900)throw`${e} answered ${c} KB. The limit is 900 KB`;c>64&&(r="Long answer. Read structuredContent")}catch(c){if(c?.code===-32602)throw c;r=String(c?.message||c),s=l({error:r}),n=!0}return`{"content":[{"type":"text","text":${l(r)}}],"structuredContent":${s},"isError":${n}}`}},le=async({id:e,method:t,params:o})=>{let s;try{V[t]||K("Method",t),s=`"result":${await V[t](o??{})}`}catch({code:r=-32603,message:n}){s=`"error":${l({code:r,message:n})}`}return`{"jsonrpc":"2.0","id":${l(e)},${s}}`},k=/^(127\.[\d.]+|\[::1]|(.+\.)?localhost)$/.test(location.hostname),ue=Math.random().toString(36).slice(2);let I=1,H=!1,C="";const Q=()=>k?0:p(v,4e3,"Chrome is asking if this page may reach your computer. Choose Allow."),X=e=>{C+e&&(document.title=document.title.replace(C,"")+e),C=e},de=e=>new Promise((t,o)=>{let s=!0;const r=()=>s&&fetch(e,{cache:"no-store",signal:k?AbortSignal.timeout(1e4):null}).then(n=>n.json()).then(t,o).finally(()=>{s=!1});r(),k||navigator.permissions?.query({name:"loopback-network"}).then(n=>{n.onchange=()=>n.state==="granted"&&p(r,5e3)},()=>{})}),E=+M.get("taketurn_port"),fe=async()=>{for(let e=E||47800;e<(E?E+1:47810);e++){const t=Q(),o=new URLSearchParams({name:a,title:document.title,page:ue,try:I,...H&&{waiting:"prompt"}});try{const s=await de(`http://127.0.0.1:${e}/connect?${o}`);if(s.url||s.error)return s}catch{}finally{j(t)}}return{}},ge=({url:e,session:t,token:o})=>new Promise(s=>{const r=Date.now(),n=new WebSocket(e);let c,Y=Promise.resolve(),x=k?p(()=>T(),5e3):Q();const Z=()=>c??=!k&&Date.now()-r>5e3,T=(R=$?"served":Z()?"waited":"failed")=>{j(x),h.connected=$=!1,n.onmessage=n.onclose=null,n.close(),s(R),R==="served"&&B?.()};n.onclose=()=>T(),n.onopen=()=>{Z(),j(x),x=p(()=>T(),5e3),n.send(l({jsonrpc:"2.0",id:1,method:"taketurn/register",params:{sessionId:t,token:o,protocolVersion:[1],application:{name:a,version:u,language:"javascript"}}}))},n.onmessage=({data:R})=>{let q;try{q=JSON.parse(R)}catch{}const{id:G,method:me,result:he,error:ee}=q??{};me?G!=null&&(Y=Y.then(async()=>n.send(await le(q)))):G===1&&!$&&(he?.status==="registered"?(j(x),h.connected=$=!0,X("")):ee?.code===-32600?(v(`The host refused this file: ${ee.message}`),T("stop")):T())}});return(async()=>{for(;;){const e=await fe(),{error:t}=e;let o={ambiguous:250,starting:1e3}[t]??2e3;if(t==="replaced")return;if(t==="ambiguous"&&X(` ${e.code}`),e.fix&&(v(`This address is not allowed yet. Run: ${e.fix}`),o=1e4),e.url){const s=await ge(e).catch(()=>"failed");if(s==="stop")return;H=s==="waited",o=250,s==="served"&&(I=1),s==="failed"&&(I<3?I++:o=2e3)}await new Promise(s=>p(s,o))}})(),h}return we;
  }
})();
