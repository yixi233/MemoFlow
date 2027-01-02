'use strict';

// 首屏前同步解析由 main.py 校验过的偏好。仍接受旧的 #dark / #light 地址。
const Appearance = (() => {
  const root = document.documentElement;
  const darkness = matchMedia('(prefers-color-scheme: dark)');
  const palettes = {mist:'晨雾紫', jade:'青屿绿', sky:'晴空蓝', sunset:'落日橙', moonlight:'月夜蓝', graphite:'墨石灰'};
  const state = {theme:'system', palette:'mist', opacity:100, density:'comfortable',
    font_size:'standard',show_landscape:true,show_time:true,show_gestures:true,animations:true};
  const choices = {theme:['system','light','dark'],palette:Object.keys(palettes),
    density:['comfortable','compact'],font_size:['small','standard','large']};
  try {
    const raw = decodeURIComponent(location.hash.slice(1));
    const initial = raw.startsWith('{') ? JSON.parse(raw) : {theme:raw};
    for (const key of Object.keys(state)) {
      const value = initial[key];
      if (choices[key] ? choices[key].includes(value) : key === 'opacity' ?
          Number.isInteger(value) && value >= 65 && value <= 100 : typeof value === 'boolean') state[key]=value;
    }
  } catch { /* 非法地址使用默认外观。 */ }

  const saved = {...state}, reduced = () => !state.animations;
  let pending = Promise.resolve(), finishSlider;
  const $ = q => document.querySelector(q);
  const groups = {swatch:'palette', density:'density', fontSize:'font_size'};
  let clearTheme, clearPalette;
  // 连点时保留当前的晚霞亮度，正在下沉的天体直接反向，无需在半空等待。
  function relay() {
    const returning = root.dataset.appearance==='dark' ? 'sun' : 'moon';
    for (const name of ['sun','moon']) {
      const body = $('#theme-toggle .'+name);
      const inFlight = name===returning && body?.getAnimations().some(a=>
        a.transitionProperty==='transform' && a.playState==='running');
      const prop = '--'+name+'-wait';
      if (inFlight) root.style.setProperty(prop,'0ms');
      else root.style.removeProperty(prop);
    }
    for (const layer of document.querySelectorAll('.twilight')) {
      const current = Number(getComputedStyle(layer).opacity);
      layer.getAnimations().forEach(a=>a.cancel());
      layer.animate([{opacity:current,easing:'ease-in-out'}, {opacity:.86,offset:.46,easing:'ease-in-out'},
        {opacity:0}],{duration:1050});
    }
  }
  function settle() {
    root.classList.remove('theme-transitioning');
    root.style.removeProperty('--sun-wait');
    root.style.removeProperty('--moon-wait');
  }
  function transition(kind) {
    if (reduced()) {
      clearTimeout(clearTheme);
      clearTimeout(clearPalette);
      settle();
      root.classList.remove('switching');
    } else if (kind==='theme') {
      clearTimeout(clearTheme);
      root.classList.remove('switching');
      relay();
      root.classList.add('theme-transitioning');
      clearTheme = setTimeout(settle,1180);
    } else if (kind==='palette') {
      clearTimeout(clearPalette);
      root.classList.add('switching');
      clearPalette = setTimeout(()=>root.classList.remove('switching'),230);
    }
  }

  function paint(kind) {
    transition(kind);
    const dark = state.theme === 'system' ? darkness.matches : state.theme === 'dark';
    Object.assign(root.dataset,{appearance:dark?'dark':'light', palette:state.palette,
      density:state.density, fontSize:state.font_size, landscape:state.show_landscape,
      showTime:state.show_time, gestures:state.show_gestures, animations:state.animations});
    root.style.colorScheme = dark ? 'dark' : 'light';
    const toggle = $('#theme-toggle');
    if (toggle) {
      toggle.setAttribute('aria-pressed',String(dark));
      toggle.title = dark ? '切换到日间模式' : '切换到夜间模式';
    }
    if (reduced()) document.getAnimations().forEach(a=>a.cancel());
    for (const b of document.querySelectorAll('#appearance-dialog button')) {
      for (const [attr,key] of Object.entries(groups)) {
        if (attr in b.dataset) b.setAttribute('aria-pressed',String(b.dataset[attr]===state[key]));
      }
      if (b.dataset.pref) b.setAttribute('aria-checked',String(state[b.dataset.pref]));
    }
    if ($('#opacity-range')) {
      $('#opacity-range').value = state.opacity;
      $('#opacity-value').textContent = state.opacity + '%';
    }
    document.dispatchEvent(new Event('appearancechange'));
  }
  paint();
  darkness.addEventListener('change',()=>{ if (state.theme==='system') paint('theme'); });

  function bind({api, desktop, closePanel, report}) {
    const box = $('#appearance-dialog'), range = $('#opacity-range'), error = $('#appearance-error');
    for (const [key,name] of Object.entries(palettes)) {
      const tile = document.createElement('button');
      tile.dataset.swatch = key;
      tile.innerHTML = '<svg class="swatch-art" aria-hidden="true" viewBox="0 0 380 146" preserveAspectRatio="xMidYMid slice"><circle class="tile-day" cx="219" cy="65" r="21" fill="var(--sun)"/><use class="tile-night" href="#crescent" fill="#fff4d4"/><use href="#art-'+key+'"/></svg>' +
        '<span>'+name+'</span><i><svg><use href="#check"/></svg></i>';
      $('#palette-options').append(tile);
    }
    $('#theme-toggle').onclick = ()=>{
      const dark = root.dataset.appearance==='dark';
      commit('theme',dark?'light':'dark');
    };
    paint();
    $('#appearance-open').onclick = () => {
      closePanel();
      $('#opacity-note').hidden = !!desktop.current();
      box.showModal();
      $('.appearance-body').scrollTop = 0;
      desktop.guard();
    };
    $('#appearance-close').onclick = () => box.close();

    function failure(err) {
      if (!box.open) return report(err);
      error.hidden = false;
      error.textContent = '未能保存设置，请重试。' + (err.message || '');
      error.scrollIntoView({block:'nearest'});
    }
    // 依照用户操作顺序跨桥，防止前一次慢写覆盖后一次选择。
    const serial = {};
    let preview, sliding = false;
    function commit(key,value) {
      if (key !== 'opacity' && state[key]===value) return;
      preview = null;
      error.hidden = true;
      const ticket = serial[key] = (serial[key] || 0) + 1;
      state[key] = value;
      // 每次从当前插值反向过渡。桥接队列仅保存仍有效的明暗选择。
      paint(key);
      pending = pending.then(async()=>{
        try {
          if (key==='theme' && serial[key]!==ticket) return;
          await api().set_appearance(key,value);
          saved[key] = value;
          // 刷新 WebView 仍使用刚保存的首帧配置。
          try { history.replaceState(null,'','#'+encodeURIComponent(JSON.stringify(saved))); }
          catch { /* 某些本地文件策略不允许改写网址。下次启动从偏好文件读取。 */ }
        } catch (err) {
          if (serial[key]===ticket) {
            state[key] = saved[key];
            paint(key);
            if (key==='opacity' && desktop.current()) await api().preview_opacity(saved[key]);
          }
          failure(err);
        }
      }).catch(failure);
    }
    function choose(event) {
      const button = event.target.closest('button');
      if (!button) return;
      for (const [attr,key] of Object.entries(groups)) {
        if (attr in button.dataset) return commit(key,button.dataset[attr]);
      }
      const pref = button.dataset.pref;
      if (pref) commit(pref,!state[pref]);
    }
    box.onclick = choose;

    // 滑动中的同类请求合并，只在 change 时落盘。旧的预览先于最终值执行。
    range.oninput = () => {
      sliding = true;
      const value = range.valueAsNumber;
      state.opacity = value;
      $('#opacity-value').textContent = value + '%';
      if (!desktop.current()) return;
      if (preview) { preview.value = value; return; }
      const request = preview = {value};
      pending = pending.then(()=>{
        if (preview === request) preview = null;
        return api().preview_opacity(request.value);
      }).catch(failure);
    };
    function finishRange() {
      if (!sliding) return;
      sliding = false;
      commit('opacity',range.valueAsNumber);
    }
    finishSlider = finishRange;
    range.onchange = () => { sliding = true; finishRange(); };
    box.addEventListener('close',finishRange);
    window.addEventListener('blur',finishRange);
  }
  return {bind,reduced,flush(){ finishSlider?.(); return pending; }};
})();
