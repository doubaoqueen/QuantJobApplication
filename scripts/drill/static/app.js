(function () {
  'use strict';

  var FENCE_TILDE = '~~~';
  var FENCE_TICK = String.fromCharCode(96, 96, 96);

  var state = {
    decks: [],
    stats: null,
    session: [],
    idx: 0,
    revealed: false,
    deckId: 'all',
    mode: 'due'
  };

  function $(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function api(path, opts) {
    return fetch(path, opts).then(function (r) {
      if (!r.ok) { throw new Error('HTTP ' + r.status); }
      return r.json();
    });
  }

  function post(path, body) {
    return api(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
  }

  // ---------- 视图切换 ----------
  function showView(name) {
    var views = document.querySelectorAll('.view');
    for (var i = 0; i < views.length; i++) { views[i].classList.remove('active'); }
    var target = $('view-' + name);
    if (target) { target.classList.add('active'); }
    var tabs = document.querySelectorAll('.tab');
    for (var j = 0; j < tabs.length; j++) {
      tabs[j].classList.toggle('active', tabs[j].getAttribute('data-view') === name);
    }
    window.scrollTo(0, 0);
    if (name === 'home') { loadHome(); }
    if (name === 'decks') { loadDecks(); }
    if (name === 'stats') { loadStats(); }
  }

  // 答案渲染见 render.js（window.renderAnswer）

  // ---------- 首页 ----------
  function loadHome() {
    api('/api/decks').then(function (d) {
      state.decks = d.decks || [];
      $('today-due').textContent = d.total_due;
      renderDeckList('home-decks', state.decks, false);
    }).catch(function () {});
    api('/api/stats').then(function (s) {
      state.stats = s;
      $('streak').innerHTML = '🔥 <b>' + s.streak + '</b> 天';
      $('goal-done').textContent = s.reviewed_today;
      $('goal-target').textContent = s.daily_goal;
      var pct = Math.min(100, Math.round(100 * s.reviewed_today / Math.max(1, s.daily_goal)));
      $('goal-fill').style.width = pct + '%';
    }).catch(function () {});
  }

  function renderDeckList(elId, decks, withActions) {
    var el = $(elId);
    if (!el) { return; }
    var html = '';
    for (var i = 0; i < decks.length; i++) {
      var d = decks[i];
      html += '<div class="deck-item">' +
        '<div class="deck-head">' +
          '<div class="deck-name" data-act="due" data-deck="' + esc(d.id) + '">' + esc(d.name) + '</div>' +
          '<div class="deck-badge">' + d.due + ' 待复习</div>' +
        '</div>' +
        '<div class="deck-sub">' + d.total + ' 张 · 已掌握 ' + d.mastered + ' · ' + esc(d.source || '') + '</div>' +
        (withActions
          ? '<div class="deck-actions">' +
              '<button class="btn" data-act="due" data-deck="' + esc(d.id) + '">复习到期（' + d.due + '）</button>' +
              '<button class="btn" data-act="all" data-deck="' + esc(d.id) + '">浏览全部</button>' +
            '</div>'
          : '') +
        '</div>';
    }
    el.innerHTML = html;
  }

  function loadDecks() {
    api('/api/decks').then(function (d) {
      state.decks = d.decks || [];
      var total = 0;
      for (var i = 0; i < state.decks.length; i++) { total += state.decks[i].total; }
      $('deck-total').textContent = total;
      renderDeckList('deck-list', state.decks, true);
    }).catch(function () {});
  }

  // ---------- 学习流 ----------
  function startSession(deck, mode) {
    state.deckId = deck;
    state.mode = mode;
    var url = '/api/cards?deck=' + encodeURIComponent(deck) + '&mode=' + mode + '&limit=60';
    api(url).then(function (r) {
      state.session = r.cards || [];
      state.idx = 0;
      state.revealed = false;
      showView('study');
      renderCard();
    }).catch(function (e) {
      alert('加载卡片失败：' + e.message);
    });
  }

  function renderCard() {
    var box = $('card-box');
    if (state.idx >= state.session.length) {
      box.innerHTML = '<div class="done"><h2>这一组完成了 🎉</h2>' +
        '<p>今日已复习 ' + ((state.stats && state.stats.reviewed_today) || 0) + ' 张。<br>' +
        '忘记的卡片 10 分钟后会再次出现，模糊的明天再见。</p></div>';
      $('btn-reveal').classList.add('hidden');
      $('answer-wrap').classList.add('hidden');
      $('study-count').textContent = state.session.length + ' / ' + state.session.length;
      $('study-progress').style.width = '100%';
      loadHome();
      return;
    }
    var c = state.session[state.idx];
    state.revealed = false;
    $('study-count').textContent = (state.idx + 1) + ' / ' + state.session.length;
    $('study-progress').style.width =
      Math.round(100 * state.idx / Math.max(1, state.session.length)) + '%';

    var meta = '';
    meta += '<span class="chip tag">' + esc(c.tag || '') + '</span>';
    meta += '<span class="chip">' + esc(c.deck_name || '') + '</span>';
    if (c.level) { meta += '<span class="chip">' + esc(c.level) + '</span>'; }
    if (c.box) { meta += '<span class="chip">第 ' + c.box + ' 盒</span>'; }
    $('card-meta').innerHTML = meta;
    $('card-prompt').textContent = c.prompt;
    $('card-hint').textContent = '先自己回答，再点开对照';
    $('card-answer').innerHTML = window.renderAnswer(c.answer);
    $('answer-wrap').classList.add('hidden');
    $('btn-reveal').classList.remove('hidden');
  }

  function reveal() {
    state.revealed = true;
    $('answer-wrap').classList.remove('hidden');
    $('btn-reveal').classList.add('hidden');
    var el = $('answer-wrap');
    if (el && el.scrollIntoView) { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
  }

  function rate(rating) {
    if (!state.revealed || state.idx >= state.session.length) { return; }
    var c = state.session[state.idx];
    post('/api/review', { card_id: c.id, deck_id: c.deck, rating: rating })
      .then(function () {
        state.idx += 1;
        state.revealed = false;
        renderCard();
        api('/api/stats').then(function (s) { state.stats = s; }).catch(function () {});
      })
      .catch(function (e) { alert('保存失败：' + e.message); });
  }

  // ---------- 统计 ----------
  function loadStats() {
    api('/api/stats').then(function (s) {
      state.stats = s;
      $('st-reviewed').textContent = s.reviewed_today;
      $('st-due').textContent = s.today_due;
      $('st-streak').textContent = s.streak;
      $('st-total').textContent = s.total_reviews;
      $('goal-input').value = s.daily_goal;
      $('streak').innerHTML = '🔥 <b>' + s.streak + '</b> 天';

      var labels = { '0': '未开始', '1': '刚学过', '2': '学习中', '3': '熟悉', '4': '熟练', '5': '已掌握' };
      var max = 1;
      for (var k in s.boxes) { if (s.boxes[k] > max) { max = s.boxes[k]; } }
      var bars = '';
      for (var i = 5; i >= 0; i--) {
        var key = String(i);
        var n = s.boxes[key] || 0;
        bars += '<div class="box-row">' +
          '<div class="lab">' + labels[key] + '</div>' +
          '<div class="track"><div class="fill" style="width:' + Math.round(100 * n / max) + '%"></div></div>' +
          '<div class="num">' + n + '</div></div>';
      }
      $('box-bars').innerHTML = bars;

      var dh = '';
      for (var j = 0; j < s.decks.length; j++) {
        var d = s.decks[j];
        dh += '<div class="stat-deck"><div>' + esc(d.name) +
          '</div><div><span class="muted">' + d.mastered + ' / ' + d.total + ' 掌握 · ' + d.due + ' 待复习</span></div></div>';
      }
      $('stat-decks').innerHTML = dh;
    }).catch(function () {});
  }

  // ---------- 事件 ----------
  document.addEventListener('click', function (e) {
    var el = e.target;
    while (el && el !== document.body) {
      var act = el.getAttribute && el.getAttribute('data-act');
      if (act) {
        var deck = el.getAttribute('data-deck') || 'all';
        if (act === 'due') { startSession(deck, 'due'); }
        if (act === 'all') { startSession(deck, 'all'); }
        return;
      }
      var tab = el.getAttribute && el.getAttribute('data-view');
      if (tab) { showView(tab); return; }
      var rating = el.getAttribute && el.getAttribute('data-rating');
      if (rating) { rate(rating); return; }
      el = el.parentNode;
    }
  });

  $('btn-start').addEventListener('click', function () { startSession('all', 'due'); });
  $('btn-reveal').addEventListener('click', reveal);
  $('btn-back').addEventListener('click', function () { showView('home'); });
  $('btn-save-goal').addEventListener('click', function () {
    var v = parseInt($('goal-input').value, 10) || 20;
    post('/api/settings', { daily_goal: v }).then(function () { loadStats(); });
  });

  document.addEventListener('keydown', function (e) {
    if (!$('view-study').classList.contains('active')) { return; }
    if (e.code === 'Space' || e.key === ' ') {
      e.preventDefault();
      if (!state.revealed) { reveal(); }
      return;
    }
    if (!state.revealed) { return; }
    if (e.key === '1') { rate('forgot'); }
    if (e.key === '2') { rate('vague'); }
    if (e.key === '3') { rate('known'); }
  });

  // ---------- 启动 ----------
  showView('home');
  loadDecks();
  loadStats();
})();