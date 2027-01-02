'use strict';

// 辅助视图独立于可拖动卡片列表，所有用户文字用 textContent 或文本节点渲染。
function bindLibrary({api, change, busy, closePanel, resetGestures, confirm, message, report,
                      invalidate, refresh, locate, afterImport}) {
  const $ = s => document.querySelector(s);
  const panel = $('#library'), box = $('#query'), results = $('#matches');
  const count = $('#result-count'), clear = $('#empty-trash');
  let page = '', serial = 0, timer, composing = false, trash = [];

  function node(tag, cls, value) {
    const el = document.createElement(tag);
    el.className = cls;
    if (value !== undefined) el.textContent = value;
    return el;
  }
  function symbol(id) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    const use = document.createElementNS(el.namespaceURI, 'use');
    use.setAttribute('href','#' + id);
    el.setAttribute('aria-hidden','true');
    el.append(use);
    return el;
  }
  function empty(icon, title, hint) {
    const div = node('div','library-empty');
    div.append(symbol(icon), node('strong','',title), hint);
    results.replaceChildren(div);
  }
  function cancelQuery() {
    serial++;
    clearTimeout(timer);
  }
  function show(next) {
    $('#toast').hidden = true;
    cancelQuery();
    resetGestures();
    closePanel();
    const search = next === 'search';
    page = next;
    panel.dataset.page = page;
    $('#library-heading').textContent = search ? '搜索备忘' : '最近删除';
    $('#find-box').hidden = !search;
    clear.hidden = true;
    results.replaceChildren();
    count.textContent = '';
    $('#app').classList.add('browsing');
    panel.hidden = false;
    results.scrollTop = 0;
  }
  function leave() {
    $('#toast').hidden = true;
    cancelQuery();
    composing = false;
    box.value = '';
    trash = [];
    page = '';
    panel.hidden = true;
    $('#app').classList.remove('browsing');
    results.replaceChildren();
  }
  function head(row) {
    const info = node('span','result-head');
    const tag = node('span','origin-tag');
    tag.dataset.theme = row.theme || 'slate';
    tag.innerHTML = Icons.draw(row.category_icon || 'clock');
    tag.append(node('span','',row.category));
    info.append(tag);
    return info;
  }
  function highlight(target, text, start, query, crop) {
    if (!start) {
      target.textContent = text;
      return;
    }
    // SQLite instr 按 Unicode 码点编号，避免 emoji 导致高亮错位。
    const chars = Array.from(text), i = start - 1, end = i + Array.from(query).length;
    crop = crop && chars.length > 48;
    const left = crop ? Math.max(0, i - 12) : 0;
    const right = crop ? Math.min(chars.length, end + 32) : chars.length;
    target.append((left ? '…' : '') + chars.slice(left,i).join(''),
                  node('mark','',chars.slice(i,end).join('')),
                  chars.slice(end,right).join('') + (right < chars.length ? '…' : ''));
  }
  function hit(row, query) {
    const button = node('button','result');
    button.dataset.id = row.id;
    const info = head(row), done = row.status === 'done';
    const state = node('span','result-state' + (done ? ' done' : ''),done ? '已完成' : '未完成');
    if (done) state.prepend(symbol('check'));
    info.append(state);
    const title = node('span','result-title');
    highlight(title,row.content,row.title_hit,query,false);
    button.append(info,title);
    if (row.note_hit) {
      const note = node('span','excerpt'), excerpt = node('span','');
      highlight(excerpt,row.note,row.note_hit,query,true);
      note.append(symbol('note'),excerpt);
      button.append(note);
    }
    button.onclick = () => change(async () => {
      leave();
      await locate(row);
    });
    return button;
  }
  function requestSearch() {
    cancelQuery();
    const q = box.value.trim(), ticket = serial;
    $('#clear-query').hidden = !box.value;
    results.scrollTop = 0;
    if (!q) {
      count.textContent = '全部分类 · 包含已完成';
      empty('lens','想找哪条备忘？','输入标题或备注里的关键词');
      return;
    }
    count.textContent = '正在查找…';
    results.replaceChildren();
    timer = setTimeout(async () => {
      try {
        const rows = await api().search(q);
        if (ticket !== serial || page !== 'search') return;
        count.textContent = '全部分类 · ' + rows.length + ' 条结果';
        if (!rows.length) empty('lens','没有找到相关备忘','试试其他关键词，或查看最近删除');
        else results.replaceChildren(...rows.map(r => hit(r,q)));
      } catch (err) {
        if (ticket === serial) { count.textContent = '搜索失败'; report(err); }
      }
    }, 120);
  }
  function search() {
    if (busy()) return;
    if (page === 'search') { closePanel(); box.focus(); box.select(); return; }
    document.activeElement?.blur();
    change(async () => {
      show('search');
      box.focus();
      requestSearch();
    });
  }
  $('#search-open').onclick = search;
  $('#clear-query').onclick = () => { box.value = ''; requestSearch(); box.focus(); };
  box.addEventListener('compositionstart', () => { composing = true; cancelQuery(); });
  box.addEventListener('compositionend', () => { composing = false; if (page === 'search') requestSearch(); });
  box.oninput = e => { if (!composing && !e.isComposing) requestSearch(); };
  box.onkeydown = e => {
    if (composing || e.isComposing || e.keyCode === 229) { e.stopPropagation(); return; }
    if (e.key === 'Enter' && !e.repeat) results.querySelector('button.result')?.click();
  };
  $('#library-back').onclick = () => { if (!busy()) leave(); };

  const date = new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',
    hour:'2-digit',minute:'2-digit',hour12:false});
  function trashRow(row) {
    const card = node('article','result');
    card.dataset.id = row.id;
    const info = head(row);
    const stamp = node('time','',date.format(new Date(row.deleted_at)));
    stamp.dateTime = row.deleted_at;
    info.append(stamp);
    card.append(info,node('strong','result-title',row.content));
    if (row.steps?.length) {
      const detail = node('details','trash-note');
      const count = row.steps.filter(step=>step.done).length;
      detail.append(node('summary','', '查看步骤 · ' + count + '/' + row.steps.length));
      for (const entry of row.steps) {
        const line = node('p','trash-step', entry.text);
        line.prepend(node('span','',entry.done ? '☑ ' : '☐ '));
        detail.append(line);
      }
      card.append(detail);
    }
    if (row.note.trim()) {
      const details = node('details','trash-note'), summary = node('summary','','查看备注');
      summary.prepend(symbol('note'));
      details.ontoggle = () => { summary.lastChild.textContent = details.open ? '收起备注' : '查看备注'; };
      details.append(summary,node('p','',row.note));
      card.append(details);
    }
    const actions = node('div','trash-tools');
    const purge = node('button','purge','彻底删除'), recover = node('button','recover','恢复');
    recover.prepend(symbol('undo-icon'));
    purge.onclick = () => modifyTrash('purge',row);
    recover.onclick = () => modifyTrash('restore',row);
    actions.append(purge,recover);
    card.append(actions);
    return card;
  }
  async function renderTrash() {
    const rows = await api().list_trash();
    if (page !== 'trash') return;
    trash = rows;
    clear.hidden = !rows.length;
    count.textContent = rows.length + ' 条记录 · 按删除时间排列';
    if (rows.length) results.replaceChildren(...rows.map(trashRow));
    else empty('bin','回收站是空的','删除的备忘会保留在这里，直到你手动清理');
  }
  $('#trash-open').onclick = () => {
    closePanel();
    change(async () => { show('trash'); await renderTrash(); });
  };
  clear.onclick = () => modifyTrash('empty');
  function modifyTrash(action,row) {
    change(async () => {
      let affected;
      if (action === 'restore') {
        affected = await api().restore_trash(row.id);
      } else {
        const all = action === 'empty';
        const name = all ? '清空回收站' : '彻底删除';
        const detail = all ? '将永久删除回收站中的全部 ' + trash.length + ' 条备忘及备注。'
                           : '将永久删除「' + row.content + '」及其备注。';
        if (!await confirm(name + '？',detail + '此操作无法撤回。',name)) return;
        affected = all ? await api().empty_trash() : await api().purge_item(row.id);
      }
      invalidate(affected);
      if (action === 'restore') await refresh();
      await renderTrash();
      message(action === 'restore' ? '已恢复至「' + row.category + '」' :
              action === 'empty' ? '回收站已清空' : '已彻底删除');
    });
  }
  async function finishReplacement(text, filename) {
    leave();
    await afterImport();
    message(text + (filename ? '，原数据库已备份' : ''));
    if (filename) $('#toast').title = filename;
  }
  $('#import-open').onclick = () => {
    closePanel();
    change(async () => {
      const plan = await api().prepare_import();
      if (!plan) return;
      const ok = await confirm('从备份恢复？',
        '导入将用备份快照替换当前本地数据，系统会先自动备份当前数据库。备份失败时将取消恢复。',
        '备份并恢复',{...plan,directAction:'直接恢复',
          warning:'将用 JSON 快照替换当前全部分类和备忘。本次不生成本地备份，操作完成后无法撤回。'});
      if (!ok) { await api().cancel_import(plan.token); return; }
      const filename = await api().confirm_import(plan.token,ok.backup);
      await finishReplacement('已恢复 ' + plan.items + ' 条备忘',filename);
    });
  };
  $('#reset-open').onclick = () => {
    closePanel();
    change(async () => {
      const plan = await api().prepare_reset();
      const ok = await confirm('初始化数据库？',
        '将清空全部分类、备忘、步骤与回收站，并恢复为初始 4 个分类和 3 张新手引导卡。系统会先自动备份当前数据库，备份失败时将取消操作。外观与桌面设置保持不变。',
        '备份并初始化',{...plan,name:'当前本地数据',danger:true,directAction:'直接初始化',
          warning:'将清空全部分类、备忘、步骤与回收站，恢复为初始 4 个分类和 3 张新手引导卡。本次不生成本地备份，操作完成后无法撤回。外观与桌面设置保持不变。'});
      if (!ok) return api().cancel_reset(plan.token);
      const filename = await api().confirm_reset(plan.token,ok.backup);
      await finishReplacement('数据库已初始化',filename);
    });
  };
  return {search,leave,active:()=>!!page};
}
