(function (global) {
  'use strict';

  var BT = String.fromCharCode(96);
  var FENCE_TICK = BT + BT + BT;
  var FENCE_TILDE = '~~~';
  var RE_INLINE_CODE = new RegExp(BT + '([^' + BT + '\\n]+)' + BT, 'g');

  var LABEL_HEAD = /要点$|^追问|^红线|^参考答案|^结论|^补充/;

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function inlineFmt(s) {
    var t = esc(s);
    t = t.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
    t = t.replace(RE_INLINE_CODE, '<code>$1</code>');
    return t;
  }

  function renderAnswer(md) {
    var lines = String(md || '').split('\n');
    var out = [];
    var i = 0;
    var n = lines.length;

    var listBuf = [];
    var listType = null;
    var listStart = 1;
    var paraBuf = [];

    function flushList() {
      if (!listBuf.length) { listType = null; return; }
      var tag = listType === 'ol' ? 'ol' : 'ul';
      var attr = (tag === 'ol' && listStart !== 1) ? ' start="' + listStart + '"' : '';
      out.push('<' + tag + attr + '><li>' + listBuf.join('</li><li>') + '</li></' + tag + '>');
      listBuf = [];
      listType = null;
      listStart = 1;
    }

    function flushPara() {
      if (!paraBuf.length) { return; }
      out.push('<p>' + paraBuf.join('<br>') + '</p>');
      paraBuf = [];
    }

    function flushAll() { flushList(); flushPara(); }

    while (i < n) {
      var raw = lines[i];
      var t = raw.trim();

      // 代码块
      if (t.indexOf(FENCE_TICK) === 0 || t.indexOf(FENCE_TILDE) === 0) {
        flushAll();
        var fence = t.indexOf(FENCE_TILDE) === 0 ? FENCE_TILDE : FENCE_TICK;
        var buf = [];
        i++;
        while (i < n && lines[i].trim().indexOf(fence) !== 0) { buf.push(lines[i]); i++; }
        i++;
        out.push('<pre class="code"><code>' + esc(buf.join('\n')) + '</code></pre>');
        continue;
      }

      if (t === '') { flushAll(); i++; continue; }

      // 分隔线
      if (/^---+$/.test(t)) { flushAll(); out.push('<hr class="sep">'); i++; continue; }

      // 引用
      if (t.charAt(0) === '>') {
        flushAll();
        out.push('<blockquote>' + inlineFmt(t.replace(/^>\s?/, '')) + '</blockquote>');
        i++;
        continue;
      }

      // 小标题：**要点** / **追问**：xxx / **A 要点**
      var mh = t.match(/^\*\*([^*]{1,16})\*\*[：:]?\s*([\s\S]*)$/);
      if (mh) {
        var label = mh[1].trim();
        var rest = mh[2] || '';
        if (LABEL_HEAD.test(label) || rest === '' || rest.charAt(0) === ':') {
          flushAll();
          var text = label.replace(/^A\s*/, '');
          var cls = 'ans-h';
          if (/追问/.test(text)) { cls += ' warn'; }
          if (/红线|注意|风险/.test(text)) { cls += ' danger'; }
          out.push('<div class="' + cls + '">' + esc(text) + '</div>');
          if (rest && rest.replace(/[：:]/g, '').trim() !== '') {
            out.push('<p>' + inlineFmt(rest.replace(/^[：:]\s*/, '')) + '</p>');
          }
          i++;
          continue;
        }
      }

      // 有序列表
      var mo = t.match(/^(\d+)\s*[.、)]\s*([\s\S]+)$/);
      if (mo) {
        flushPara();
        if (listType !== 'ol') { flushList(); listType = 'ol'; listStart = parseInt(mo[1], 10) || 1; }
        listBuf.push(inlineFmt(mo[2]));
        i++;
        continue;
      }

      // 无序列表
      var mu = t.match(/^[-*•]\s+([\s\S]+)$/);
      if (mu) {
        flushPara();
        if (listType !== 'ul') { flushList(); listType = 'ul'; }
        listBuf.push(inlineFmt(mu[1]));
        i++;
        continue;
      }

      // 普通段落（连续行合并为一段）
      paraBuf.push(inlineFmt(t));
      i++;
    }

    flushAll();
    return '<div class="ans">' + out.join('\n') + '</div>';
  }

  global.renderAnswer = renderAnswer;
  if (typeof module !== 'undefined' && module.exports) { module.exports = renderAnswer; }
})(typeof window !== 'undefined' ? window : globalThis);
