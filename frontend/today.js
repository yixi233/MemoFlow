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
  function deadline(day) {
    const delta = (Date.parse(day)-Date.parse(Repeat.iso(new Date())))/86400000;
    return delta<0 ? '逾期 '+(-delta)+' 天' : !delta ? '今天' : delta===1 ? '明天' : Repeat.short(day);
  }
  function highlight(el,text,q) {
    const i=q ? text.toLowerCase().indexOf(q) : -1;
    if (i<0) { el.textContent=text; return; }
    el.append(text.slice(0,i),node('mark','',text.slice(i,i+q.length)),text.slice(i+q.length));
  }
  function suggestions(rows) {
    const box=node('li','recommendations');
    box.append(node('h3','','推荐专注'));
    for (const item of rows) {
      const line=node('div','suggestion');
      const title=node('span','suggestion-title',item.content);
      title.title=item.content;
      const add=node('button','add-suggestion','加入');
      add.prepend(svg('plus'));
      add.onclick=()=>choose(item.id);
      line.append(title,Repeat.badge(item),node('small','',deadline(item.due_date)),add);
      box.append(line);
    }
    return box;
  }
  function filter() {
    const q = query.value.trim().toLowerCase();
    const rows = candidates.filter(r => [r.content,r.note,r.category].some(s => s.toLowerCase().includes(q)));
    options.replaceChildren();
    const grouped = rows.some(r=>r.recommended);
    let group;
    for (const row of rows) {
      if (grouped && group!==row.recommended) {
        group=row.recommended;
        options.append(node('h3','choice-heading',group?'推荐专注':'其他未完成'));
      }
      const button = node('button','candidate');
      const icon = node('i','choice-icon');
      icon.dataset.theme = row.theme;
      icon.innerHTML = Icons.draw(row.icon || row.category_icon);
      const body = node('span','choice-copy');
      const heading=node('strong',''), info=node('small','');
      highlight(heading,row.content,q);
      highlight(info,row.category,q);
      if (row.repeat_label) info.append(Repeat.badge(row));
      if (row.due_date) info.append(' · '+(row.repeat_label ? deadline(row.due_date) : row.due_date)+' 截止');
      body.append(heading,info);
      if (q && row.note.toLowerCase().includes(q)) {
        const note=node('small','choice-note');
        const i=row.note.toLowerCase().indexOf(q);
        highlight(note,row.note.slice(Math.max(0,i-8),i+q.length+14),q);
        body.append(note);
      }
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
    li.append(svg('check'),title);
    if (row.repeat_label) li.append(Repeat.badge(row));
    li.append(node('small','',category),button);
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
      const el = r.focus_done ? finished(r,names.get(r.category_id)) : card(r);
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
      if (view.recommendations?.length) nodes.push(suggestions(view.recommendations));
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
