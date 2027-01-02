'use strict';

function bindRhythm(save) {
  const $ = (selector, root = document) => root.querySelector(selector);
  const dialog = $('#due-dialog'), field = $('#due-input'), presets = $('#due-presets');
  const pad = n => String(n).padStart(2, '0');
  const iso = d => [d.getFullYear(), pad(d.getMonth()+1), pad(d.getDate())].join('-');
  const short = day => Number(day.slice(5,7)) + '月' + Number(day.slice(8)) + '日';
  let target, base;

  const setupRepeat = Repeat.setup(choose);
  function choose(value,rule=null) {
    const card = target;
    dialog.close();
    if (card.isConnected && (rule || card.repeat || value !== (card.dataset.due || null))) save(card,value,rule);
  }
  $('#cancel-due').onclick = () => dialog.close();
  $('#clear-due').onclick = () => choose(null);
  $('#custom-due').onsubmit = e => {
    e.preventDefault();
    choose(field.value);
  };

  function shortcuts(now) {
    base = iso(now);
    presets.replaceChildren();
    for (const [label, offset] of [['今天',0], ['明天',1], ['3 天后',3], ['本周日',(7-now.getDay())%7]]) {
      const d = new Date(now);
      d.setDate(d.getDate()+offset);
      const day = iso(d), button = document.createElement('button');
      const caption = document.createElement('small');
      button.textContent = label;
      caption.textContent = short(day);
      button.append(caption);
      button.setAttribute('aria-pressed', String(day === target.dataset.due));
      button.onclick = () => choose(day);
      presets.append(button);
    }
  }

  function open(card) {
    target = card;
    $('#due-caption').textContent = $('.content',card).textContent;
    field.value = card.dataset.due;
    $('#clear-due').disabled = !field.value;
    shortcuts(new Date());
    setupRepeat(field.value || base,card.repeat);
    dialog.showModal();
  }

  function paint(card, history) {
    const day = card.dataset.due;
    const badge = $('.due-badge',card), edit = $('.due-button',card);
    const now = new Date(), today = iso(now);
    if (dialog.open && today !== base) shortcuts(now);
    badge.hidden = history || !day;
    $('time',card).hidden = !badge.hidden;
    if (history) return;
    edit.title = card.repeat ? Repeat.tooltip(Repeat.label(card.repeat),card.repeat.until)+' · '+day : day ? '修改截止日期 · ' + day : '设置截止日期';
    if (badge.hidden) return;
    // 仅用 UTC 零点作两个本地日历日的序号，避免夏令时跨日只有 23 小时。
    const n = (Date.parse(day) - Date.parse(today)) / 86400000;
    const text = n < 0 ? '已逾期 ' + (-n) + ' 天' : n === 0 ? '今天截止' :
      n === 1 ? '明天截止' : n <= 7 ? '剩 ' + n + ' 天' :
      day.slice(0,4) === today.slice(0,4) ? short(day) : day;
    badge.dataset.theme = n < 0 ? 'rose' : n === 0 ? 'amber' : n === 1 ? 'iris' : 'slate';
    badge.classList.toggle('near', n <= 1);
    badge.title = '截止日期 · ' + day;
    badge.innerHTML = Icons.draw('calendar');
    badge.append(text);
  }

  function overview(stats) {
    $('#today-count').textContent = stats.today;
    $('#week-count').textContent = stats.week;
  }
  return {open, paint, overview};
}
