'use strict';

// 手柄直接启动，正文由 gestures.js 确认短按后移交。捕获期间不重排 DOM，不改变横滑使用的 .face 或 --dx。
function bindOrder({list, feed, locked, save}) {
  let drag = null, frame = 0;
  const pinned = card => card.classList.contains('is-pinned');
  const blocked = () => locked() || document.querySelector('dialog[open]') ||
    list.querySelector('details[open],.is-revealed,.is-dragging,.is-leaving');
  const clamp = (x,a,b) => Math.max(a,Math.min(x,b));

  function startState(handle) {
    const card = handle.closest('.card');
    const all = [...list.children];
    const group = all.filter(el => pinned(el) === pinned(card));
    if (group.length < 2) return;
    const from = group.indexOf(card);
    return {handle,card,all,group,from,to:from};
  }

  function commit({all,card,group,from,to}, keyboard) {
    if (from === to || !card.isConnected || blocked()) return;
    const dest = all.indexOf(group[to]);
    all.splice(all.indexOf(card),1);
    all.splice(dest,0,card);
    save(all.map(el => Number(el.dataset.id)), keyboard ? card.dataset.id : null);
  }

  list.addEventListener('keydown', e => {
    if (!e.target.matches('.grip') || !e.altKey || !['ArrowUp','ArrowDown'].includes(e.key)) return;
    e.preventDefault();
    if (drag || blocked()) return;
    const s = startState(e.target);
    if (!s) return;
    s.to = clamp(s.from + (e.key === 'ArrowUp' ? -1 : 1),0,s.group.length-1);
    commit(s,true);
  });

  function begin(handle,id,y,held = false) {
    if (drag || blocked() || !handle.isConnected) return false;
    const s = startState(handle);
    if (!s) return false;
    try {
      handle.setPointerCapture(id);
    } catch {
      // WebView 暂停时指针可能已经抬起。
      return false;
    }
    const rects = s.group.map(el => el.getBoundingClientRect());
    drag = {...s,rects,id,y,startY:y,scroll:feed.scrollTop,
      gap:parseFloat(getComputedStyle(list).rowGap),bounds:feed.getBoundingClientRect(),
      listTop:list.getBoundingClientRect().top};
    if (held) lift();
    return true;
  }

  function lift() {
    drag.moving = true;
    list.classList.add('reordering');
    drag.card.classList.add('sorting');
    tick();
  }

  // touch-action 在按下时已经确定。只在排序接管后阻止本次触摸滚动。
  list.addEventListener('touchmove',e => {
    if (drag?.moving && e.cancelable) e.preventDefault();
  },{passive:false});
  list.addEventListener('contextmenu',e => {
    if (drag) e.preventDefault();
  });
  list.addEventListener('wheel',e => {
    if (drag && !e.ctrlKey) e.preventDefault();
  },{passive:false});

  function position(s) {
    const {from,group,card,rects,gap} = s;
    const r = rects[from], delta = s.y - s.startY + feed.scrollTop - s.scroll;
    const dy = clamp(delta,rects[0].top-r.top,rects.at(-1).bottom-r.bottom);
    card.style.translate = '0 ' + dy + 'px';
    let dest = from;
    // 向上看顶边，向下看底边。相邻卡片即使多行、不同高度也只越过一次中线。
    while (dest > 0 && r.top + dy < rects[dest-1].top + rects[dest-1].height/2) dest--;
    while (dest < group.length-1 && r.bottom + dy > rects[dest+1].top + rects[dest+1].height/2) dest++;
    if (dest === s.to && s.marked) return;
    s.marked = true;
    const top = dest <= from ? rects[dest].top : rects[dest].bottom - r.height;
    list.style.setProperty('--slot-top',(top-s.listTop)+'px');
    list.style.setProperty('--slot-height',r.height+'px');
    s.to = dest;
    group.forEach((el,i) => {
      if (el === card) return;
      const shift = i >= dest && i < from ? 1 : i > from && i <= dest ? -1 : 0;
      el.style.translate = '0 ' + shift*(r.height+gap) + 'px';
    });
  }

  function tick() {
    const s = drag;
    if (!s || !s.moving) return;
    const {top,bottom} = s.bounds;
    const distance = feed.scrollTop - s.scroll;
    const up = s.rects[0].top - distance < top;
    const down = s.rects.at(-1).bottom - distance > bottom;
    // 起点本身在边缘时，只在继续朝该边移动时触发滚动。
    const lower = Math.max(bottom-40,s.startY), upper = Math.min(top+40,s.startY);
    const speed = down && s.y > lower ? s.y-lower : up && s.y < upper ? s.y-upper : 0;
    if (speed) feed.scrollTop += clamp(speed/4,-10,10);
    position(s);
    frame = requestAnimationFrame(tick);
  }

  function move(e) {
    if (e.pointerId !== drag?.id) return;
    drag.y = e.clientY;
    if (!drag.moving && Math.abs(drag.y-drag.startY) >= 4) lift();
  }

  function finish(e, drop = false) {
    if (!drag || (e && e.pointerId !== drag.id)) return;
    if (drop) move(e);
    const s = drag;
    drag = null;
    cancelAnimationFrame(frame);
    if (s.handle.hasPointerCapture(s.id)) s.handle.releasePointerCapture(s.id);
    if (!s.moving) return;
    if (drop) position(s);
    list.classList.remove('reordering');
    list.style.removeProperty('--slot-top');
    list.style.removeProperty('--slot-height');
    s.card.classList.remove('sorting');
    for (const el of s.group) el.style.removeProperty('translate');
    if (drop) commit(s,false);
  }
  window.addEventListener('pointermove',move);
  window.addEventListener('pointerup',e => finish(e,true));
  window.addEventListener('pointercancel',e => finish(e));
  list.addEventListener('lostpointercapture',e => {
    // 触摸隐式捕获从正文子元素移交到卡片时，也会触发一次 lost。
    if (e.target === drag?.handle) finish(e);
  });
  for (const name of ['blur','resize']) window.addEventListener(name,() => finish());
  window.addEventListener('keydown', e => {
    if (!drag) return;
    if (e.key === 'Escape') finish();
    e.preventDefault();
    e.stopPropagation();
  },true);
  window.addEventListener('pointerdown',e => {
    if (drag && drag.id !== e.pointerId) finish();
  },true);
  return {active:() => !!drag, blocked, begin, cancel:() => finish()};
}
