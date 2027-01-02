'use strict';

function bindRowDrag(feed,kind,guard = ()=>{}) {
  let dragging = null;
  // 拖动只平移行，不移动持有指针捕获的节点。松手后一次性提交整个顺序。
  function startDrag(e, rows, row, grip, commit) {
    if (dragging) return;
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
      while (to > 0 && center <= offsets[to-1]+items[to-1].offsetHeight/2) to--;
      while (to < items.length-1 && center >= offsets[to+1]+items[to+1].offsetHeight/2) to++;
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
      rows.classList.remove(kind+'-dragging');
      row.classList.remove(kind+'-floating');
      items.forEach(el=>el.style.removeProperty('transform'));
      if (save && to !== from && row.isConnected) commit(to);
      guard();
    }
    dragging = () => finish();
    grip.setPointerCapture(pointer);
    rows.classList.add(kind+'-dragging');
    row.classList.add(kind+'-floating');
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
    if (feed.matches('dialog')) listen(feed,'close',dragging);
    tick();
  }
  return {start:startDrag, active:()=>!!dragging, cancel:()=>dragging?.()};
}

function bindCategoryOrder(dialog,locked,save) {
  const rows = dialog.querySelector('#custom-categories');
  const drag = bindRowDrag(dialog,'category');
  function reorder(row,to) {
    const ids = Array.from(rows.children,el=>Number(el.dataset.id));
    const id = Number(row.dataset.id);
    const from = ids.indexOf(id);
    if (from < 0 || from === to || to < 0 || to >= ids.length) return;
    ids.splice(from,1);
    ids.splice(to,0,id);
    save(ids,id);
  }
  rows.addEventListener('pointerdown',e=>{
    const grip = e.target.closest('.category-grip');
    if (!grip || e.button || !e.isPrimary || locked() || drag.active()) return;
    e.preventDefault();
    grip.focus({preventScroll:true});
    const row = grip.closest('li');
    drag.start(e,rows,row,grip,to=>reorder(row,to));
  });
  rows.addEventListener('keydown',e=>{
    if (!e.target.matches('.category-grip') || !e.altKey ||
        !['ArrowUp','ArrowDown'].includes(e.key)) return;
    e.preventDefault();
    if (locked() || drag.active()) return;
    const row = e.target.closest('li');
    reorder(row,Array.from(rows.children).indexOf(row)+(e.key==='ArrowUp'?-1:1));
  });
}

// 导航只操作真实分类。拖动时保留 DOM 顺序，松手并成功写库后统一重绘。
function bindChipOrder(list,locked,save) {
  let drag, frame, suppress = false;
  function commit(chip,to,keyboard=false) {
    const ids = Array.from(list.querySelectorAll('.chip'),el=>Number(el.dataset.id));
    const id = Number(chip.dataset.id), from = ids.indexOf(id);
    if (from<0 || to<0 || to>=ids.length || from===to || locked()) return;
    ids.splice(from,1);
    ids.splice(to,0,id);
    save(ids,id,keyboard);
  }
  list.addEventListener('keydown',e=>{
    if (!e.altKey || !['ArrowLeft','ArrowRight'].includes(e.key) || drag) return;
    const chip = e.target.closest('.chip');
    if (!chip) return;
    e.preventDefault();
    commit(chip,[...list.children].indexOf(chip)+(e.key==='ArrowLeft'?-1:1),true);
  });
  function position() {
    const d = drag;
    const delta = d.x-d.origin+list.scrollLeft-d.scroll;
    const to = Math.max(0,Math.min(d.nodes.length-1,d.from+Math.round(delta/d.pitch)));
    d.chip.style.transform = 'translateX('+delta+'px) scale(.94)';
    if (d.to===to) return;
    d.to = to;
    d.nodes.forEach((el,i)=>{
      if (el===d.chip) return;
      const shift = i>d.from && i<=to ? -1 : i<d.from && i>=to ? 1 : 0;
      el.style.transform = 'translateX('+shift*d.pitch+'px)';
    });
    d.marker.style.left = (to*d.pitch+(to>d.from ? d.width-3 : 0))+'px';
  }
  function scroll() {
    const d = drag;
    if (!d.chip.isConnected || !list.clientWidth) return finish();
    const box = list.getBoundingClientRect();
    const speed = Math.max(0,d.x-box.right+24)-Math.max(0,box.left+24-d.x);
    if (speed) {
      list.scrollLeft = Math.min(d.max,list.scrollLeft+Math.max(-8,Math.min(8,speed*.32)));
      position();
    }
    frame = requestAnimationFrame(scroll);
  }
  function finish(drop=false) {
    const d = drag;
    if (!d) return;
    drag = null;
    cancelAnimationFrame(frame);
    if (d.chip.hasPointerCapture(d.id)) d.chip.releasePointerCapture(d.id);
    if (!d.marker) return;
    d.marker.remove();
    list.classList.remove('dragging');
    d.chip.classList.remove('chip-lift');
    d.nodes.forEach(el=>el.style.removeProperty('transform'));
    suppress = true;
    if (drop) commit(d.chip,d.to);
  }
  list.addEventListener('pointerdown',e=>{
    suppress = false;
    const chip = e.target.closest('.chip');
    if (!chip || drag || locked() || e.button || !e.isPrimary) return;
    const nodes = [...list.children];
    const width = chip.getBoundingClientRect().width;
    drag = {chip,nodes,from:nodes.indexOf(chip),id:e.pointerId,origin:e.clientX,
      scroll:list.scrollLeft,max:list.scrollWidth-list.clientWidth,width,
      pitch:width+parseFloat(getComputedStyle(list).columnGap)};
    chip.setPointerCapture(e.pointerId);
  });
  list.addEventListener('pointermove',e=>{
    if (drag?.id!==e.pointerId) return;
    if (!(e.buttons&1)) return finish();
    drag.x = e.clientX;
    if (!drag.marker) {
      if (Math.abs(drag.x-drag.origin)<7) return;
      list.classList.add('dragging');
      drag.chip.classList.add('chip-lift');
      drag.marker = document.createElement('i');
      drag.marker.className = 'chip-insertion';
      list.append(drag.marker);
      frame = requestAnimationFrame(scroll);
    }
    position();
  });
  list.addEventListener('click',e=>{
    if (suppress && e.detail) { e.preventDefault(); e.stopImmediatePropagation(); }
  },true);
  list.addEventListener('pointerup',e=>{
    if (drag?.id!==e.pointerId) return;
    const box = list.getBoundingClientRect();
    // 横向越界仍可滚到首尾；纵向放到聚合视图或卡片区则取消。
    finish(e.clientY>=box.top && e.clientY<=box.bottom);
  });
  for (const name of ['pointercancel','lostpointercapture'])
    list.addEventListener(name,e=>{ if (drag?.id===e.pointerId) finish(); });
  for (const name of ['blur','resize']) window.addEventListener(name,()=>finish());
  window.addEventListener('keydown',e=>{
    if (!drag || e.key!=='Escape') return;
    e.preventDefault();
    e.stopPropagation();
    finish();
  },true);
}
