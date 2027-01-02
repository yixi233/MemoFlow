'use strict';

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const app = $('#app'), list = $('#items'), feed = $('#feed');
  const chips = $('#category-list'), input = $('#quick-input');
  const manager = $('#categories-dialog'), nameField = $('#category-name');
  const confirmBox = $('#confirm-dialog'), toast = $('#toast');
  const clone = id => $(id).content.firstElementChild.cloneNode(true);
  const drafts = new Map();
  let api, categories = [], current, history = false, busy = false;
  let today = false, showTomorrow = false, dayKey, selected = new Set();
  const dayPanel = bindToday({
    choose: id => toggleFocus(id,true),
    remove: id => toggleFocus(id,false),
    tomorrow: () => change(async () => {
      showTomorrow = !showTomorrow;
      await render();
      $('.tomorrow button',list)?.focus({preventScroll:true});
    })
  });
  function toggleFocus(id,enabled) {
    change(async () => {
      await api.set_focus(id,enabled);
      await render();
      if (!today || !enabled) message(enabled ? '已加入今日专注' : '已移出今日专注');
      if (today && enabled) feed.scrollTop = 0;
    });
  }
  function pickFocus(n) {
    change(async () => {
      gestures.reset();
      dayPanel.open(await api.focus_candidates(),n);
    });
  }
  let toastTimer, saveTimer, pending = Promise.resolve();

  function message(text) {
    if (manager.open) {
      $('#category-error').hidden = false;
      $('#category-error').textContent = text;
      return;
    }
    clearTimeout(toastTimer);
    toast.title = text;
    toast.textContent = text;
    toast.hidden = false;
    toastTimer = setTimeout(() => { toast.hidden = true; }, 2600);
  }

  function report(error) {
    console.error(error);
    message(error.message || '操作失败，请重试');
  }

  // 写入按发生顺序执行。保存失败时保留草稿，阻止后续操作覆盖它。
  function enqueue(task) {
    const result = pending.then(task);
    pending = result.catch(report);
    return result;
  }

  const moveDialog = $('#move-dialog');
  $('#cancel-move').onclick = () => moveDialog.close();
  const flushTitles = bindTitles(list, (id, title) => api.save_title(id, title),
    () => enqueue(flush), message, updateDate);

  const checklist = bindSteps({
    list, feed, api:()=>api, enqueue, flush, updateDate, message,
    complete:card=>perform(card,'complete'), locked:()=>busy || !!popup || ordering.active(),
    guard:()=>desktop.guard()
  });

  async function flush() {
    await flushTitles();
    await checklist.flushEdits();
    clearTimeout(saveTimer);
    while (drafts.size) {
      const [id, note] = drafts.entries().next().value;
      const card = list.querySelector('[data-id="' + id + '"]');
      try {
        const saved = await api.save_note(id, note);
        if (card) card.dataset.updated = Date.parse(saved);
      } catch (error) {
        if (card) $('.editor', card).setAttribute('aria-invalid', 'true');
        throw new Error('备注未保存，请重试。' + error.message);
      }
      if (drafts.get(id) !== note) continue;
      drafts.delete(id);
      desktop.guard();
      if (card) {
        $('.editor', card).removeAttribute('aria-invalid');
        noteSummary(card, note);
        updateDate(card);
      }
    }
  }

  list.addEventListener('input', e => {
    if (!e.target.matches('.editor')) return;
    drafts.set(Number(e.target.closest('.card').dataset.id), e.target.value);
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => enqueue(flush), 500);
  });
  list.addEventListener('focusout', e => {
    if (e.target.matches('.editor') && drafts.size) enqueue(flush);
  });

  // 每次只允许一个改变列表的操作。备注回写不触发整个列表重绘。
  function change(task, card = null) {
    if (busy || !api) return;
    busy = true;
    desktop.guard();
    enqueue(async () => {
      try {
        await flush();
        await task();
      } catch (error) {
        if (card?.isConnected) gestures.settle(card);
        throw error;
      } finally {
        busy = false;
        desktop.guard();
      }
    });
  }

  function confirmDelete(title, detail, action = '删除', plan = null) {
    const ok = $('#confirm-dialog button[value="delete"]');
    const check = $('#backup-check'), description = $('#confirm-message');
    $('#backup-option').hidden = !plan;
    check.checked = true;
    function paintConfirmation() {
      const direct = !!plan && !check.checked;
      ok.textContent = direct ? plan.directAction : action;
      ok.className = !plan || plan.danger || direct ? 'danger' : 'primary';
      description.textContent = direct ? plan.warning : detail;
      description.classList.toggle('warning',direct);
    }
    check.onchange = plan ? paintConfirmation : null;
    paintConfirmation();
    $('#import-info').hidden = !plan;
    if (plan) {
      $('#import-info strong').textContent = plan.name;
      $('#import-info span').textContent = plan.categories + ' 个分类 · ' + plan.items +
        ' 条备忘（含最近删除 ' + plan.deleted + ' 条）';
    }
    $('#confirm-heading').textContent = title;
    return new Promise(resolve => {
      // 直接处理提交，避免 WebView2 在窗口隐藏时延迟派发 close。
      const form = $('form', confirmBox);
      function finish(accepted) {
        form.onsubmit = null;
        confirmBox.oncancel = null;
        confirmBox.close();
        check.onchange = null;
        resolve(accepted && plan ? {backup:check.checked} : accepted);
      }
      form.onsubmit = e => {
        e.preventDefault();
        finish(e.submitter?.value === 'delete');
      };
      confirmBox.oncancel = e => {
        e.preventDefault();
        finish(false);
      };
      confirmBox.showModal();
    });
  }

  function formatTime(value) {
    const date = new Date(value), now = new Date();
    const day = t => Date.UTC(t.getFullYear(), t.getMonth(), t.getDate());
    const days = (day(now) - day(date)) / 86400000;
    if (days === 0 || days === 1) {
      return (days ? '昨天 ' : '今天 ') + date.toLocaleTimeString('zh-CN', {
        hour: '2-digit', minute: '2-digit', hour12: false
      });
    }
    const year = date.getFullYear() === now.getFullYear() ? '' : date.getFullYear() + '年';
    return year + (date.getMonth() + 1) + '月' + date.getDate() + '日';
  }


  const rhythm = bindRhythm((card,value,rule) => change(async () => {
    await api.set_schedule(Number(card.dataset.id),value,rule);
    await render();
  },card));

  const ordering = bindOrder({
    list, feed, locked:()=>busy || today || history || !!popup || library.active(),
    save:(ids,focus) => change(async () => {
      try {
        await api.reorder_items(current,ids);
      } finally {
        await render();
        if (focus) $('#items [data-id="' + focus + '"] .grip')?.focus();
      }
    })
  });

  const gestures = bindGestures({
    list, ordering, busy:()=>busy, locked:()=>busy || history || !!popup || library.active() || ordering.active(), perform,
    collapse(card) {
      // 先让编辑器完成失焦校验，再按原有队列保存。写入失败时保留展开状态。
      const active = document.activeElement;
      if (card.contains(active) && active.matches('input,textarea')) active.blur();
      enqueue(async () => {
        await flush();
        if (card.isConnected && !card.querySelector('input:focus,textarea:focus')) {
          $('details', card).open = false;
        }
      });
    },
    save:()=>{ if (drafts.size || checklist.pending()) enqueue(flush); }
  });
  const themes = {iris:'鸢尾紫', blue:'晴空蓝', mint:'松石绿', rose:'玫瑰红', amber:'琥珀色', slate:'雾灰色'};
  const categoryFor = id => categories.find(c => c.id === id);
  let categoryIcon = 'tag', theme = 'iris';

  function renderCategories() {
    const custom = $('#custom-categories');
    chips.replaceChildren();
    custom.replaceChildren();
    for (const category of categories) {
      const button = document.createElement('button');
      button.className = 'chip' + (category.system_key === 'later' ? ' quiet' : '');
      button.classList.toggle('idea', category.system_key === 'idea');
      button.dataset.id = category.id;
      button.dataset.theme = category.theme;
      button.title = category.name + (category.count ? ' · 未完成 ' + category.count + ' 条' : '');
      button.setAttribute('aria-label', button.title);
      button.setAttribute('aria-pressed', String(category.id === current));
      const key = document.createElement('span');
      key.className = 'chip-key';
      key.innerHTML = Icons.draw(category.icon);
      if (category.count) {
        const count = document.createElement('b');
        count.textContent = category.count > 99 ? '99+' : category.count;
        key.append(count);
      }
      const label = document.createElement('span');
      label.textContent = category.name;
      button.append(key, label);
      chips.append(button);
      {
        const row = clone('#category-row');
        row.dataset.id = category.id;
        const badge = document.createElement('i');
        badge.dataset.theme = category.theme;
        badge.innerHTML = Icons.draw(category.icon);
        $(".category-grip",row).after(badge);
        $('span', row).textContent = category.name;
        $('.category-grip',row).setAttribute('aria-label','调整分类顺序 · '+category.name);
        if (category.system_key !== null) {
          $('.edit-category',row).remove();
          $('[data-action="delete-category"]',row).remove();
          const label = document.createElement('small');
          label.textContent = '内置';
          row.append(label);
        } else {
          $('.edit-category', row).setAttribute('aria-label', '编辑分类 ' + category.name);
          $('[data-action="delete-category"]', row).setAttribute('aria-label', '删除分类 ' + category.name);
        }
        custom.append(row);
      }
    }
    if (!history) $('[aria-pressed="true"]', chips)?.scrollIntoView({block:'nearest', inline:'nearest'});
  }

  function noteSummary(card, note) {
    const el = $('.has-note', card);
    el.hidden = !note.trim();
    $('span', el).textContent = note.trim().replace(/\s+/g, ' ').slice(0, 80);
    el.title = '包含备注';
  }

  function updateDate(card) {
    rhythm.paint(card,history);
    const time = $('time', card);
    time.textContent = formatTime(time.dateTime);
    const days = (Date.now() - Number(card.dataset.updated)) / 86400000;
    const stale = !history && categoryFor(Number(card.dataset.category))?.system_key !== 'later' && days > 7;
    card.classList.toggle('is-stale', stale);
    $('.stale', card).hidden = !stale;
    if (stale) $('.stale', card).textContent = '已搁置 ' + Math.floor(days) + ' 天';
  }

  function paintScene(card, icon) {
    const scene = $('.scene',card);
    card.dataset.icon = icon;
    scene.hidden = !icon;
    scene.title = Icons.label(icon) + ' · 修改图标';
    scene.setAttribute('aria-label',scene.title);
    scene.dataset.theme = Icons.shade(icon);
    scene.innerHTML = icon ? Icons.draw(icon) : '';
    const button = $('.change-icon',card);
    button.title = icon ? '修改场景图标' : '添加场景图标';
    button.setAttribute('aria-label',button.title);
    button.textContent = '图标';
  }

  function makeCard(item) {
    const card = clone('#item-template');
    card.dataset.id = item.id;
    card.dataset.category = item.category_id;
    const focused = selected.has(item.id);
    const focus = $('.focus-action',card);
    focus.textContent = focused ? '移出专注' : '加入专注';
    focus.title = focused ? '移出今日专注' : '加入今日专注';
    focus.setAttribute('aria-label',focus.title);
    focus.setAttribute('aria-pressed',String(focused));
    card.classList.toggle('has-focus',focused);
    if (today) {
      const origin = $('.origin',card);
      const source = categoryFor(item.category_id);
      origin.hidden = false;
      origin.textContent = origin.title = source.name;
      origin.dataset.theme = source.theme;
    }
    card.dataset.due = item.due_date || '';
    card.repeat = item.repeat;
    if (item.repeat) $('.due-badge',card).after(Repeat.badge(item));
    $('.due-button',card).innerHTML = Icons.draw('calendar') + (item.repeat ? '重复' : '截止日');
    card.dataset.updated = Date.parse(item.updated_at);
    $('.content', card).textContent = item.content;
    $('.title-input', card).value = item.content;
    $('.editor', card).readOnly = history;
    $('.editor', card).value = drafts.get(item.id) ?? item.note;
    noteSummary(card,item.note);
    paintScene(card,item.icon);
    const time = $('time', card);
    time.dateTime = history ? item.completed_at : item.created_at;
    time.textContent = formatTime(time.dateTime);
    time.title = (history ? '完成于 ' : '创建于 ') + new Date(time.dateTime).toLocaleString('zh-CN');
    if (history) {
      $('.scene', card).disabled = true;
      $('.scene', card).title = Icons.label(item.icon) || '';
      $('.scene', card).setAttribute('aria-label', $('.scene', card).title);
      $('.origin', card).hidden = false;
      $('.origin', card).textContent = categoryFor(item.category_id).name;
      $('.restore', card).hidden = false;
    } else {
      card.classList.toggle('is-pinned', item.is_pinned);
      $('.pinned', card).hidden = !item.is_pinned;
      $('[data-action="pin"] span', card).textContent = item.is_pinned ? '取消置顶' : '置顶';
    }
    checklist.attach(card,item,history);
    updateDate(card);
    return card;
  }

  async function render(category = current, done = history, reset = false, asToday = today && !done) {
    const view = await api.get_view(category ?? null, done, asToday);
    if (asToday !== today || dayKey !== view.day) showTomorrow = false;
    today = asToday;
    dayKey = view.day;
    selected = new Set(view.focus_ids);
    app.classList.toggle('today',today);
    $('#day-intro').hidden = !today;
    $('#memo-tab').setAttribute('aria-pressed',String(!today && !done));
    $('#today-tab').setAttribute('aria-pressed',String(today));
    const rows = view.items || [];
    categories = view.categories;
    natural.refresh();
    category = view.category;
    const expanded = new Set([...list.querySelectorAll('details[open]')].map(el => el.closest('li').dataset.id));
    const scroll = feed.scrollTop;
    closePanel();
    current = category;
    history = done;
    app.dataset.view = done ? 'done' : 'active';
    $('#view-title').textContent = done ? '已完成' : today ? '今天' : '我的备忘';
    $('#history-toggle').setAttribute('aria-pressed', String(done));
    $('#history-toggle span').textContent = done ? '返回' : '已完成';
    $('#history-toggle').title = done ? '返回备忘' : '已完成';
    $('#history-toggle use').setAttribute('href', done ? '#undo-icon' : '#history');
    $('#archive-caption').hidden = !done;
    if (done) rhythm.overview(view.stats);
    $('#gesture-hint').hidden = done || !rows.length || !!stack.length;
    $('#empty').hidden = today || !!rows.length;
    $('#empty h2').textContent = done ? '还没有完成记录' : '这里还是空的';
    $('#empty p').textContent = done ? '右滑完成的备忘会收在这里。' : '想到什么，就在上面记一笔。';
    renderCategories();
    gestures.reset();
    const build = row => {
      const card = makeCard(row);
      $('details', card).open = expanded.has(String(row.id));
      return card;
    };
    const children = today ? dayPanel.layout(view,build,showTomorrow,pickFocus) : rows.map(build);
    list.replaceChildren(...children);
    list.setAttribute('aria-label', today ? '今天的备忘' : done ? '已完成' : '备忘列表');
    feed.scrollTop = reset ? 0 : scroll;
  }

  // 中文输入法确认候选词的 Enter 不提交表单。
  function bindForm(form, field, submit, prepare = text => text) {
    let composing = false;
    field.addEventListener('compositionstart', () => { composing = true; });
    field.addEventListener('compositionend', () => { composing = false; });
    field.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !composing && !e.isComposing && e.keyCode !== 229) {
        e.preventDefault();
        if (!e.repeat) form.requestSubmit();
      }
    });
    form.addEventListener('submit', e => {
      e.preventDefault();
      const text = field.value.trim();
      if (!composing && !text && field === nameField) message('分类名称不能为空');
      if (composing || !text || busy) return;
      const value = prepare(text);
      if (value) change(() => submit(value));
    });
  }

  // 场景图标优先采用手动选择，其次是未被关闭的关键词推荐。
  const picker = $('#picker'), pick = $('#pick'), dataPanel = $('#data-panel');
  let popup = null, opener = null, editing = null, chosen = '', dismissed = false;
  function closePanel() {
    if (!popup) return;
    popup.hidden = true;
    opener?.setAttribute('aria-expanded','false');
    popup = opener = null;
  }
  function showPanel(panel, anchor) {
    const same = popup === panel && anchor === opener;
    closePanel();
    if (same || busy) return false;
    gestures.reset();
    popup = panel;
    opener = anchor;
    anchor.setAttribute('aria-expanded','true');
    panel.hidden = false;
    return true;
  }
  document.addEventListener('pointerdown', e=>{
    if (popup && !popup.contains(e.target) && !opener.contains(e.target)) closePanel();
  }, true);
  window.addEventListener('resize', closePanel);
  feed.addEventListener('scroll', () => { if (popup === picker && editing) closePanel(); });
  function iconButton(key) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.icon = key;
    button.innerHTML = Icons.draw(key);
    button.title = Icons.label(key);
    button.setAttribute('aria-label',button.title);
    return button;
  }
  for (const [group,...keys] of Icons.groups) {
    const row = document.createElement('div');
    row.className = 'choices';
    const label = document.createElement('span');
    label.textContent = group;
    row.append(label);
    for (const key of keys) {
      row.append(iconButton(key));
      $('#category-icons').append(iconButton(key));
    }
    $('#scenes').append(row);
  }
  function refreshPick(title) {
    const suggested = !chosen && !dismissed && Icons.suggest(title);
    const key = chosen || suggested;
    pick.classList.toggle('suggested', !!suggested);
    if (key) {
      pick.dataset.theme = Icons.shade(key);
      pick.innerHTML = Icons.draw(key);
      pick.title = (chosen ? '已选' : '推荐') + ' · ' + Icons.label(key) + '，点击选择';
    } else {
      delete pick.dataset.theme;
      pick.title = '选择场景图标（可选）';
      pick.innerHTML = Icons.draw('grid');
    }
    pick.setAttribute('aria-label',pick.title);
  }
  function showPicker(anchor, card = null) {
    if (!showPanel(picker,anchor)) return;
    editing = card;
    const key = card ? card.dataset.icon : chosen;
    for (const button of picker.querySelectorAll('[data-icon]')) {
      button.setAttribute('aria-pressed', String(key === button.dataset.icon));
      button.classList.toggle('recommended', !card && !chosen && !dismissed &&
        Icons.suggest(natural.title()) === button.dataset.icon);
    }
    const r = anchor.getBoundingClientRect();
    const h = picker.offsetHeight;
    const y = r.bottom + 9 + h < innerHeight ? r.bottom + 9 : r.top - h - 8;
    picker.style.top = Math.max(6,Math.min(y,innerHeight-h-6)) + 'px';
  }
  pick.onclick = () => showPicker(pick);
  let previousDraft = null;
  const natural = bindNatural(input,()=>categories,title=>{
    if (!input.value) dismissed = false;
    refreshPick(title);
  });
  natural.refresh();
  picker.onclick = e => {
    const button = e.target.closest('button');
    if (!button) return;
    const icon = button.dataset.icon || '';
    closePanel();
    const card = editing;
    if (card) {
      change(async () => {
        card.dataset.updated = Date.parse(await api.set_icon(Number(card.dataset.id),icon));
        paintScene(card,icon);
        updateDate(card);
      });
    } else {
      chosen = icon;
      dismissed = !icon;
      refreshPick(natural.title());
      input.focus();
    }
  };
  // 在等待草稿队列前固定本次的标题、分类、截止日和图标。
  bindForm($('#composer'), input, async draft => {
    const target = draft.category?.id ?? current;
    const cross = target !== current;
    await api.add_item(target,draft.title,draft.icon,draft.due?.iso ?? null,false,draft.repeat ?? null);
    chosen = '';
    dismissed = false;
    natural.reset(draft);
    if (!input.value) restoreDraft();
    await render(current,false,!cross);
    if (cross) message('已记入「'+draft.category.name+'」'+(draft.due ? ' · '+draft.due.label : ''));
    input.focus();
  }, () => {
    const draft = natural.snapshot();
    if (!draft.title) { input.focus(); return; }
    draft.icon = chosen || (dismissed ? '' : Icons.suggest(draft.title));
    return draft;
  });

  // 新分类使用独立选择状态，不改变草稿图标。
  for (const [key,label] of Object.entries(themes)) {
    const button = document.createElement('button');
    button.dataset.theme = key;
    button.setAttribute('aria-label',label);
    button.title = label;
    $('#themes').append(button);
  }
  function refreshChoices() {
    $('#category-icons').dataset.theme = theme;
    for (const b of manager.querySelectorAll('#themes button, #category-icons button')) {
      b.setAttribute('aria-pressed', String(b.dataset.theme === theme || b.dataset.icon === categoryIcon));
    }
  }
  $('#themes').onclick = e => {
    if (e.target.dataset.theme) theme = e.target.dataset.theme;
    refreshChoices();
  };
  $('#category-icons').onclick = e => {
    const b = e.target.closest('button');
    if (b) categoryIcon = b.dataset.icon;
    refreshChoices();
    nameField.focus();
  };
  $('#memo-tab').onclick = () => {
    if (today || history) change(()=>render(current,false,true,false));
  };
  $('#today-tab').onclick = () => {
    if (!today && current) change(()=>render(current,false,true,true));
  };
  $('#history-toggle').onclick = () => {
    if (current) change(() => render(current, !history, true, false));
  };
  let editingCategory = null;
  function categoryForm(cat = null) {
    editingCategory = cat?.id ?? null;
    $('#category-error').hidden = true;
    $('#categories-heading').textContent = cat ? '编辑分类' : '管理分类';
    $('#new-category button').textContent = cat ? '保存' : '添加';
    $('#cancel-edit').hidden = !cat;
    $('#custom-categories').hidden = $('#delete-hint').hidden = !!cat;
    nameField.value = cat?.name ?? '';
    categoryIcon = cat?.icon ?? 'star';
    theme = cat?.theme ?? 'iris';
    refreshChoices();
    manager.scrollTop = 0;
    nameField.focus();
  }
  $('#manage-categories').onclick = () => {
    if (!api || busy || !current) return;
    manager.showModal();
    categoryForm();
  };
  $('#cancel-edit').onclick = () => categoryForm();
  $('[data-action="cancel"]', manager).onclick = () => manager.close();
  nameField.addEventListener('input',()=>{ $('#category-error').hidden = true; });
  bindForm($('#new-category'), nameField, async name => {
    const id = editingCategory;
    if (id !== null) {
      await api.edit_category(id, name, categoryIcon, theme);
      await render(current, history);
    } else {
      const added = await api.add_category(name,categoryIcon,theme);
      await render(added, false, true);
    }
    manager.close();
    if (!history) input.focus();
  });
  $('#custom-categories').onclick = e => {
    const button = e.target.closest('button');
    if (!button || button.matches('.category-grip')) return;
    const id = Number(button.closest('li').dataset.id);
    const cat = categoryFor(id);
    if (button.matches('.edit-category')) return categoryForm(cat);
    if (!button.matches('[data-action=delete-category]') || cat.system_key !== null) return;
    const name = cat.name;
    change(async () => {
      if (!await confirmDelete('删除分类「' + name + '」？', '其中的备忘将移至「以后再说」，完成历史会保留。')) return;
      await api.delete_category(id);
      const later = categories.find(c => c.system_key === 'later').id;
      await render(current === id ? later : current, false, true);
      manager.close();
    });
  };

  bindCategoryOrder(manager,()=>busy,(ids,moved)=>{
    change(async()=>{
      await api.reorder_categories(ids);
      const scroll = manager.scrollTop;
      // 仅重绘分类，保留原卡片的展开状态和未提交的新增步骤。
      const byId = new Map(categories.map(c=>[c.id,c]));
      categories = ids.map((id,sort_order)=>({...byId.get(id),sort_order}));
      renderCategories();
      $('#category-error').hidden = true;
      if (manager.open) {
        manager.scrollTop = scroll;
        const grip = $('#custom-categories [data-id="'+moved+'"] .category-grip');
        grip.focus({preventScroll:true});
        grip.scrollIntoView({block:'nearest'});
      }
    });
  });

  let chipDrag = null;
  chips.addEventListener('wheel', e => {
    if (e.ctrlKey || e.deltaX || chips.scrollWidth <= chips.clientWidth) return;
    e.preventDefault();
    chips.scrollLeft += e.deltaY;
  }, {passive:false});
  chips.onpointerdown = e => {
    if (e.button === 0 && e.pointerType === 'mouse')
      chipDrag = {id:e.pointerId, x:e.clientX, start:chips.scrollLeft, moved:false};
  };
  chips.onpointermove = e => {
    if (chipDrag?.id !== e.pointerId || !(e.buttons & 1)) return;
    const dx = e.clientX - chipDrag.x;
    if (!chipDrag.moved && Math.abs(dx) < 6) return;
    chipDrag.moved = true;
    chips.setPointerCapture(e.pointerId);
    chips.classList.add('dragging');
    chips.scrollLeft = chipDrag.start - dx;
  };
  chips.onpointerup = chips.onpointercancel = () => {
    chips.classList.remove('dragging');
    chipDrag = null;
  };
  chips.onclick = e => {
    const button = e.target.closest('.chip');
    if (button && Number(button.dataset.id) !== current)
      change(() => render(Number(button.dataset.id), false, true));
  };


  $('#data-menu').onclick = () => showPanel(dataPanel,$('#data-menu'));
  for (const button of dataPanel.querySelectorAll('[data-export]')) {
    const kind = button.dataset.export;
    button.insertAdjacentHTML('afterbegin',Icons.draw(kind==='folder' ? 'folder' : kind==='json' ? 'code' : 'export'));
    button.onclick = () => {
      closePanel();
      change(async () => {
        if (kind === 'folder') { await api.open_folder(); return; }
        const file = await api.export(kind);
        if (file) message('已导出 ' + file);
      });
    };
  };
  // 最多 64 步。只对栈顶倒计时，连续操作或撤回后重新计时。
  const stack = [], bar = $('#undo-bar'), duration = 8000;
  let remaining = 0, lastTick = 0, ticker;
  function record(step) {
    if (!step.token) return;
    stack.push(step);
    if (stack.length > 64) stack.shift();
    displayUndo();
  }
  function displayUndo() {
    clearInterval(ticker);
    bar.hidden = !stack.length;
    $('#gesture-hint').hidden = !!stack.length || history || today || !list.children.length;
    if (!stack.length) return;
    const top = stack.at(-1);
    bar.classList.toggle('celebrate',top.label.startsWith('已完成'));
    $('#undo-title').title = top.label;
    $('#undo-title').textContent = top.label + (stack.length > 1 ? ' · ' + stack.length + ' 步可撤回' : '');
    $('#progress').style.transform = 'scaleX(1)';
    remaining = duration;
    lastTick = performance.now();
    ticker = setInterval(() => {
      const now = performance.now();
      if (!bar.matches(':hover') && !busy && !ordering.active() && !$('dialog[open]')) {
        remaining -= now - lastTick;
      }
      lastTick = now;
      $('#progress').style.transform = 'scaleX(' + Math.max(0,remaining/duration) + ')';
      if (remaining <= 0) { stack.length = 0; displayUndo(); }
    }, 60);
  }
  function undo() {
    if (!stack.length || busy) return;
    change(async () => {
      const step = stack.at(-1);
      const result = await api.undo(step.token);
      stack.pop();
      displayUndo();
      if (mini.active()) return mini.refresh();
      await render(step.today ? step.category : result.category,step.done,true,step.today);
      const card = $('[data-id="' + result.id + '"]',list);
      if (card) {
        $('details',card).open = step.expanded;
        feed.scrollTop = step.scroll;
        card.scrollIntoView({block:'nearest'});
        if (!Appearance.reduced())
          card.animate([{opacity:.5,translate:'0 5px'},{opacity:1,translate:'0 0'}],{duration:190});
      }
    });
  }
  $('#undo').onclick = undo;
  const actionLabels = {complete:'已完成', delete:'已删除', restore:'已恢复'};
  function perform(card, action, target = null) {
    if (busy || !card.isConnected) return;
    if (action === 'focus' && !history) return toggleFocus(Number(card.dataset.id),!selected.has(Number(card.dataset.id)));
    if (action === 'due' && !history) return rhythm.open(card);
    if (action === 'more') return gestures.toggle(card);
    if (action === 'move' && !target) {
      gestures.reset();
      showMoveTargets(moveDialog, card, categories, Number(card.dataset.category), cat => perform(card, 'move', cat));
      return;
    }
    if (action === 'icon') {
      if (history) return;
      const anchor = $('.scene',card);
      showPicker(anchor.hidden ? $('.change-icon',card) : anchor,card);
      return;
    }
    const id = Number(card.dataset.id);
    const label = target ? "已移至「" + target.name + "」" : actionLabels[action];
    const step = {id,label,today,category:current,done:history,scroll:feed.scrollTop,expanded:$('details',card).open};
    change(async () => {
      try {
        let motion = Promise.resolve();
        if (action === 'complete') {
          clearTimeout(card.resetTimer);
          card.dataset.swipe = 'right';
          card.classList.add('is-armed');
          const face = $('.face',card);
          void face.offsetWidth;
          card.classList.add('is-leaving');
          motion = Promise.race([Promise.allSettled(face.getAnimations().map(a=>a.finished)),
                                 new Promise(resolve=>setTimeout(resolve,300))]);
        }
        if (action==='complete') Object.assign(step,await Repeat.complete(api,id,card.repeat));
        else step.token = target ? await api.move_item(id, target.id) : await api.act(id,action);
        await motion;
        record(step);
        const focused = action === 'complete' && selected.has(id);
        await render(current,history,action==='pin');
        if (focused && !today) message('今日专注又完成了一件');
        if (today && focused) feed.scrollTop = 0;
      } finally {
        if (card.isConnected) {
          card.classList.remove('is-leaving');
          gestures.settle(card);
        }
      }
    },card);
  }

  async function locate(row) {
    await render(row.category_id, row.status === 'done', true, false);
    const card = $('[data-id="' + row.id + '"]',list);
    if (!card) return message('备忘已变化，请重新搜索');
    if (row.note_hit) $('details',card).open = true;
    const behavior = Appearance.reduced() ? 'instant' : 'smooth';
    card.scrollIntoView({block:'center',behavior});
    card.classList.add('located');
    setTimeout(()=>card.classList.remove('located'),1800);
  }

  const library = bindLibrary({
    api:()=>api, change, busy:()=>busy || !api, closePanel, resetGestures:gestures.reset,
    confirm:confirmDelete, message, report, refresh:()=>render(),
    invalidate(ids) {
      const removed = new Set(ids);
      for (let i = stack.length - 1; i >= 0; i--) {
        if (removed.has(stack[i].id)) stack.splice(i,1);
      }
      displayUndo();
    },
    locate,
    async afterImport() {
      stack.length = 0;
      displayUndo();
      list.replaceChildren();
      drafts.clear();
      checklist.reset();
      mini.reset();
      showTomorrow = false;
      chosen = '';
      dismissed = false;
      previousDraft = null;
      natural.reset();
      await render(null,false,true,false);
      input.focus();
    }
  });

  // 试玩和桌面呼出共用同一个返回路径，先保存编辑中的标题和备注。
  async function focusComposer(idea = false) {
    if (library.active()) library.leave();
    const target = idea ? categories.find(c=>c.system_key === 'idea')?.id : current;
    if (history || today || target !== current) await render(target,false,true,false);
    input.focus({preventScroll:true});
  }

  function restoreDraft() {
    if (!previousDraft) return;
    ({chosen,dismissed} = previousDraft);
    natural.fill(previousDraft);
    previousDraft = null;
    toast.hidden = true;
    input.focus({preventScroll:true});
  }

  const desktop = bindDesktop({
    api:()=>api, closePanel, message, report,
    blocked:()=>busy || !!popup || ordering.active() || !!drafts.size || checklist.pending(),
    command(action) {
      if (!api) return;
      if (action === 'mini') return switchMode();
      if (action === 'idea' && mini.active()) return switchMode(null,true);
      const quick = action === 'quick' || action === 'idea';
      // 关闭前先触发标题和备注的失焦提交，再等待此前排队的写入。
      if (action === 'quit' && confirmBox.open) {
        confirmBox.dispatchEvent(new Event('cancel', {cancelable:true}));
      }
      if (quick && dayPanel.picker.open) dayPanel.picker.close();
      if (quick && $('dialog[open]')) return;
      checklist.cancelDrag();
      if (document.activeElement?.matches('.title-input,.editor,.step-text,.step-new')) document.activeElement.blur();
      closePanel();
      gestures.reset();
      enqueue(async () => {
        await flush();
        if (quick) {
          if (mini.active()) return mini.open();
          return focusComposer(action === 'idea');
        }
        await Appearance.flush();
        await api.desktop_finish(action);
      });
    }
  });

  const mini = bindMini({api:()=>api,desktop,change,context:()=>({categories,current}),
    record,switchMode,message,report});

  function switchMode(row=null,idea=false) {
    if (!desktop.current() || busy || ordering.active() || desktop.composing() || $('dialog[open]')) return;
    const enabled = !mini.active();
    checklist.cancelDrag();
    document.activeElement?.blur();
    closePanel();
    gestures.reset();
    change(async()=>{
      await Appearance.flush();
      if (enabled) await mini.refresh();
      const next = await api.desktop_option('mini_mode',enabled);
      if (next.mini_mode !== enabled) throw new Error(next.error || '切换失败');
      if (library.active()) library.leave();
      desktop.paint(next);
      mini.show(enabled);
      if (!enabled) {
        if (row) await locate({...row,note_hit:true});
        else {
          await render();
          if (idea) await focusComposer(true);
        }
      }
      if (next.error) message(next.error);
    });
  }

  Appearance.bind({api:()=>api,desktop,closePanel,report});
  bindGuide({
    desktop, report, closePanel,
    blocked:()=>!api || busy || mini.active() || ordering.active(),
    tryExample(text) {
      gestures.reset();
      change(async () => {
        await focusComposer();
        if (!previousDraft && (input.value || chosen || dismissed)) {
          previousDraft = {...natural.capture(),chosen,dismissed};
        }
        chosen = '';
        dismissed = false;
        natural.fill({text});
        input.setSelectionRange(text.length,text.length);
        if (previousDraft) message('原草稿已暂存，按 Esc 恢复');
      });
    }
  });

  document.addEventListener('keydown', e=>{
    const find = e.ctrlKey && !e.altKey && !e.shiftKey && e.key.toLowerCase()==='f';
    if (find) e.preventDefault();
    if (e.isComposing || e.keyCode === 229 || document.querySelector('dialog[open]')) return;
    if (e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey && e.key.toLowerCase()==='m') {
      e.preventDefault();
      if (!e.repeat) switchMode();
      return;
    }
    if (mini.active() && (find || e.key==='Escape')) return;
    if (find) { if (!e.repeat) library.search(); return; }
    if (e.ctrlKey && !e.altKey && !e.shiftKey && e.key.toLowerCase()==='n') {
      e.preventDefault();
      if (!e.repeat) window.memoDesktop('quick');
      return;
    }
    if (library.active()) {
      if (e.key === 'Escape' && !busy) {
        if (popup) closePanel();
        else library.leave();
      }
      return;
    }
    if (e.key === 'Escape') {
      if (popup) { const button = opener; closePanel(); button.focus(); return; }
      if (gestures.close()) return;
      if (previousDraft && e.target === input) { e.preventDefault(); restoreDraft(); return; }
      if (e.target.matches('.editor')) e.target.blur();
      else if (history || today) change(()=>render(current,false,true,false));
      else if (!busy && !e.repeat && !input.value && !chosen && desktop.canHide() &&
               !list.querySelector('details[open]')) window.memoDesktop('hide');
    }
    if (e.ctrlKey && !e.shiftKey && !e.altKey && e.key.toLowerCase()==='z' &&
        !e.target.matches('input,textarea') && !e.target.isContentEditable && stack.length) {
      e.preventDefault();
      if (!e.repeat) undo();
    }
  });

  $('#window-pin').onclick = async () => {
    if (!api) return;
    try {
      const onTop = await api.toggle_on_top();
      $('#window-pin').setAttribute('aria-pressed', String(onTop));
      $('#window-pin').title = onTop ? '取消窗口置顶' : '窗口置顶';
      $('#mini-pin').title = $('#window-pin').title;
      $('#mini-pin').setAttribute('aria-pressed',String(onTop));
    } catch (error) { report(error); }
  };
  $('#window-min').onclick = () => window.memoDesktop('minimize');
  $('#window-close').onclick = () => window.memoDesktop('close');

  async function start() {
    if (api || !window.pywebview?.api?.get_view) return;
    api = window.pywebview.api;
    busy = true;
    try {
      await render(null, false, true);
      input.disabled = false;
      $('#composer button[type="submit"]').disabled = false;
      await desktop.start();
      if (desktop.current()?.mini_mode) {
        await mini.refresh();
        mini.show(true);
      } else input.focus();
    } catch (error) {
      $('#empty h2').textContent = '未能加载备忘';
      $('#empty p').textContent = '请关闭并重新打开程序。';
      report(error);
    } finally {
      busy = false;
      desktop.guard();
      desktop.ready();
    }
  }

  // 跨日或超过七天时只刷新时间标签，不重建输入框。
  function refreshDates() {
    if (!api || !dayKey) return;
    const now = dayPanel.clock();
    if (mini.active()) {
      if (mini.date() !== now && !busy) change(mini.refresh);
      return;
    }
    if (now !== dayKey) natural.refresh();
    if (dayKey !== now && !busy && !popup && !ordering.active() &&
        !$('dialog[open],.is-dragging,.is-revealed,.editor:focus,.title-input:focus,.checklist:focus-within,.step-dragging')) {
      change(()=>render(current,history,today));
      return;
    }
    for (const card of list.querySelectorAll('.card')) updateDate(card);
    if (history && !busy) api.completion_stats().then(rhythm.overview).catch(report);
  }
  function afterEditing() {
    if (dayKey && dayPanel.clock() !== dayKey) setTimeout(refreshDates,100);
  }
  list.addEventListener('focusout',afterEditing);
  document.addEventListener('close',afterEditing,true);
  setInterval(refreshDates, 60000);
  window.addEventListener('focus', refreshDates);
  window.addEventListener('pywebviewready', start);
  start();
  setTimeout(() => {
    if (!api) {
      $('#empty h2').textContent = '请打开 Memo Flow 桌面程序';
      $('#empty p').textContent = '直接打开网页无法读写本地备忘。';
    }
  }, 3500);
})();
