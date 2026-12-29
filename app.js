'use strict';
/* 雾屿航志 · TIDEWEAVER — hand-authored local prototype logic.
   No network, no external libraries, no model calls. */
(function () {
  var root = document.documentElement;
  function $(id) { return document.getElementById(id); }
  function pad2(n) { return String(n).padStart(2, '0'); }

  /* ---------- themes and appearance history ---------- */
  var THEMES = {
    abyss: { name: '深潮铜金', accent: '#f2be79', accentInk: '#102014' },
    folio: { name: '烬纸古籍', accent: '#b8492f', accentInk: '#fff4dd' },
    neon: { name: '夜航电台', accent: '#ff6cc7', accentInk: '#1b0c24' }
  };
  var INITIAL_APPEARANCE = { title: '雾屿航志', theme: 'abyss', accent: null, density: 'comfortable' };
  var editHistory = [{ label: '初始状态 · 深潮铜金', state: Object.assign({}, INITIAL_APPEARANCE) }];
  var historyIndex = 0;

  var titleInput = $('titleInput');
  var undoBtn = $('undoBtn');
  var redoBtn = $('redoBtn');
  var historyCount = $('historyCount');
  var historyList = $('historyList');
  var accentLabel = $('accentLabel');
  var atelier = $('atelier');
  var appEl = document.querySelector('.app');
  var toast = $('toast');

  function hexToRgb(hex) {
    var n = parseInt(hex.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function luminance(hex) {
    var c = hexToRgb(hex).map(function (v) {
      var s = v / 255;
      return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function contrast(a, b) {
    var l1 = luminance(a), l2 = luminance(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  function bestInk(bg) {
    var dark = '#102014', light = '#fff7e8';
    return contrast(bg, dark) >= contrast(bg, light) ? dark : light;
  }
  function shownTitle(raw) {
    var t = String(raw == null ? '' : raw).trim();
    return t || '未命名航志';
  }
  function paintTitle(t) {
    $('topTitle').textContent = t;
    $('displayTitle').textContent = t;
    document.title = t + ' · 可玩界面原型';
  }
  function currentAppearance() { return editHistory[historyIndex].state; }

  function applyAppearance(app) {
    root.dataset.theme = app.theme;
    root.dataset.density = app.density;
    var palette = THEMES[app.theme];
    if (app.accent) {
      root.style.setProperty('--accent', app.accent);
      root.style.setProperty('--accent-ink', bestInk(app.accent));
    } else {
      root.style.removeProperty('--accent');
      root.style.removeProperty('--accent-ink');
    }
    document.querySelectorAll('[data-theme-opt]').forEach(function (btn) {
      btn.setAttribute('aria-pressed', String(btn.dataset.themeOpt === app.theme));
    });
    document.querySelectorAll('[data-accent-opt]').forEach(function (btn) {
      var on = !!app.accent && btn.dataset.accentOpt === app.accent;
      btn.setAttribute('aria-pressed', String(on));
      if (on) accentLabel.textContent = btn.dataset.accentName;
    });
    if (!app.accent) accentLabel.textContent = '跟随主题';
    document.querySelectorAll('[data-density-opt]').forEach(function (btn) {
      btn.setAttribute('aria-pressed', String(btn.dataset.densityOpt === app.density));
    });
    titleInput.value = app.title;
    paintTitle(shownTitle(app.title));
  }

  function renderHistory(scrollToCurrent) {
    undoBtn.disabled = historyIndex <= 0;
    redoBtn.disabled = historyIndex >= editHistory.length - 1;
    historyCount.textContent = (historyIndex + 1) + ' / ' + editHistory.length;
    historyList.textContent = '';
    editHistory.forEach(function (entry, i) {
      var li = document.createElement('li');
      if (i === historyIndex) li.classList.add('is-current');
      else if (i > historyIndex) li.classList.add('is-undone');
      var idx = document.createElement('span');
      idx.className = 'h-index';
      idx.textContent = pad2(i + 1);
      var label = document.createElement('span');
      label.className = 'h-label';
      label.textContent = entry.label;
      li.appendChild(idx);
      li.appendChild(label);
      historyList.appendChild(li);
    });
    if (scrollToCurrent) {
      var cur = historyList.querySelector('.is-current');
      if (cur) cur.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
  }

  function pushAppearance(next, label) {
    editHistory.splice(historyIndex + 1);
    editHistory.push({ label: label, state: Object.assign({}, next) });
    historyIndex = editHistory.length - 1;
    applyAppearance(currentAppearance());
    renderHistory(true);
  }

  function commitTitle() {
    var cur = currentAppearance();
    var value = titleInput.value.trim().slice(0, 12);
    if (value === cur.title) {
      titleInput.value = cur.title;
      paintTitle(shownTitle(cur.title));
      return false;
    }
    pushAppearance(Object.assign({}, cur, { title: value }), value ? '题名 → ' + value : '题名 → 未命名航志');
    return true;
  }

  function undo() {
    if (historyIndex <= 0) return;
    historyIndex -= 1;
    applyAppearance(currentAppearance());
    renderHistory(true);
  }
  function redo() {
    if (historyIndex >= editHistory.length - 1) return;
    historyIndex += 1;
    applyAppearance(currentAppearance());
    renderHistory(true);
  }

  /* ---------- game data: all names and prose are original demo material ---------- */
  var ORDER = ['ember', 'well', 'bay'];
  var SITES = {
    ember: {
      index: '01', glyph: '✦', name: '余烬岬', en: 'EMBER CAPE',
      desc: '风把旧王的烽火吹成金色砂砾。灯塔只剩半截，守灯人的铜铃仍在水下轻响。',
      coordN: 'N 31°07′', coordE: 'E 122°18′', beacon: 'BEACON 01'
    },
    well: {
      index: '02', glyph: '◎', name: '回音井', en: 'ECHO WELL',
      desc: '井口悬在潮间带的岩层里。俯身时，你听见的不是水声，而是某个尚未说出口的答案。',
      coordN: 'N 31°09′', coordE: 'E 122°21′', beacon: 'BEACON 02'
    },
    bay: {
      index: '03', glyph: '≈', name: '无灯湾', en: 'LANTERNLESS BAY',
      desc: '传说这里的灯塔从未亮过。可每当月亮落入海面，礁石上便会浮起一条银色的航路。',
      coordN: 'N 31°11′', coordE: 'E 122°24′', beacon: 'BEACON 03'
    }
  };
  var CHOICES = {
    ember: [
      {
        id: 'pick', title: '拾起半截灯芯', hint: '退潮的岩缝里有微光 · 灯芯 +1',
        effect: { wick: 1 },
        entryTitle: '余烬岬 · 拾芯',
        entryText: '你在退潮的岩缝里拾起一截温热的灯芯。它像刚从谁的故事里醒来。余烬灯芯 +1。'
      },
      {
        id: 'bell', title: '把潮银压在铜铃下', hint: '换井底传来的一段旧事 · 潮银 −1',
        effect: { silver: -1, clues: 1 }, require: { silver: 1 },
        entryTitle: '余烬岬 · 问铃',
        entryText: '你把一枚潮银压在铜铃下。风过三巡，井底传来一段模糊的旧歌。你记下了它的调子。潮银 −1 · 潮汐线索 +1。'
      }
    ],
    well: [
      {
        id: 'listen', title: '俯身听完这回声', hint: '不必留下什么，只安静听一会儿 · 线索 +1',
        effect: { clues: 1 },
        entryTitle: '回音井 · 听潮',
        entryText: '你没有许愿，只把耳朵贴近井口。回声绕过一圈，替你把心里的问题说清楚了。潮汐线索 +1。'
      },
      {
        id: 'wish', title: '掷两枚潮银入井', hint: '井水回赠一缕冷焰 · 灯芯 +1',
        effect: { silver: -2, wick: 1 }, require: { silver: 2 },
        entryTitle: '回音井 · 许愿',
        entryText: '两枚潮银落进深蓝。井水没有立刻回答，只在你掌心放下一缕不灭的冷焰。潮银 −2 · 余烬灯芯 +1。'
      }
    ],
    bay: [
      {
        id: 'burn', title: '以余烬照亮礁石', hint: '分出一点灯火为迷舟照路 · 灯芯 −1',
        effect: { wick: -1, silver: 3, clues: 1 }, require: { wick: 1 },
        entryTitle: '无灯湾 · 燃芯',
        entryText: '你分出一缕灯芯，礁石上的路短暂亮起。一艘迷舟循光靠岸，留下一小袋潮银，也留下那条久无人走的航线。余烬灯芯 −1 · 潮银 +3 · 潮汐线索 +1。'
      },
      {
        id: 'shell', title: '借着月色拾星贝', hint: '不耗灯芯，沿岸慢走 · 潮银 +2',
        effect: { silver: 2, clues: 1 },
        entryTitle: '无灯湾 · 拾贝',
        entryText: '没有灯，你便借着月色辨认潮痕。沙里躺着两枚星贝，壳内还留着很淡的潮声。潮银 +2 · 潮汐线索 +1。'
      }
    ]
  };

  function freshGame() {
    return { wick: 3, silver: 12, clues: 0, visited: [], taken: {}, log: [], site: 'ember', turns: 0 };
  }
  var game = freshGame();
  var endingOpen = false;
  var atelierOpen = false;
  var previousFocus = null;
  var lastNav = 'atlas';
  var toastTimer = null;

  var choicesEl = $('choices');
  var journalList = $('journalList');
  var islands = Array.prototype.slice.call(document.querySelectorAll('.island'));
  var objNodes = Array.prototype.slice.call(document.querySelectorAll('[data-obj]'));
  var railButtons = Array.prototype.slice.call(document.querySelectorAll('.rail-item'));
  var ending = $('ending');
  var endingSummary = $('endingSummary');
  var replayVoyage = $('replayVoyage');
  var nextIsle = $('nextIsle');

  function showToast(msg) {
    if (toastTimer) window.clearTimeout(toastTimer);
    toast.textContent = msg;
    toast.classList.add('show');
    toastTimer = window.setTimeout(function () { toast.classList.remove('show'); }, 2400);
  }
  function available(choice) {
    if (!choice.require) return true;
    return Object.keys(choice.require).every(function (key) { return game[key] >= choice.require[key]; });
  }
  function nextUnvisited() {
    var unvisited = ORDER.filter(function (id) { return game.visited.indexOf(id) < 0; });
    if (!unvisited.length) return null;
    var start = ORDER.indexOf(game.site);
    for (var step = 1; step <= ORDER.length; step += 1) {
      var candidate = ORDER[(start + step) % ORDER.length];
      if (unvisited.indexOf(candidate) >= 0) return candidate;
    }
    return null;
  }

  function renderGame() {
    $('wickNum').textContent = game.wick;
    $('silverNum').textContent = game.silver;
    $('clueNum').textContent = game.clues;
    $('objectiveCount').textContent = game.visited.length + ' / 3';
    $('progressText').textContent = game.visited.length + ' / 3 灯屿已踏访';
    $('progressBar').style.width = (game.visited.length / 3 * 100) + '%';
    objNodes.forEach(function (node) {
      node.classList.toggle('is-lit', game.visited.indexOf(node.dataset.obj) >= 0);
    });
    islands.forEach(function (el) {
      var id = el.dataset.site;
      el.classList.toggle('is-active', id === game.site);
      el.classList.toggle('is-visited', game.visited.indexOf(id) >= 0);
      el.setAttribute('aria-pressed', String(id === game.site));
    });

    var site = SITES[game.site];
    $('siteGlyph').textContent = site.glyph;
    $('siteIndex').textContent = site.index;
    $('siteName').textContent = site.name;
    $('siteEn').textContent = site.en;
    $('siteDesc').textContent = site.desc;
    var coords = document.querySelector('.site-coords');
    var spans = coords.querySelectorAll('span');
    spans[0].textContent = site.coordN;
    spans[1].textContent = site.coordE;
    coords.querySelector('small').textContent = site.beacon;
    $('choiceSite').textContent = site.name;

    choicesEl.textContent = '';
    if (game.visited.indexOf(game.site) >= 0) {
      var taken = game.taken[game.site];
      var done = document.createElement('div');
      done.className = 'choice-done';
      var mark = document.createElement('span');
      mark.className = 'done-mark';
      mark.textContent = '✓';
      var doneCopy = document.createElement('div');
      var doneTitle = document.createElement('b');
      doneTitle.textContent = '已落笔 · ' + taken.title;
      var doneHint = document.createElement('small');
      doneHint.textContent = '这一笔已经写进手记，可回到航图探访其他灯屿。';
      doneCopy.appendChild(doneTitle);
      doneCopy.appendChild(doneHint);
      done.appendChild(mark);
      done.appendChild(doneCopy);
      choicesEl.appendChild(done);
    } else {
      CHOICES[game.site].forEach(function (choice, i) {
        var ok = available(choice);
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'choice';
        btn.dataset.choice = choice.id;
        btn.disabled = !ok;
        btn.innerHTML = '<span class="choice-num">' + pad2(i + 1) + '</span>'
          + '<span class="choice-text"><b>' + choice.title + '</b><small>' + choice.hint + (ok ? '' : ' · 当前不足') + '</small></span>'
          + '<svg class="icon" aria-hidden="true"><use href="#i-arrow"></use></svg>';
        btn.addEventListener('click', function () { takeChoice(game.site, choice.id); });
        choicesEl.appendChild(btn);
      });
    }

    journalList.textContent = '';
    if (!game.log.length) {
      var empty = document.createElement('div');
      empty.className = 'entry';
      empty.innerHTML = '<h5><span>序</span>潮声已起</h5><p>夜潮正静。点击航图上的灯屿，或在右侧选择行动；每一次落笔，都会留在这本手记里。</p>';
      journalList.appendChild(empty);
    } else {
      game.log.slice().reverse().forEach(function (item, i) {
        var entry = document.createElement('article');
        entry.className = 'entry' + (i === 0 ? ' is-fresh' : '');
        var h = document.createElement('h5');
        var glyph = document.createElement('span');
        glyph.textContent = item.glyph;
        h.appendChild(glyph);
        h.appendChild(document.createTextNode(item.title));
        var p = document.createElement('p');
        p.textContent = item.text;
        entry.appendChild(h);
        entry.appendChild(p);
        journalList.appendChild(entry);
      });
    }
    var stepNo = Math.min(3, game.turns + 1);
    $('turnLabel').textContent = 'NIGHT 07 · ' + pad2(stepNo);

    var next = nextUnvisited();
    if (!next) $('nextIsleText').textContent = '航志已写完 · 重温这一夜';
    else $('nextIsleText').textContent = (next === game.site ? '落笔 · ' : '启航 · ') + SITES[next].name;
  }

  function setRailActive(name) {
    railButtons.forEach(function (b) { b.classList.toggle('is-active', b.dataset.nav === name); });
  }
  function selectSite(id, focusChoice) {
    if (!SITES[id]) return;
    game.site = id;
    renderGame();
    if (!atelierOpen) { lastNav = 'atlas'; setRailActive('atlas'); }
    if (focusChoice) {
      var first = choicesEl.querySelector('button:not(:disabled)');
      if (first) {
        first.focus({ preventScroll: true });
        first.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      }
    }
  }
  function takeChoice(siteId, choiceId) {
    if (endingOpen || game.visited.indexOf(siteId) >= 0 || game.site !== siteId) return;
    var choice = CHOICES[siteId].find(function (c) { return c.id === choiceId; });
    if (!choice) return;
    if (!available(choice)) { showToast('资源不足，换一种行动吧。'); return; }
    game.visited.push(siteId);
    game.turns += 1;
    Object.keys(choice.effect).forEach(function (key) {
      game[key] += choice.effect[key];
      if (key === 'wick') game.wick = Math.min(5, game.wick);
      if (key === 'silver') game.silver = Math.max(0, game.silver);
      if (key === 'clues') game.clues = Math.max(0, game.clues);
    });
    game.taken[siteId] = { title: choice.title, entryTitle: choice.entryTitle, entryText: choice.entryText };
    game.log.push({ glyph: SITES[siteId].glyph, title: choice.entryTitle, text: choice.entryText });
    renderGame();
    if (ORDER.every(function (id) { return game.visited.indexOf(id) >= 0; })) showEnding();
  }

  function showEnding() {
    if (endingOpen) return;
    $('endWick').textContent = game.wick;
    $('endSilver').textContent = game.silver;
    $('endClues').textContent = game.clues;
    endingSummary.textContent = game.clues >= 3
      ? '三座灯屿都留下了你的笔迹，你也带回了三条潮汐线索。灯火、回音与月色，各自替你记住了这一夜的一点答案。'
      : '三座灯屿都留下了你的笔迹。有人选择点亮，有人选择倾听；海图没有标准答案，只有属于你的这一夜。';
    ending.hidden = false;
    endingOpen = true;
    appEl.inert = true;
    window.requestAnimationFrame(function () { if (endingOpen) replayVoyage.focus(); });
  }
  function hideEnding() {
    if (!endingOpen) return;
    ending.hidden = true;
    endingOpen = false;
    appEl.inert = false;
  }
  function resetGame(announce) {
    var fromEnding = endingOpen;
    if (endingOpen) hideEnding();
    game = freshGame();
    renderGame();
    if (announce) showToast('航程已重航，外观调校保持不变。');
    if (fromEnding) {
      window.requestAnimationFrame(function () {
        var first = choicesEl.querySelector('button:not(:disabled)');
        if (first) first.focus({ preventScroll: true });
      });
    }
  }

  function openAtelier() {
    if (endingOpen || atelierOpen) return;
    atelierOpen = true;
    previousFocus = document.activeElement;
    appEl.inert = true;
    atelier.classList.add('open');
    atelier.setAttribute('aria-hidden', 'false');
    setRailActive('atelier');
    // Focus synchronously so the drawer is keyboard-ready even before the next paint.
    if (atelierOpen) titleInput.focus({ preventScroll: true });
    window.requestAnimationFrame(function () { if (atelierOpen && document.activeElement !== titleInput) titleInput.focus({ preventScroll: true }); });
  }
  function closeAtelier(restoreFocus) {
    if (!atelierOpen) return;
    commitTitle();
    atelierOpen = false;
    atelier.classList.remove('open');
    atelier.setAttribute('aria-hidden', 'true');
    appEl.inert = false;
    setRailActive(lastNav);
    if (restoreFocus !== false) {
      var target = previousFocus;
      if (target && document.contains(target) && typeof target.focus === 'function') {
        try { target.focus({ preventScroll: true }); } catch (err) { target.focus(); }
      }
    }
  }

  /* ---------- event wiring ---------- */
  islands.forEach(function (el) {
    el.addEventListener('click', function () { selectSite(el.dataset.site, false); });
  });

  nextIsle.addEventListener('click', function () {
    if (endingOpen) return;
    var next = nextUnvisited();
    if (!next) { showEnding(); return; }
    if (next === game.site) {
      selectSite(next, true);
      showToast('为' + SITES[next].name + '作出选择，写下这一则手记。');
      return;
    }
    selectSite(next, false);
  });

  $('resetVoyage').addEventListener('click', function () { resetGame(true); });
  $('openAtelier').addEventListener('click', openAtelier);
  $('heroAtelier').addEventListener('click', openAtelier);
  $('closeAtelier').addEventListener('click', function () { closeAtelier(true); });

  railButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var nav = btn.dataset.nav;
      if (nav === 'atelier') { openAtelier(); return; }
      if (atelierOpen) closeAtelier(false);
      lastNav = nav;
      setRailActive(nav);
      if (nav === 'atlas') {
        document.querySelector('.hero').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        var active = document.querySelector('.island.is-active');
        if (active) active.focus({ preventScroll: true });
      } else if (nav === 'journal') {
        $('deckTitle').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    });
  });

  document.querySelectorAll('[data-theme-opt]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var cur = currentAppearance();
      var id = btn.dataset.themeOpt;
      if (cur.theme === id) return;
      pushAppearance(Object.assign({}, cur, { theme: id }), '主题 → ' + THEMES[id].name);
    });
  });
  document.querySelectorAll('[data-accent-opt]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var cur = currentAppearance();
      var value = btn.dataset.accentOpt;
      if (cur.accent === value) return;
      pushAppearance(Object.assign({}, cur, { accent: value }), '强调色 → ' + btn.dataset.accentName);
    });
  });
  $('resetAccent').addEventListener('click', function () {
    var cur = currentAppearance();
    if (cur.accent === null) return;
    pushAppearance(Object.assign({}, cur, { accent: null }), '强调色 → 跟随主题');
  });
  document.querySelectorAll('[data-density-opt]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var cur = currentAppearance();
      var value = btn.dataset.densityOpt;
      if (cur.density === value) return;
      pushAppearance(Object.assign({}, cur, { density: value }), '界面密度 → ' + (value === 'compact' ? '紧凑' : '舒展'));
    });
  });

  titleInput.addEventListener('input', function () {
    paintTitle(shownTitle(titleInput.value));
  });
  titleInput.addEventListener('change', commitTitle);
  titleInput.addEventListener('keydown', function (event) {
    if (event.key === 'Enter') { event.preventDefault(); titleInput.blur(); }
  });
  undoBtn.addEventListener('click', undo);
  redoBtn.addEventListener('click', redo);

  replayVoyage.addEventListener('click', function () {
    resetGame(false);
    showToast('再航一夜。题名、主题与密度仍保留着你的调校。');
    window.requestAnimationFrame(function () {
      var first = choicesEl.querySelector('button:not(:disabled)');
      if (first) first.focus({ preventScroll: true });
    });
  });
  $('closeEnding').addEventListener('click', function () {
    hideEnding();
    nextIsle.focus({ preventScroll: true });
  });
  ending.addEventListener('click', function (event) {
    if (event.target === ending) {
      hideEnding();
      nextIsle.focus({ preventScroll: true });
    }
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      if (endingOpen) { event.preventDefault(); hideEnding(); nextIsle.focus({ preventScroll: true }); }
      else if (atelierOpen) { event.preventDefault(); closeAtelier(true); }
      return;
    }
    if (atelierOpen && (event.ctrlKey || event.metaKey) && !event.altKey && document.activeElement !== titleInput) {
      var key = event.key.toLowerCase();
      if (key === 'z') {
        event.preventDefault();
        if (event.shiftKey) redo(); else undo();
        return;
      }
      if (key === 'y' && !event.shiftKey) { event.preventDefault(); redo(); return; }
    }
    if (event.key !== 'Tab') return;
    var scope = endingOpen ? ending.querySelector('.ending-card') : atelierOpen ? atelier : null;
    if (!scope) return;
    var focusables = Array.prototype.slice.call(scope.querySelectorAll('button:not([disabled]),input:not([disabled]),[href],select,textarea'))
      .filter(function (el) { return el.offsetParent !== null; });
    if (!focusables.length) return;
    var first = focusables[0], last = focusables[focusables.length - 1];
    if (event.shiftKey && (document.activeElement === first || !scope.contains(document.activeElement))) {
      event.preventDefault(); last.focus();
    } else if (!event.shiftKey && (document.activeElement === last || !scope.contains(document.activeElement))) {
      event.preventDefault(); first.focus();
    }
  });

  /* ---------- first paint ---------- */
  applyAppearance(currentAppearance());
  renderHistory(false);
  renderGame();
})();
