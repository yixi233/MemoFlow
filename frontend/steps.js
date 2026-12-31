'use strict';

// 每张卡只在需要展开清单时创建行。按稳定 ID 复用输入框，避免异步回写打断拼词。
function bindSteps({list, feed, api, enqueue, flush, updateDate, message, complete, locked, guard}) {
  const $ = (q, root) => root.querySelector(q);
  const clone = q => document.querySelector(q).content.firstElementChild.cloneNode(true);
  const edits = new Map(), composing = new WeakSet(), drafts = new Map();
  let dragging = null, writes = 0;

  async function flushEdits() {
    while (edits.size) {
      const [field, edit] = edits.entries().next().value;
      try {
        const result = await api().edit_step(edit.id, edit.key, edit.text);
        if (edits.get(field) === edit) edits.delete(field);
        edit.apply(result);
        field.removeAttribute('aria-invalid');
        guard();
      } catch (err) {
        field.setAttribute('aria-invalid','true');
        throw new Error('步骤未保存，请重试。' + err.message);
      }
    }
  }

  function attach(card, item, readonly) {
    const id = item.id, details = $('details',card), badge = $('.step-badge',card);
    const open = $('.steps-open',card);
    let steps = item.steps, box, rows, add, prompt, adding = 0;
    const nodes = new Map();
    if (readonly) open.remove();
    else open.onclick = () => {
      mount();
      box.hidden = false;
      add.focus({preventScroll:true});
      add.scrollIntoView({block:'nearest'});
    };
    function progress() {
      const total = steps.length, done = steps.filter(s=>s.done).length;
      const label = done + '/' + total;
      badge.hidden = !total;
      badge.classList.toggle('all-done', !!total && done === total);
      $('b',badge).textContent = total ? label : '';
      badge.title = '步骤进度 ' + label;
      if (!box) return;
      const head = $('.step-progress', box);
      head.hidden = !total;
      box.classList.toggle('all-done', !!total && done === total);
      if (total) {
        $('b',head).textContent = label;
        const meter = $('progress',head);
        meter.max = total;
        meter.value = done;
      }
    }
    function mount() {
      if (box) return;
      box = clone('#checklist-template');
      rows = $('.step-list',box);
      prompt = $('.step-prompt',box);
      $('.editor',card).before(box);
      if (readonly) {
        $('.step-add',box).remove();
        prompt.remove();
      } else {
        add = $('.step-new',box);
        add.value = drafts.get(id) || '';
        add.oninput = () => {
          if (add.value) drafts.set(id,add.value);
          else drafts.delete(id);
        };
        add.onkeydown = e => handleKey(e, () => {
          const text = add.value.trim();
          if (!text) return message('请先写下步骤内容');
          if (steps.length + adding >= 50) return message('每条备忘最多可添加 50 个步骤');
          add.value = '';
          drafts.delete(id);
          prompt.hidden = true;
          adding++;
          mutate('add_step',[text],()=>{
            adding--;
            if (add.matches(':focus')) add.scrollIntoView({block:'nearest'});
          },()=>{
            adding--;
            if (!add.value) { add.value = text; drafts.set(id,text); }
          });
        }, () => {
          if (add.value) { add.value = ''; drafts.delete(id); }
          else {
            add.blur();
            if (!steps.length && !adding) box.hidden = true;
          }
        });
        $('.step-stay',box).onclick = () => { prompt.hidden = true; };
        $('.step-complete',box).onclick = () => complete(card);
      }
      sync();
    }
    function sync() {
      if (!rows) return;
      const keys = new Set(steps.map(s=>s.id));
      for (const [key,row] of nodes) {
        if (!keys.has(key)) { row.remove(); nodes.delete(key); }
      }
      steps.forEach((step, index) => {
        if (!nodes.has(step.id)) nodes.set(step.id,makeRow(step));
        const row = nodes.get(step.id);
        if (rows.children[index] !== row) rows.insertBefore(row,rows.children[index] || null);
        row.classList.toggle('done',step.done);
        const check = $('.step-check',row), text = $('.step-text',row);
        check.checked = step.done;
        check.setAttribute('aria-label','完成步骤 ' + step.text);
        if (document.activeElement !== text && !edits.has(text)) text.value = step.text;
        if (!readonly) $('.step-grip',row).hidden = steps.length < 2;
      });
      progress();
    }
    function apply(result, action) {
      const wasIncomplete = steps.some(s=>!s.done);
      const leaving = action === 'delete_step' && !result.steps.length && details.open &&
        !matchMedia('(prefers-reduced-motion: reduce)').matches ? box.offsetHeight : 0;
      steps = result.steps;
      card.dataset.updated = Date.parse(result.updated_at);
      updateDate(card);
      sync();
      if (!steps.length) {
        box.hidden = true;
        prompt.hidden = true;
        if (leaving) $('.editor',card).animate(
          [{marginTop:(leaving+7)+'px'}, {marginTop:'0px'}], {duration:155,easing:'ease-out'});
        return;
      }
      if (steps.some(s=>!s.done)) prompt.hidden = true;
      else if (action === 'toggle_step' && wasIncomplete && details.open) {
        prompt.hidden = false;
        prompt.scrollIntoView({block:'nearest'});
      }
    }
    function mutate(action, args, success, failure) {
      writes++;
      guard();
      enqueue(async () => {
        try {
          await flush();
          const result = await api()[action](id,...args);
          apply(result,action);
          success?.();
        } catch (err) {
          sync();
          failure?.();
          throw err;
        } finally {
          writes--;
          guard();
        }
      });
    }
    function makeRow(step) {
      const row = clone('#step-template'), key = step.id;
      row.dataset.stepId = key;
      const check = $('.step-check',row), field = $('.step-text',row);
      const grip = $('.step-grip',row), remove = $('.step-delete',row);
      field.value = step.text;
      if (readonly) {
        check.disabled = true;
        field.readOnly = true;
        field.setAttribute('aria-label','步骤内容');
        remove.remove();
        grip.remove();
        return row;
      }
      check.onchange = () => {
        if (!check.checked) prompt.hidden = true;
        mutate('toggle_step',[key]);
      };
      remove.onclick = () => mutate('delete_step',[key]);
      const original = () => steps.find(s=>s.id===key)?.text || '';
      field.onkeydown = e => handleKey(e,()=>field.blur(),()=>{
        field.value = edits.get(field)?.text ?? original();
        field.blur();
      });
      field.onblur = () => {
        const value = field.value.trim();
        const saved = edits.get(field)?.text ?? original();
        if (!value) message('步骤不能为空，已恢复原文');
        field.value = value || saved;
        if (field.value === saved && !field.hasAttribute('aria-invalid')) return;
        edits.set(field,{id,key,text:field.value,apply});
        enqueue(flush);
      };
      grip.onkeydown = e => {
        if (!e.altKey || !['ArrowUp','ArrowDown'].includes(e.key)) return;
        e.preventDefault();
        e.stopPropagation();
        if (locked() || dragging) return;
        const to = steps.findIndex(s=>s.id===key) + (e.key==='ArrowUp' ? -1 : 1);
        if (to >= 0 && to < steps.length) reorder(key,to,grip);
      };
      grip.onpointerdown = e => {
        if (e.button || !e.isPrimary || locked() || dragging || writes) return;
        e.preventDefault();
        grip.focus({preventScroll:true});
        startDrag(e,rows,row,grip,to=>reorder(key,to,grip));
      };
      return row;
    }
    function reorder(key,to,grip) {
      const ids = steps.map(s=>s.id);
      ids.splice(ids.indexOf(key),1);
      ids.splice(to,0,key);
      mutate('reorder_steps',[ids],()=>{
        grip.focus({preventScroll:true});
        grip.scrollIntoView({block:'nearest'});
      });
    }
    details.addEventListener('toggle',()=>{
      if (details.open && (steps.length || (!readonly && drafts.has(id)))) {
        mount();
        box.hidden = false;
      } else if (!details.open && box) {
        prompt.hidden = true;
        if (!steps.length) box.hidden = true;
      }
    });
    progress();
  }

  list.addEventListener('compositionstart',e=>composing.add(e.target));
  list.addEventListener('compositionend',e=>composing.delete(e.target));
  function handleKey(e,enter,escape) {
    if (!['Enter','Escape'].includes(e.key)) return;
    e.stopPropagation();
    if (e.isComposing || e.keyCode === 229) return;
    if (composing.has(e.target)) {
      if (e.key === 'Enter') e.preventDefault();
      return;
    }
    e.preventDefault();
    if (!e.repeat && !locked()) (e.key==='Enter' ? enter : escape)();
  }

  // 拖动只平移行，不移动持有指针捕获的节点。松手后一次性提交整个顺序。
  function startDrag(e, rows, row, grip, commit) {
    const items = Array.from(rows.children);
    const from = items.indexOf(row);
    const offsets = items.map(el=>el.offsetTop);
    const height = row.offsetHeight;
    const start = e.clientY, scroll = feed.scrollTop;
    const pointer = e.pointerId;
    let to = from, y = start, frame;
    const events = new AbortController();
    const listen = (node, event, fn) => node.addEventListener(event,fn,
      {capture:true, signal:events.signal});
    function move() {
      const delta = y - start + feed.scrollTop - scroll;
      const center = offsets[from] + height/2 + delta;
      to = from;
      while (to > 0 && center < offsets[to-1]+items[to-1].offsetHeight/2) to--;
      while (to < items.length-1 && center > offsets[to+1]+items[to+1].offsetHeight/2) to++;
      items.forEach((el,i)=>{
        const shift = i === from ? delta : i >= to && i < from ? height :
          i <= to && i > from ? -height : 0;
        el.style.transform = 'translateY(' + shift + 'px)';
      });
    }
    function tick() {
      const rect = feed.getBoundingClientRect();
      const speed = y < rect.top + 24 ? -7 : y > rect.bottom - 24 ? 7 : 0;
      if (speed) { feed.scrollTop += speed; move(); }
      frame = requestAnimationFrame(tick);
    }
    function finish(save=false) {
      events.abort();
      cancelAnimationFrame(frame);
      dragging = null;
      if (grip.hasPointerCapture(pointer)) grip.releasePointerCapture(pointer);
      rows.classList.remove('step-dragging');
      row.classList.remove('step-floating');
      items.forEach(el=>el.style.removeProperty('transform'));
      if (save && to !== from && row.isConnected) commit(to);
      guard();
    }
    dragging = () => finish();
    grip.setPointerCapture(pointer);
    rows.classList.add('step-dragging');
    row.classList.add('step-floating');
    guard();
    listen(window,'pointermove',ev=>{
      if (ev.pointerId === pointer) { y=ev.clientY; move(); }
    });
    listen(window,'pointerup',ev=>{
      if (ev.pointerId === pointer) { y=ev.clientY; move(); finish(true); }
    });
    listen(window,'keydown',ev=>{
      ev.stopPropagation();
      ev.preventDefault();
      if (ev.key === 'Escape') finish();
    });
    listen(window,'blur',ev=>{ if (ev.target === window || ev.target === grip) finish(); });
    listen(window,'resize',dragging);
    listen(grip,'lostpointercapture',dragging);
    listen(grip,'pointercancel',dragging);
    tick();
  }
  return {attach,flushEdits, pending:()=>!!(writes || edits.size || dragging),
    cancelDrag:()=>dragging?.(), reset:()=>drafts.clear()};
}
