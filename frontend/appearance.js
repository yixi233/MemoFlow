'use strict';

// 首屏前同步解析由 main.py 校验过的偏好。仍接受旧的 #dark / #light 地址。
const Appearance = (() => {
  const root = document.documentElement;
  const darkness = matchMedia('(prefers-color-scheme: dark)');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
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

  const saved = {...state}, reduced = () => !state.animations || motion.matches;
  let timer, pending = Promise.resolve(), finishSlider;
  const $ = q => document.querySelector(q);
  const groups = {mode:'theme', swatch:'palette', density:'density', fontSize:'font_size'};

  function paint(transition=false) {
    if (transition && !reduced()) {
      clearTimeout(timer);
      root.classList.add('switching');
      timer = setTimeout(()=>root.classList.remove('switching'),230);
    }
    if (reduced()) root.classList.remove('switching');
    const dark = state.theme === 'system' ? darkness.matches : state.theme === 'dark';
    Object.assign(root.dataset,{appearance:dark?'dark':'light', palette:state.palette,
      density:state.density, fontSize:state.font_size, landscape:state.show_landscape,
      showTime:state.show_time, gestures:state.show_gestures, animations:state.animations});
    root.style.colorScheme = dark ? 'dark' : 'light';
    if (reduced()) document.getAnimations().forEach(a=>a.cancel());
    for (const b of document.querySelectorAll('#modes button,#appearance-dialog button')) {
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
  darkness.addEventListener('change',()=>{ if (state.theme==='system') paint(true); });
  motion.addEventListener('change',()=>paint());

  function bind({api, desktop, closePanel, report}) {
    const box = $('#appearance-dialog'), range = $('#opacity-range'), error = $('#appearance-error');
    for (const [key,name] of Object.entries(palettes)) {
      const tile = document.createElement('button');
      tile.dataset.swatch = key;
      tile.innerHTML = '<svg class="swatch-art" aria-hidden="true" viewBox="0 0 380 146" preserveAspectRatio="xMidYMid slice"><use href="#art-'+key+'"/></svg>' +
        '<span>'+name+'</span><i><svg><use href="#check"/></svg></i>';
      $('#palette-options').append(tile);
    }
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
      paint(key==='theme' || key==='palette');
      pending = pending.then(async()=>{
        try {
          await api().set_appearance(key,value);
          saved[key] = value;
          // 刷新 WebView 仍使用刚保存的首帧配置。
          try { history.replaceState(null,'','#'+encodeURIComponent(JSON.stringify(saved))); }
          catch { /* 某些本地文件策略不允许改写网址。下次启动从偏好文件读取。 */ }
        } catch (err) {
          if (serial[key]===ticket) {
            state[key] = saved[key];
            paint();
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
    $('#modes').onclick = box.onclick = choose;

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
