'use strict';

function bindMini({api,desktop,change,context,record,switchMode,message,report}) {
  const $ = s => document.querySelector(s);
  const panel = $('#mini'), list = $('#mini-list'), field = $('#mini-input');
  const active = () => !panel.hidden;
  let last = '', pending, fitting = false, day;
  // 观察自然内容而非受窗口限制的滚动容器，按顺序发送最新测量。
  const parts = ['#mini-head','#mini-list','#mini-compose','#bottom'].map($);
  async function measure() {
    if (!active()) return;
    const height = Math.ceil(parts.reduce((n,el)=>n+el.getBoundingClientRect().height,0));
    const key = height + '/' + devicePixelRatio;
    if (key === last) return;
    last = key;
    pending = [height,devicePixelRatio];
    if (fitting) return;
    fitting = true;
    try {
      while (pending) {
        const next = pending;
        pending = null;
        await api().mini_height(...next);
      }
    } catch (err) { last = ''; report(err); }
    finally { fitting = false; }
  }
  const observer = new ResizeObserver(measure);
  parts.forEach(el=>observer.observe(el));
  window.addEventListener('resize',measure);

  function node(tag,cls,text='') {
    const el = document.createElement(tag);
    el.className = cls;
    el.textContent = text;
    return el;
  }
  function row(item,focused) {
    const li = node('li','mini-row'), done = focused && item.focus_done;
    li.dataset.id = item.id;
    const check = node('button','mini-check'), title = node('button','mini-text',item.content);
    title.title = item.content;
    title.onclick = () => switchMode(item);
    check.disabled = done;
    check.setAttribute('aria-label',(done?'已完成 ':'完成 ')+item.content);
    check.innerHTML = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/>' +
      (done ? '<path d="m7 12 3.5 3.5 6.5-7"/>' : '')+'</svg>';
    check.onclick = () => change(async()=>{
      const {token,label} = await Repeat.complete(api(),item.id,item.repeat);
      record({token,id:item.id,category:item.category_id,today:false,done:false,scroll:0,expanded:false,label});
      await refresh();
    });
    li.append(check,title);
    if (item.repeat) li.append(Repeat.badge(item,true));
    if (item.steps.length) li.append(node('span','mini-steps',
      item.steps.filter(s=>s.done).length+'/'+item.steps.length));
    return li;
  }
  async function refresh() {
    const {items,focused,day:date} = await api().mini_view();
    day = date;
    const done = focused ? items.filter(i=>i.focus_done).length : 0;
    $('#mini-title').textContent = focused ? '今日专注' : '置顶与今日';
    $('#mini-count').textContent = focused ? done+'/'+items.length : items.length;
    list.replaceChildren(...items.map(item=>row(item,focused)));
    if (!items.length || done===items.length)
      list.append(node('li','mini-info',items.length?'今天的专注都完成了，休息一下吧':'今天还没有专注事项'));
  }
  function open() {
    $('#mini-add').hidden = true;
    $('#mini-field').hidden = false;
    field.focus({preventScroll:true});
  }
  function close() {
    $('#mini-field').hidden = true;
    $('#mini-add').hidden = false;
  }
  function submit() {
    if (desktop.composing()) return;
    const {categories,current} = context(), raw = field.value;
    const draft = Natural.parse(raw.trim(),categories);
    if (!draft.title) return field.focus();
    const category = draft.category || categories.find(c=>c.id===current);
    change(async()=>{
      const result = await api().add_item(category.id,draft.title,Icons.suggest(draft.title),
        draft.due?.iso ?? null,true,draft.repeat ?? null);
      if (raw===field.value) { field.value=''; close(); }
      await refresh();
      if (!result.focused) message('已记入「'+category.name+'」');
    });
  }
  $('#mini-add').onclick = open;
  $('#mini-send').onmousedown = e=>e.preventDefault();
  $('#mini-send').onclick = submit;
  field.onblur = () => { if (!field.value && !desktop.composing()) close(); };
  field.onkeydown = e=>{
    if (e.isComposing || e.keyCode===229 || desktop.composing()) return;
    if (e.key==='Escape' || e.key==='Enter') {
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) e.key==='Escape' ? close() : submit();
    }
  };
  $('#mini-toggle').onclick = $('#mini-back').onclick = ()=>switchMode();
  $('#mini-drag').ondblclick = e=>{ e.preventDefault(); e.stopPropagation(); switchMode(); };
  $('#mini-pin').onclick = ()=>$('#window-pin').click();
  function show(enabled) {
    last = '';
    const anchor = enabled ? $('#mini-pin') : $('#data-menu');
    const toggle = $('#theme-toggle');
    if (toggle.nextElementSibling!==anchor) anchor.before(toggle);
    $('#app').classList.toggle('mini',enabled);
    panel.hidden = !enabled;
    close();
    if (enabled) {
      $('#mini-scroll').scrollTop = 0;
      measure();
    }
  }
  function reset() {
    field.value = '';
    list.replaceChildren();
    close();
  }
  return {active,show,refresh,open,reset,date:()=>day};
}