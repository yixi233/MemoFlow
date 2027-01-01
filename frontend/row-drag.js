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
