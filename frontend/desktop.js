'use strict';

function bindDesktop({api, closePanel, message, report, command, blocked}) {
  const $ = selector => document.querySelector(selector);
  const box = $('#desktop-dialog'), choices = $('#key-choice'), recorder = $('#key-recorder');
  const error = $('#desktop-error'), pin = $('#window-pin');
  let state, last, serial = 0, setting = false, pressed = false, composing = false;
  const switches = [...box.querySelectorAll('[data-setting]')];

  const slider = $('#mini-opacity'), output = $('#mini-value');
  let preview = Promise.resolve(), queuedSample;
  function sample(value) {
    if (queuedSample) { queuedSample.value = value; return; }
    const request = queuedSample = {value};
    preview = preview.then(()=>{
      queuedSample = null;
      return api().preview_mini(request.value);
    }).catch(report);
  }
  slider.oninput = () => {
    output.textContent = slider.value + '%';
    sample(slider.valueAsNumber);
  };
  slider.onchange = () => {
    sample(null);
    update('mini_opacity',slider.valueAsNumber);
  };
  box.addEventListener('close',()=>sample(null));

  function showError(text) {
    error.textContent = text || '';
    error.hidden = !text;
  }
  function paint(next) {
    $('#mini-toggle').hidden = !next;
    if (!next) {
      $('#desktop-open').hidden = true;
      return;
    }
    state = next;
    $('#resize-corner').hidden = state.mini_mode;
    slider.value = state.mini_opacity;
    output.textContent = slider.value + '%';
    pin.setAttribute('aria-pressed',String(state.on_top));
    pin.title = state.on_top ? '取消窗口置顶' : '窗口置顶';
    $('#mini-pin').setAttribute('aria-pressed',String(state.on_top));
    $('#mini-pin').title = pin.title;
    $('#window-close').title = state.close_to_tray ? '隐藏到系统托盘' : '关闭';
    for (const b of switches) b.setAttribute('aria-checked',String(state[b.dataset.setting]));
    choices.value = [...choices.options].some(o => o.value === state.hotkey) ? state.hotkey : 'custom';
    recorder.value = state.hotkey;
    $('#key-custom').hidden = choices.value !== 'custom';
    showError(state.error);
    guard();
  }
  async function refresh() {
    if (api()?.desktop_state) paint(await api().desktop_state());
  }
  async function update(name,value) {
    if (setting) return;
    setting = true;
    try {
      paint(await api().desktop_option(name,value));
      if (state.error && name === 'hotkey') {
        $('#key-custom').hidden = false;
        recorder.value = value;
      }
    } catch (err) { showError(err.message); }
    finally { setting = false; }
  }
  async function settings() {
    closePanel();
    await refresh();
    if (state && !box.open) box.showModal();
  }
  $('#desktop-open').onclick = () => settings().catch(report);
  $('#desktop-close').onclick = () => box.close();
  $('#quit-app').onclick = () => window.memoDesktop('quit');
  switches.forEach(b => b.onclick = () => update(b.dataset.setting,!state[b.dataset.setting]));
  choices.onchange = () => {
    if (choices.value !== 'custom') return update('hotkey',choices.value);
    $('#key-custom').hidden = false;
    recorder.value = '';
    showError('');
    recorder.focus();
  };
  recorder.onkeydown = e => {
    if (['Tab','Escape'].includes(e.key)) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === 'Enter') return $('#apply-key').click();
    if (['Shift','Control','Alt','Meta'].includes(e.key)) return;
    const mods = [e.ctrlKey && 'Ctrl', e.altKey && 'Alt', e.shiftKey && 'Shift', e.metaKey && 'Win'].filter(Boolean);
    const key = e.code.replace(/^(Key|Digit)/,'');
    if (!mods.length || !/^([A-Z0-9]|Space|F([1-9]|1[0-2]))$/.test(key)) {
      recorder.value = '';
      return showError('请同时按修饰键与字母、数字、空格或 F1–F12。');
    }
    recorder.value = [...mods,key].join('+');
    showError('');
  };
  $('#apply-key').onclick = () => recorder.value ? update('hotkey',recorder.value) : showError('请先按下组合键。');

  // 无边框窗口没有系统缩放手柄。只保留最新尺寸，按顺序送到 STA 线程。
  const corner = $('#resize-corner');
  let sizeStart, requested, resizing = false;
  async function resize(e) {
    if (!sizeStart || sizeStart.id !== e.pointerId) return;
    const {x,y,w,h} = sizeStart;
    requested = [Math.max(320,w+e.screenX-x), Math.max(420,h+e.screenY-y)]
      .map(n => Math.round(n * devicePixelRatio));
    if (resizing) return;
    resizing = true;
    try {
      while (requested) {
        const next = requested;
        requested = null;
        await api().desktop_resize(...next);
      }
    } catch (err) { report(err); }
    finally { resizing = false; }
  }
  corner.onpointerdown = e => {
    if (e.button || !e.isPrimary || blocked()) return;
    sizeStart = {id:e.pointerId,x:e.screenX,y:e.screenY,w:innerWidth,h:innerHeight};
    corner.setPointerCapture(e.pointerId);
  };
  corner.onpointermove = resize;
  corner.onpointerup = e => { resize(e); sizeStart = null; };
  corner.onlostpointercapture = () => { sizeStart = null; };

  // 状态变化才跨桥，避免每帧查询。序号防止线程调度颠倒保护状态。
  function guard() {
    if (!state) return;
    const field = document.activeElement;
    const editing = state.mini_mode ? field === $('#mini-input') : field?.matches('.title-input,.editor,.step-text,.step-new,#query,[contenteditable=true]') ||
      $('#quick-input').value.length > 0;
    const protect = !!(editing || composing || pressed || blocked() ||
      $('dialog[open],.popup:not([hidden]),.is-revealed,.is-dragging,.step-dragging,.reordering,.is-leaving,.dragging'));
    const reduced = Appearance.reduced();
    const key = String(protect)+reduced;
    if (last === key) return;
    last = key;
    api().desktop_guard(++serial,protect,reduced).catch(() => { last = null; });
  }
  for (const name of ['focusin','focusout','input','pointerdown','pointerup','pointercancel',
                      'compositionstart','compositionend']) {
    document.addEventListener(name,e => {
      // 标题栏进入原生拖动循环后可能收不到 pointerup，由 WinForms 检查实际按键。
      if (name === 'pointerdown') pressed = !e.target.closest('.pywebview-drag-region');
      else if (name === 'pointerup' || name === 'pointercancel') pressed = false;
      if (name.startsWith('composition')) composing = name === 'compositionstart';
      queueMicrotask(guard);
    },true);
  }
  function recoverPointer(e) {
    if (pressed && e.buttons === 0) {
      pressed = false;
      guard();
    }
  }
  document.addEventListener('pointermove',recoverPointer,true);
  document.documentElement.addEventListener('pointerleave',recoverPointer);
  window.addEventListener('blur',()=>{ pressed = false; guard(); });
  document.addEventListener('appearancechange',guard);
  new MutationObserver(guard).observe(document.body,{subtree:true,attributes:true,
    attributeFilter:['open','class','hidden']});
  let starting = true, deferred;
  window.memoDesktop = action => {
    if (starting) { deferred = action; return; }
    if (action === 'refresh') return void refresh().catch(report);
    if (action === 'settings') return void settings().catch(report);
    command(action);
  };
  function ready() {
    starting = false;
    if (deferred) window.memoDesktop(deferred);
  }
  return {refresh,paint,guard,ready,settings,current:()=>state,composing:()=>composing,canHide:()=>state?.close_to_tray,
    start:async()=>{ await refresh(); if (state?.error) message(state.error); }};
}
