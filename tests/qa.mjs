import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { newTab, closeTarget, sleep, waitFor } from './cdp.mjs';

const ROOT = path.resolve(fileURLToPath(new URL('..', import.meta.url)));
const PAGE_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const PORT = Number(process.env.CDP_PORT || 9333);
const report = { startedAt: new Date().toISOString(), checks: [], errors: [], screenshots: [], metrics: {} };
function check(name, pass, detail) {
  report.checks.push({ name, pass: !!pass, detail });
  if (!pass) console.error('FAIL: ' + name + ' :: ' + JSON.stringify(detail));
}
let o;
async function js(expression) { return await o.evaluate(expression); }
async function setViewport(width, height, mobile) {
  await o.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: !!mobile, screenWidth: width, screenHeight: height });
  await sleep(250);
}
async function reloadReady() {
  await o.send('Page.reload', { ignoreCache: true });
  await waitFor(o, "document.readyState === 'complete' && document.getElementById('choices') && document.getElementById('choices').children.length === 2", 12000, 150);
  await sleep(520);
}
async function pngSize(buffer) { return { width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20), bytes: buffer.length }; }
async function savePng(name, full) {
  let params = { format: 'png' };
  if (full) {
    const m = await o.send('Page.getLayoutMetrics');
    const c = m.cssContentSize || m.contentSize;
    params = { format: 'png', captureBeyondViewport: true, clip: { x: 0, y: 0, width: Math.ceil(c.width), height: Math.ceil(c.height), scale: 1 } };
  }
  const s = await o.send('Page.captureScreenshot', params);
  const buf = Buffer.from(s.data, 'base64');
  fs.writeFileSync(ROOT + '/previews/' + name, buf);
  const info = await pngSize(buf);
  report.screenshots.push({ name, ...info, full: !!full });
  return info;
}
async function rect(selector) {
  return await js("(()=>{const e=document.querySelector(" + JSON.stringify(selector) + ");if(!e)return null;const r=e.getBoundingClientRect();return {x:+r.x.toFixed(2),y:+r.y.toFixed(2),w:+r.width.toFixed(2),h:+r.height.toFixed(2),right:+r.right.toFixed(2),bottom:+r.bottom.toFixed(2)};})()");
}
async function click(selector) {
  const pre = await js("(()=>{const e=document.querySelector(" + JSON.stringify(selector) + ");if(!e)return {err:'missing'};if(e.disabled)return {err:'disabled'};e.scrollIntoView({block:'center',inline:'center'});return {ok:true};})()");
  if (!pre || !pre.ok) throw new Error('click pre failed ' + selector + ' ' + JSON.stringify(pre));
  await sleep(140);
  const p = await js("(()=>{const e=document.querySelector(" + JSON.stringify(selector) + ");const r=e.getBoundingClientRect();const x=r.left+r.width/2,y=r.top+r.height/2;const hit=document.elementFromPoint(x,y);return {x,y,w:r.width,h:r.height,hit:!!hit&&(hit===e||e.contains(hit)),hitTag:hit?hit.tagName+'#'+(hit.id||''):null};})()");
  if (!p.hit || p.x < 0 || p.y < 0) throw new Error('element not hit-testable ' + selector + ' ' + JSON.stringify(p));
  await o.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: p.x, y: p.y });
  await o.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: p.x, y: p.y, button: 'left', buttons: 1, clickCount: 1 });
  await o.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: p.x, y: p.y, button: 'left', buttons: 0, clickCount: 1 });
  await sleep(360);
  return p;
}
function rgbTuple(s) { const m = String(s).match(/\d+/g); return m ? m.slice(0,3).map(Number) : null; }
function lumRgb(rgb) { const a = rgb.map(v => { let s=v/255; return s<=0.03928?s/12.92:Math.pow((s+0.055)/1.055,2.4); }); return 0.2126*a[0]+0.7152*a[1]+0.0722*a[2]; }
function contrastRgb(a,b) { const l1=lumRgb(a), l2=lumRgb(b); return (Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05); }
function dumpHistory() { return js("({count:document.getElementById('historyCount').textContent,labels:Array.from(document.querySelectorAll('#historyList li')).map(li=>({label:li.textContent.replace(/^\d+/, ''),cls:li.className})),undoDisabled:document.getElementById('undoBtn').disabled,redoDisabled:document.getElementById('redoBtn').disabled})"); }
function visualState() { return js("(()=>{const root=document.documentElement;const bg=getComputedStyle(document.body).backgroundColor;const btn=document.querySelector('.btn-gold');const cs=getComputedStyle(btn);return {theme:root.dataset.theme,density:root.dataset.density,title:document.getElementById('topTitle').textContent,heroTitle:document.getElementById('displayTitle').textContent,docTitle:document.title,bodyBg:bg,goldBg:cs.backgroundColor,goldColor:cs.color,accentInline:root.style.getPropertyValue('--accent'),accentComputed:getComputedStyle(root).getPropertyValue('--accent').trim(),accentLabel:document.getElementById('accentLabel').textContent,undone:Array.from(document.querySelectorAll('#historyList li.is-undone')).map(x=>x.textContent)};})()"); }
const layoutExpr = "(()=>{const q=s=>{const e=document.querySelector(s);if(!e)return null;const r=e.getBoundingClientRect();return {x:+r.x.toFixed(1),y:+r.y.toFixed(1),w:+r.width.toFixed(1),h:+r.height.toFixed(1),right:+r.right.toFixed(1),bottom:+r.bottom.toFixed(1)}};return {innerW:window.innerWidth,innerH:window.innerHeight,scrollW:document.documentElement.scrollWidth,scrollH:document.documentElement.scrollHeight,bodyScrollW:document.body.scrollWidth,app:q('.app'),topbar:q('.topbar'),hero:q('.hero'),site:q('.site-panel'),deck:q('.deck'),footer:q('.footer')};})()";

try {
  o = await newTab(PORT, PAGE_URL);
  o.ws.addEventListener('message', ev => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.method === 'Runtime.exceptionThrown') report.errors.push({ type: 'exception', text: msg.params.exceptionDetails.text, detail: msg.params.exceptionDetails.exception && msg.params.exceptionDetails.exception.description });
      if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') report.errors.push({ type: 'log', text: msg.params.entry.text, url: msg.params.entry.url });
    } catch (e) {}
  });
  await o.send('Log.enable');
  await setViewport(1440, 900, false);
  await reloadReady();

  /* A. Initial paint and desktop geometry */
  const initial = await visualState();
  const initialHistory = await dumpHistory();
  const initialLayout = await js(layoutExpr);
  report.metrics.initial = { initial, initialHistory, initialLayout };
  check('desktop loads with three themes available and no JS exceptions', report.errors.length === 0, report.errors);
  check('initial state is abyss / comfortable / 雾屿航志', initial.theme === 'abyss' && initial.density === 'comfortable' && initial.title === '雾屿航志' && initial.heroTitle === '雾屿航志', initial);
  check('initial history is 1 / 1 with undo and redo disabled', initialHistory.count === '1 / 1' && initialHistory.undoDisabled && initialHistory.redoDisabled, initialHistory);
  check('desktop has no horizontal overflow', initialLayout.scrollW <= 1440 && initialLayout.bodyScrollW <= 1440, initialLayout);
  check('desktop hero, site panel and deck are laid out inside viewport width', initialLayout.hero.right <= 1440 && initialLayout.site.right <= 1440 && initialLayout.deck.right <= 1440 && initialLayout.hero.x >= 0 && initialLayout.hero.w > 500 && initialLayout.deck.w > 300, initialLayout);
  const initialChoiceTitles = await js("Array.from(document.querySelectorAll('.choice b')).map(b=>b.textContent)");
  check('initial choice panel offers two authored actions for 余烬岬', initialChoiceTitles.length === 2 && initialChoiceTitles[0] === '拾起半截灯芯' && initialChoiceTitles[1] === '把潮银压在铜铃下', initialChoiceTitles);
  await savePng('01_深潮铜金_1440x900.png', false);
  const baseLook = await js("(()=>{const q=s=>getComputedStyle(document.querySelector(s));return {heroH:document.querySelector('.hero').getBoundingClientRect().height,heroPadTop:parseFloat(q('.hero-copy').paddingTop),deckPadTop:parseFloat(q('.deck').paddingTop),deckPadLeft:parseFloat(q('.deck').paddingLeft),siteH:document.querySelector('.site-panel').getBoundingClientRect().height,topbarH:document.querySelector('.topbar').getBoundingClientRect().height};})()");
  report.metrics.baseLook = baseLook;

  /* B. Open the workbench with a real pointer */
  const openHit = await click('#openAtelier');
  const openState = await js("({open:document.getElementById('atelier').classList.contains('open'),aria:document.getElementById('atelier').getAttribute('aria-hidden'),inert:document.querySelector('.app').inert,active:document.activeElement&&document.activeElement.id})");
  check('real click opens local workbench and moves focus to title field', openState.open && openState.aria === 'false' && openState.inert === true && openState.active === 'titleInput', { openHit, openState });

  /* C. Theme change: folio */
  await click('[data-theme-opt="folio"]');
  let v = await visualState(); let h = await dumpHistory();
  report.metrics.folio = { v, h };
  check('real click switches to folio parchment tokens', v.theme === 'folio' && v.bodyBg === 'rgb(232, 220, 195)' && v.goldBg === 'rgb(184, 73, 47)', v);
  check('theme change records one history entry', h.count === '2 / 2' && h.labels.length === 2 && h.labels[1].label.includes('主题 → 烬纸古籍') && !h.undoDisabled && h.redoDisabled, h);
  const pressed = await js("Array.from(document.querySelectorAll('[data-theme-opt]')).map(b=>[b.dataset.themeOpt,b.getAttribute('aria-pressed')])");
  check('theme buttons expose correct aria-pressed state', JSON.stringify(pressed) === JSON.stringify([['abyss','false'],['folio','true'],['neon','false']]), pressed);

  /* D. Real text entry, live preview, commit on blur */
  await js("(()=>{const i=document.getElementById('titleInput');i.focus();i.select();})()");
  await o.send('Input.insertText', { text: '雾港来信' });
  await sleep(250);
  const previewLive = await js("({top:document.getElementById('topTitle').textContent,hero:document.getElementById('displayTitle').textContent,doc:document.title,input:document.getElementById('titleInput').value,count:document.getElementById('historyCount').textContent})");
  check('real keyboard input updates both titles live before blur', previewLive.top === '雾港来信' && previewLive.hero === '雾港来信' && previewLive.doc.startsWith('雾港来信') && previewLive.input === '雾港来信' && previewLive.count === '2 / 2', previewLive);
  await js("document.getElementById('titleInput').blur()");
  await sleep(260);
  h = await dumpHistory();
  check('blur commits one title edit to local history', h.count === '3 / 3' && h.labels[2].label.includes('题名 → 雾港来信'), h);
  const maxLen = await js("document.getElementById('titleInput').maxLength");
  check('title input enforces a 12-character limit', maxLen === 12, maxLen);

  /* E. Custom accent and computed contrast */
  await click('[data-accent-opt="#ff7f73"]');
  v = await visualState(); h = await dumpHistory();
  report.metrics.accent = { v, h };
  const txtContrast = contrastRgb(rgbTuple(v.goldBg), rgbTuple(v.goldColor));
  report.metrics.accent.buttonContrast = +txtContrast.toFixed(2);
  check('coral accent is applied to real UI token and recorded', v.accentInline === '#ff7f73' && v.accentComputed === '#ff7f73' && v.goldBg === 'rgb(255, 127, 115)' && v.accentLabel === '珊瑚焰' && h.count === '4 / 4' && h.labels[3].label.includes('强调色 → 珊瑚焰'), { v, h });
  check('chosen custom accent keeps primary button contrast >= 4.5:1', txtContrast >= 4.5, +txtContrast.toFixed(2));
  const accentPressed = await js("Array.from(document.querySelectorAll('[data-accent-opt]')).map(b=>[b.dataset.accentName,b.getAttribute('aria-pressed')])");
  check('accent choices expose exclusive pressed state', accentPressed.filter(x => x[1] === 'true').length === 1 && accentPressed.find(x => x[1] === 'true')[0] === '珊瑚焰', accentPressed);

  /* F. Density edit */
  await click('[data-density-opt="compact"]');
  v = await visualState(); h = await dumpHistory();
  const compactLook = await js("(()=>{const q=s=>getComputedStyle(document.querySelector(s));return {heroH:document.querySelector('.hero').getBoundingClientRect().height,heroPadTop:parseFloat(q('.hero-copy').paddingTop),deckPadTop:parseFloat(q('.deck').paddingTop),deckPadLeft:parseFloat(q('.deck').paddingLeft),siteH:document.querySelector('.site-panel').getBoundingClientRect().height,topbarH:document.querySelector('.topbar').getBoundingClientRect().height};})()");
  report.metrics.compactLook = compactLook;
  check('density switch changes real spacing and records history', v.density === 'compact' && compactLook.heroPadTop < baseLook.heroPadTop && compactLook.deckPadTop < baseLook.deckPadTop && compactLook.deckPadLeft < baseLook.deckPadLeft && compactLook.siteH < baseLook.siteH && h.count === '5 / 5' && h.labels[4].label.includes('界面密度 → 紧凑'), { v, h, compactLook, baseLook });
  const densityPressed = await js("Array.from(document.querySelectorAll('[data-density-opt]')).map(b=>[b.dataset.densityOpt,b.getAttribute('aria-pressed')])");
  check('density controls expose exclusive pressed state', densityPressed[0][1] === 'false' && densityPressed[1][1] === 'true', densityPressed);
  await savePng('07_工作台_实时调校_1440x900.png', false);
  const names = await js("Array.from(document.querySelectorAll('#historyList li')).map(li=>li.textContent)");
  check('history shows all five states with the fifth current', names.length === 5 && names[4].includes('界面密度 → 紧凑'), names);

  /* G. Undo twice from real buttons, redo twice, then branch after undo */
  await click('#undoBtn');
  v = await visualState(); h = await dumpHistory();
  check('undo once restores comfortable spacing while preserving accent and title', v.density === 'comfortable' && v.accentInline === '#ff7f73' && v.title === '雾港来信' && h.count === '4 / 5' && !h.undoDisabled && !h.redoDisabled && v.undone.length === 1, { v, h });
  await click('#undoBtn');
  v = await visualState(); h = await dumpHistory();
  report.metrics.undoTwice = { v, h };
  check('undo twice restores custom accent to theme default while preserving title', v.density === 'comfortable' && v.accentInline === '' && v.accentLabel === '跟随主题' && v.goldBg === 'rgb(184, 73, 47)' && v.title === '雾港来信' && h.count === '3 / 5' && v.undone.length === 2, { v, h });
  const afterUndoAccent = await js("document.querySelectorAll('[data-accent-opt][aria-pressed=true]').length");
  check('undo resets accent button selection to follow-theme', afterUndoAccent === 0, afterUndoAccent);
  await click('#redoBtn');
  v = await visualState(); h = await dumpHistory();
  check('redo once restores custom coral accent without restoring later density', v.accentInline === '#ff7f73' && v.density === 'comfortable' && h.count === '4 / 5' && v.undone.length === 1, { v, h });
  await click('#redoBtn');
  v = await visualState(); h = await dumpHistory();
  check('redo twice restores compact density and latest state', v.accentInline === '#ff7f73' && v.density === 'compact' && h.count === '5 / 5' && v.undone.length === 0 && h.redoDisabled, { v, h });
  await click('#undoBtn');
  await click('#resetAccent');
  v = await visualState(); h = await dumpHistory();
  check('new edit after undo replaces the discarded redo branch with one new entry', h.count === '5 / 5' && h.redoDisabled && v.accentInline === '' && h.labels.length === 5 && h.labels[4].label.includes('强调色 → 跟随主题') && !h.labels.some(x => x.label.includes('界面密度')) && v.title === '雾港来信' && v.theme === 'folio', { v, h });
  let guard = 0;
  while (!(await dumpHistory()).undoDisabled && guard < 8) { await click('#undoBtn'); guard += 1; }
  v = await visualState(); h = await dumpHistory();
  check('undo boundary returns to original appearance and disables undo', v.theme === 'abyss' && v.title === '雾屿航志' && v.density === 'comfortable' && v.accentInline === '' && h.count === '1 / 5' && h.undoDisabled && !h.redoDisabled && v.undone.length === 4, { v, h, guard });
  const inputAfterUndo = await js("document.getElementById('titleInput').value");
  check('title input follows undo back to original value', inputAfterUndo === '雾屿航志', inputAfterUndo);

  /* H. Close workbench, verify focus return */
  await click('#closeAtelier');
  const closed = await js("({open:document.getElementById('atelier').classList.contains('open'),aria:document.getElementById('atelier').getAttribute('aria-hidden'),inert:document.querySelector('.app').inert,active:document.activeElement&&document.activeElement.id})");
  check('workbench closes cleanly and releases app inert state', !closed.open && closed.aria === 'true' && closed.inert === false, closed);
  check('focus returns to the opener after closing workbench', closed.active === 'openAtelier', closed);

  /* I. Clean visual comparisons across all three themes at 1440x900 */
  await reloadReady();
  await savePng('01_深潮铜金_1440x900.png', false);
  await click('#openAtelier'); await click('[data-theme-opt="folio"]'); await click('#closeAtelier'); await sleep(450);
  let clean = await js(layoutExpr); report.metrics.cleanFolio = clean;
  check('folio desktop preview renders cleanly without horizontal overflow', clean.scrollW <= 1440 && clean.hero.right <= 1440 && clean.deck.right <= 1440, clean);
  await savePng('02_烬纸古籍_1440x900.png', false);
  await click('#openAtelier'); await click('[data-theme-opt="neon"]'); await click('#closeAtelier'); await sleep(450);
  v = await visualState(); clean = await js(layoutExpr); report.metrics.cleanNeon = { v, clean };
  check('neon desktop uses midnight ink palette and fits viewport', v.theme === 'neon' && v.bodyBg === 'rgb(8, 8, 26)' && v.goldBg === 'rgb(255, 108, 199)' && clean.scrollW <= 1440 && clean.hero.right <= 1440 && clean.deck.right <= 1440, { v, clean });
  await savePng('03_夜航电台_1440x900.png', false);

  /* J. Full authored game loop with real pointer clicks */
  await reloadReady();
  await click('.choice[data-choice="bell"]');
  let g = await js("({wick:+document.getElementById('wickNum').textContent,silver:+document.getElementById('silverNum').textContent,clues:+document.getElementById('clueNum').textContent,obj:document.getElementById('objectiveCount').textContent,progress:document.getElementById('progressBar').style.width,done:document.querySelector('.choice-done b')?.textContent,next:document.getElementById('nextIsleText').textContent,journal:Array.from(document.querySelectorAll('#journalList .entry h5')).map(x=>x.textContent),lit:document.querySelectorAll('.obj-nodes .is-lit').length})");
  report.metrics.gameStep1 = g;
  check('first real action applies resource cost/reward and writes journal', g.wick === 3 && g.silver === 11 && g.clues === 1 && g.obj === '1 / 3' && parseFloat(g.progress) > 33.33 && parseFloat(g.progress) < 33.34 && g.done.includes('把潮银压在铜铃下') && g.next.includes('回音井') && g.lit === 1 && g.journal.length === 1 && g.journal[0].includes('余烬岬 · 问铃'), g);
  await click('#nextIsle'); await sleep(250);
  let site = await js("({name:document.getElementById('siteName').textContent,active:document.querySelector('.island.is-active')?.dataset.site,choices:Array.from(document.querySelectorAll('.choice b')).map(x=>x.textContent)})");
  check('hero CTA selects next unvisited island 回音井 and refreshes choices', site.name === '回音井' && site.active === 'well' && site.choices[0] === '俯身听完这回声' && site.choices[1] === '掷两枚潮银入井', site);
  await click('.choice[data-choice="wish"]');
  g = await js("({wick:+document.getElementById('wickNum').textContent,silver:+document.getElementById('silverNum').textContent,clues:+document.getElementById('clueNum').textContent,obj:document.getElementById('objectiveCount').textContent,next:document.getElementById('nextIsleText').textContent,journal:Array.from(document.querySelectorAll('#journalList .entry h5')).map(x=>x.textContent),lit:document.querySelectorAll('.obj-nodes .is-lit').length})");
  report.metrics.gameStep2 = g;
  check('second real action changes resources and prepends newest journal entry', g.wick === 4 && g.silver === 9 && g.clues === 1 && g.obj === '2 / 3' && g.next.includes('无灯湾') && g.lit === 2 && g.journal.length === 2 && g.journal[0].includes('回音井 · 许愿') && g.journal[1].includes('余烬岬 · 问铃'), g);
  await click('#nextIsle'); await sleep(250);
  site = await js("({name:document.getElementById('siteName').textContent,active:document.querySelector('.island.is-active')?.dataset.site,choices:Array.from(document.querySelectorAll('.choice b')).map(x=>x.textContent)})");
  check('hero CTA reaches final island 无灯湾 with its own choices', site.name === '无灯湾' && site.active === 'bay' && site.choices[0] === '以余烬照亮礁石' && site.choices[1] === '借着月色拾星贝', site);
  await click('.choice[data-choice="burn"]'); await sleep(450);
  const end = await js("({hidden:document.getElementById('ending').hidden,wick:document.getElementById('endWick').textContent,silver:document.getElementById('endSilver').textContent,clues:document.getElementById('endClues').textContent,summary:document.getElementById('endingSummary').textContent,obj:document.getElementById('objectiveCount').textContent,progress:document.getElementById('progressBar').style.width,next:document.getElementById('nextIsleText').textContent,active:document.activeElement&&document.activeElement.id,inert:document.querySelector('.app').inert,journal:document.querySelectorAll('#journalList .entry').length})");
  report.metrics.ending = end;
  check('third action opens authored ending with resources matching played choices', end.hidden === false && end.wick === '3' && end.silver === '12' && end.clues === '2' && end.summary.includes('三座灯屿') && end.obj === '3 / 3' && end.progress === '100%' && end.journal === 3 && end.inert === true && end.active === 'replayVoyage', end);
  await savePng('06_通关结算_1440x900.png', false);

  /* K. Ending close, reopen, replay, reset */
  await click('#closeEnding');
  let afterClose = await js("({hidden:document.getElementById('ending').hidden,next:document.getElementById('nextIsleText').textContent,active:document.activeElement&&document.activeElement.id,inert:document.querySelector('.app').inert})");
  check('closing ending leaves completed voyage intact and exposes replay entry', afterClose.hidden === true && afterClose.next.includes('重温这一夜') && afterClose.inert === false && afterClose.active === 'nextIsle', afterClose);
  await click('#nextIsle'); await sleep(300);
  check('completed CTA reopens ending', await js("document.getElementById('ending').hidden") === false);
  await click('#replayVoyage'); await sleep(450);
  g = await js("({hidden:document.getElementById('ending').hidden,wick:+document.getElementById('wickNum').textContent,silver:+document.getElementById('silverNum').textContent,clues:+document.getElementById('clueNum').textContent,obj:document.getElementById('objectiveCount').textContent,choices:document.querySelectorAll('.choice').length,empty:document.querySelector('#journalList .entry h5')?.textContent,theme:document.documentElement.dataset.theme,active:document.activeElement&&document.activeElement.className})");
  check('replay resets voyage, resources, journal and restores first choice', g.hidden === true && g.wick === 3 && g.silver === 12 && g.clues === 0 && g.obj === '0 / 3' && g.choices === 2 && g.empty && g.empty.includes('潮声已起'), g);
  await click('.choice[data-choice="pick"]');
  g = await js("({wick:+document.getElementById('wickNum').textContent,obj:document.getElementById('objectiveCount').textContent})");
  check('second run is truly playable with fresh choices', g.wick === 4 && g.obj === '1 / 3', g);
  await click('#resetVoyage'); await sleep(250);
  g = await js("({wick:+document.getElementById('wickNum').textContent,silver:+document.getElementById('silverNum').textContent,clues:+document.getElementById('clueNum').textContent,obj:document.getElementById('objectiveCount').textContent,choices:document.querySelectorAll('.choice').length,toast:document.getElementById('toast').textContent})");
  check('reset voyage restores starting resources and choices and informs user', g.wick === 3 && g.silver === 12 && g.clues === 0 && g.obj === '0 / 3' && g.choices === 2 && g.toast.includes('外观调校保持不变'), g);

  /* L. Mobile 390 x 844: real mobile metrics, no overflow, interactive drawer */
  await setViewport(390, 844, true);
  await reloadReady();
  const mLayout = await js(layoutExpr);
  report.metrics.mobile = mLayout;
  check('mobile 390x844 has no horizontal overflow', mLayout.innerW === 390 && mLayout.scrollW <= 390 && mLayout.bodyScrollW <= 390, mLayout);
  check('mobile topbar, hero, site panel and deck fit inside 390px', mLayout.topbar.x >= 0 && mLayout.topbar.right <= 390 && mLayout.hero.x >= 0 && mLayout.hero.right <= 390 && mLayout.site.x >= 0 && mLayout.site.right <= 390 && mLayout.deck.x >= 0 && mLayout.deck.right <= 390 && mLayout.app.right <= 390, mLayout);
  const mobileParts = await js("(()=>{const q=s=>{const r=document.querySelector(s).getBoundingClientRect();return {w:+r.width.toFixed(1),h:+r.height.toFixed(1),x:+r.x.toFixed(1),y:+r.y.toFixed(1),right:+r.right.toFixed(1)}};return {rail:getComputedStyle(document.querySelector('.rail')).display,topbar:q('.topbar'),hero:q('.hero'),map:q('.map-area'),site:q('.site-panel'),deck:q('.deck'),footer:q('.footer'),scrollW:document.documentElement.scrollWidth,scrollH:document.documentElement.scrollHeight};})()");
  report.metrics.mobileParts = mobileParts;
  check('mobile collapses desktop rail and stacks map above selected beacon', mobileParts.rail === 'none' && mobileParts.hero.h > 600 && mobileParts.map.w <= 340 && mobileParts.map.w > 250 && mobileParts.deck.y > mobileParts.site.y, mobileParts);
  await savePng('04_手机_深潮铜金_390x844.png', false);
  await savePng('04b_手机全页_深潮铜金_390x844.png', true);
  const mobileOpenHit = await click('#openAtelier');
  const mobileOpen = await js("(()=>{const a=document.getElementById('atelier').getBoundingClientRect();return {open:document.getElementById('atelier').classList.contains('open'),aria:document.getElementById('atelier').getAttribute('aria-hidden'),x:+a.x.toFixed(1),right:+a.right.toFixed(1),w:+a.width.toFixed(1),h:+a.height.toFixed(1),scrollW:document.documentElement.scrollWidth,active:document.activeElement&&document.activeElement.id};})()");
  report.metrics.mobileAtelier = mobileOpen;
  check('mobile workbench opens inside viewport with title focused', mobileOpen.open && mobileOpen.aria === 'false' && mobileOpen.x >= 0 && mobileOpen.right <= 390 && mobileOpen.w < 390 && mobileOpen.w > 340 && mobileOpen.active === 'titleInput', { mobileOpenHit, mobileOpen });
  await click('[data-theme-opt="neon"]');
  v = await visualState();
  check('theme switches in real mobile click path', v.theme === 'neon' && v.bodyBg === 'rgb(8, 8, 26)', v);
  await sleep(280);
  await savePng('05_手机_工作台_390x844.png', false);
  await click('#closeAtelier');
  const mobileAfter = await js("({hidden:document.getElementById('atelier').getAttribute('aria-hidden'),inert:document.querySelector('.app').inert,theme:document.documentElement.dataset.theme,scrollW:document.documentElement.scrollWidth})");
  check('mobile workbench closes without overflow and theme remains applied', mobileAfter.hidden === 'true' && mobileAfter.inert === false && mobileAfter.theme === 'neon' && mobileAfter.scrollW <= 390, mobileAfter);

  /* M. Small phone edge 360x780 smoke */
  await setViewport(360, 780, true); await reloadReady();
  const sLayout = await js(layoutExpr);
  report.metrics.smallPhone = sLayout;
  check('360x780 small-phone smoke has no horizontal overflow', sLayout.innerW === 360 && sLayout.scrollW <= 360 && sLayout.bodyScrollW <= 360 && sLayout.topbar.right <= 360 && sLayout.hero.right <= 360 && sLayout.deck.right <= 360, sLayout);
  check('still no uncaught JS errors or console errors after full QA', report.errors.length === 0, report.errors);
} catch (e) {
  report.errors.push({ type: 'qa-script', text: String(e && e.stack || e) });
} finally {
  if (o) { try { o.close(); } catch (e) {} if (o.target) await closeTarget(PORT, o.target.id); }
  report.endedAt = new Date().toISOString();
  report.passed = report.checks.filter(c => c.pass).length;
  report.failed = report.checks.filter(c => !c.pass).length;
  console.log('@@QA@@' + JSON.stringify(report));
  process.exit(report.failed === 0 && report.errors.length === 0 ? 0 : 1);
}
