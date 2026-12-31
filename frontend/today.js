'use strict';

// 分区标题、空位和完成摘要不带 .card，原手势只处理真实待办。
function bindToday({choose, remove, tomorrow}) {
  const $ = s => document.querySelector(s);
  const picker = $('#focus-picker'), query = $('#focus-query'), options = $('#focus-options');
  let candidates = [];
  const ordinal = ['一','二','三'];
  function node(tag, cls, text) {
    const el = document.createElement(tag);
    el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function svg(id) {
    const icon = node('i','day-icon');
    icon.innerHTML = '<svg aria-hidden="true"><use href="#' + id + '"/></svg>';
    return icon;
  }
  function clock() {
    const now = new Date(), h = now.getHours();
    $('#greeting').textContent = h < 5 ? '夜深了' : h < 12 ? '早上好' : h < 14 ? '中午好' : h < 18 ? '下午好' : '晚上好';
    $('#day-date').textContent = (now.getMonth()+1)+'月'+now.getDate()+'日  星期'+'日一二三四五六'[now.getDay()];
    return [now.getFullYear(),now.getMonth()+1,now.getDate()].map(n=>String(n).padStart(2,'0')).join('-');
  }
  function filter() {
    const q = query.value.trim().toLowerCase();
    const rows = candidates.filter(r => [r.content,r.note,r.category].some(s => s.toLowerCase().includes(q)));
    options.replaceChildren();
    for (const row of rows) {
      const button = node('button','candidate');
      const icon = node('i','choice-icon');
      icon.dataset.theme = row.theme;
      icon.innerHTML = Icons.draw(row.icon || row.category_icon);
      const body = node('span','choice-copy');
      body.append(node('strong','',row.content),node('small','',row.category +
        (row.due_date ? '  ·  '+row.due_date+' 截止' : '')));
      button.append(icon,body,svg('plus'));
      button.onclick = () => { picker.close(); choose(row.id); };
      options.append(button);
    }
    if (!rows.length) options.append(node('p','choice-empty', q ? '没有匹配的备忘' : '暂无可选事项，先去备忘记一笔吧。'));
    options.scrollTop = 0;
  }
  query.oninput = e => { if (!e.isComposing) filter(); };
  query.oncompositionend = filter;
  $('#close-focus').onclick = () => picker.close();
  function open(rows,n) {
    candidates = rows;
    query.value = '';
    $('#focus-guide').textContent = '今天已选 '+n+' 件，还可以选 '+(3-n)+' 件';
    filter();
    picker.showModal();
    query.focus();
  }
  function finished(row, category) {
    const li = node('li','focus-finished');
    const title = node('span','finished-title',row.content);
    title.title = row.content;
    const button = node('button','remove-finished','移出');
    button.title = '移出今日专注';
    button.setAttribute('aria-label','移出今日专注 · '+row.content);
    button.onclick = () => remove(row.id);
    li.append(svg('check'),title,node('small','',category),button);
    return li;
  }
  function layout(view, card, expanded, pick) {
    clock();
    const {groups,completed,count} = view, size = groups.focus.length;
    $('#day-total').textContent = count ? '今日待办 '+ count +' 件' : '今日待办 0 件';
    const names = new Map(view.categories.map(c=>[c.id,c.name]));
    const head = node('li','focus-head');
    const pips = node('span','focus-pips');
    pips.setAttribute('aria-hidden','true');
    for (let i=0;i<3;i++) pips.append(node('i', i<completed ? 'filled' : i<size ? 'chosen' : ''));
    const progress = node('span','focus-progress',size ? '已完成 '+completed+'/'+size : '可选 3 件');
    progress.setAttribute('role','status');
    head.append(node('h3','','今日专注'),pips,progress);
    const nodes = [head];
    for (const r of groups.focus) {
      const el = r.status === 'done' ? finished(r,names.get(r.category_id)) : card(r);
      el.classList.add('priority');
      nodes.push(el);
    }
    if (size && size === completed) {
      const praise = node('li','praise',size === 3 ? '三件都完成了，给自己留点休息时间。' : '今天选的事都完成了。');
      praise.prepend(svg('check'));
      praise.setAttribute('role','status');
      nodes.push(praise);
    }
    if (size < 3) {
      const slot = node('li','focus-slot');
      const button = node('button','choose-focus','选择第'+ordinal[size]+'件事');
      button.prepend(svg('plus'));
      button.onclick = () => pick(size);
      slot.append(button);
      nodes.push(slot);
    }
    for (const [key,label] of [['due','今天截止'],['overdue','需要关注'],['tomorrow','明天']]) {
      const rows = groups[key];
      if (!rows.length) continue;
      const header = node('li','day-group '+key);
      const title = node(key === 'tomorrow' ? 'button' : 'h3','',label);
      title.append(node('small','',String(rows.length)));
      header.append(title);
      nodes.push(header);
      if (key === 'tomorrow') {
        title.setAttribute('aria-expanded',String(expanded));
        title.append(svg('down'));
        title.onclick = tomorrow;
        if (!expanded) continue;
      }
      nodes.push(...rows.map(card));
    }
    return nodes;
  }
  return {layout, clock, open, picker};
}
