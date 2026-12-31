'use strict';

// 每次用完整草稿计算；不改输入框，不跨桥。now 可注入以复现跨年、闰日和周界。
const Natural = (() => {
  const near = {今天:0, 明天:1, 后天:2, 大后天:3};
  const digits = '一二三四五六七';
  const weekdays = '一二三四五六日天';
  const pad = n => String(n).padStart(2,'0');
  // 数字段限定长度和左边界。粘贴长串数字时不逐位回溯，也不截取有效尾数。
  const tokens = /#\S+|(大后天|今天|明天|(?:(?<![\d.+\-年])\d{1,3}|(?<![零〇一二三四五六七八九十百千万两])[一二三四五六七])\s*天后|后天|(?<![上下每])(?:本|这|下)?(?:周|星期)[一二三四五六日天]|(?<![\d.+\-年])\d{1,2}月\d{1,2}[日号])(?:之前|截止|前(?!往|进|台|端|景|排|面))?/g;

  function resolve(word, now) {
    const year = now.getFullYear(), month = now.getMonth(), day = now.getDate();
    const date = new Date(year,month,day,12);
    const explicit = word.match(/^(\d+)月(\d+)[日号]$/);
    if (explicit) {
      const m = Number(explicit[1])-1, d = Number(explicit[2]);
      if (m < 0 || m > 11 || d < 1 || d > 31) return;
      const y = year + Number(m < month || (m === month && d < day));
      date.setFullYear(y,m,d);
      if (date.getMonth() !== m || date.getDate() !== d) return;
    } else {
      let offset = near[word];
      if (offset === undefined && word.endsWith('天后')) {
        const n = word.slice(0,-2).trim();
        offset = /^\d+$/.test(n) ? Number(n) : digits.indexOf(n)+1;
        if (offset < 1 || offset > 365) return;
      } else if (offset === undefined) {
        const weekday = Math.min(6,weekdays.indexOf(word.at(-1)));
        offset = weekday - (date.getDay()+6)%7;
        if (word.startsWith('下') || (offset < 0 && !/^[本这]/.test(word))) offset += 7;
      }
      date.setDate(day + offset);
    }
    const iso = [date.getFullYear(),pad(date.getMonth()+1),pad(date.getDate())].join('-');
    const short = (date.getMonth()+1)+'月'+date.getDate()+'日';
    const label = explicit ? short : word.replace(/\s/g,'');
    return {iso, label:label+'截止', preview:explicit ? date.getFullYear()+'年'+short+'截止' : label+'截止 · '+short};
  }

  // 分类允许内部空格。多个匹配取句首优先，同一位置取最长的现有名称。
  const fold = text => text.replace(/[A-Z]/g,c=>c.toLowerCase());
  function tag(text, categories) {
    if (!text.includes('#')) return;
    const lower = fold(text);
    let best;
    for (const category of categories) {
      const key = '#'+fold(category.name);
      const start = lower.startsWith(key) && (!lower[key.length] || /\s/.test(lower[key.length]));
      const end = lower.length-key.length;
      if (!start && !(lower.endsWith(key) && /\s/.test(lower[end-1]))) continue;
      if (best && (best.start && !start || best.start === start && best.length >= key.length)) continue;
      best = {category,start,length:key.length};
    }
    if (!best) return;
    const body = best.start ? text.slice(best.length).trimStart() : text.slice(0,-best.length).trimEnd();
    const prefix = best.start ? text.slice(0,text.length-body.length) : '';
    const suffix = best.start ? '' : text.slice(body.length);
    return {category:best.category,body,prefix,suffix};
  }

  function parse(raw, categories, ignored = {}, now = new Date()) {
    const text = raw.trim(), match = tag(text,categories);
    const category = ignored.category ? null : match?.category ?? null;
    let body = match?.body ?? text, due = null;
    if (!ignored.date) {
      for (const token of body.matchAll(tokens)) {
        const [full,word] = token;
        if (!word) continue; // 未知 #标签 作为一个完整的文本片段保留
        due = resolve(word,now);
        if (!due) continue;
        const before = body.slice(0,token.index);
        const after = body.slice(token.index+full.length);
        if (!before || !after) {
          const rest = (before || after).trim();
          if (rest) body = rest;
        }
        break;
      }
    }
    // 取消分类只恢复原始标签，日期的识别和清理仍可独立生效。
    const title = match && !category ? match.prefix + body + match.suffix : body;
    return {category, due:due || null, title};
  }
  return {parse};
})();

function bindNatural(input, categories, paintIcon) {
  const bar = document.querySelector('#natural-preview');
  const category = bar.querySelector('[data-ignore=category]');
  const date = bar.querySelector('[data-ignore=date]');
  let ignored = {}, composing = false, draft, revision = 0;

  function show(button, label, theme) {
    button.hidden = !label;
    if (!label) return;
    const text = button.querySelector('span');
    if (text.textContent !== label) text.textContent = label;
    button.dataset.theme = theme;
    button.title = '本条忽略' + (button === date ? '日期' : '分类') + ' · ' + label;
    button.setAttribute('aria-label',button.title);
  }
  function refresh() {
    if (composing) return;
    if (!input.value.trim()) ignored = {};
    draft = Natural.parse(input.value,categories(),ignored);
    const {category:cat,due} = draft;
    show(category,cat && '分类：'+cat.name,cat?.theme);
    show(date,due?.preview,'iris');
    bar.hidden = !cat && !due;
    paintIcon(draft.title);
  }
  input.addEventListener('compositionstart',()=>{ composing = true; revision++; });
  input.addEventListener('compositionend',()=>{ composing = false; refresh(); });
  input.addEventListener('input',e=>{
    revision++;
    if (!e.isComposing) refresh();
  });
  bar.addEventListener('click',e=>{
    const button = e.target.closest('[data-ignore]');
    if (!button || composing) return;
    ignored[button.dataset.ignore] = true;
    refresh();
    input.focus({preventScroll:true});
  });
  return {
    refresh,
    title:()=>draft?.title || '',
    capture:()=>({text:input.value,ignored:{...ignored}}),
    fill({text,ignored:skip = {}}) {
      revision++;
      input.value = text;
      ignored = {...skip};
      refresh();
    },
    snapshot() {
      refresh(); // 包括窗口挂起期间跨过午夜的情形
      return {...draft,revision};
    },
    reset(saved) {
      if (!saved || saved.revision === revision) input.value = '';
      ignored = {};
      refresh();
    }
  };
}
