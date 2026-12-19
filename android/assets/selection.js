(() => {
  const elementOf = node => node?.nodeType===1 ? node : node?.parentElement;
  const scopeOf = node => elementOf(node)?.closest('#reader-scroll,.brief-card');
  const tools = document.createElement('div');
  tools.id = 'selection-tools';
  tools.hidden = true;
  tools.setAttribute('role','group');
  tools.setAttribute('aria-label','选中文字');
  document.body.append(tools);
  function button(id, label, parent = tools) {
    const element = document.createElement('button');
    element.id = 'selection-' + id;
    element.type = 'button';
    element.textContent = label;
    parent.append(element);
    return element;
  }
  const copy = button('copy','复制'), translate = button('translate','翻译');
  const speak = button('speak','朗读'), stop = button('stop','停止');
  const status = document.createElement('span');
  status.setAttribute('role','status');
  tools.append(status);
  const result = document.createElement('section');
  result.id = 'selection-result';
  result.hidden = true;
  result.setAttribute('aria-label','选区翻译');
  const translated = document.createElement('div');
  translated.id = 'selection-result-text';
  translated.setAttribute('aria-live','polite');
  result.append(translated);
  const copyResult = button('result-copy','复制译文',result);
  const close = button('result-close','关闭',result);
  tools.append(result);
  let selected = '', token = '', counter = 0, revision = 0, range, scope, heading, frame, touch = false;
  const bound=(value,low,high)=>Math.min(Math.max(value,low),Math.max(low,high));
  // Use the moving end of the selection instead of the centre of a long paragraph.
  function place() {
    if (tools.hidden || !selected || !scope?.isConnected) return;
    const sel=window.getSelection();
    if (!sel.rangeCount || sel.isCollapsed) return;
    const focus=document.createRange();
    focus.setStart(sel.focusNode,sel.focusOffset);focus.collapse(true);
    let box=focus.getBoundingClientRect();
    if (!box.height || heading) box=sel.getRangeAt(0).getBoundingClientRect();
    const scroll=scope.closest('#reader-scroll,.feed-list'), clip=scroll.getBoundingClientRect();
    const bottom=(scroll.classList.contains('with-inline') ? clip.bottom : innerHeight)-6;
    const off=box.bottom<clip.top || box.top>clip.bottom;
    tools.style.visibility=off && !token ? 'hidden':'visible';
    const x=box.left+box.width/2, gap=touch ? 24 : 9;
    const h=tools.offsetHeight, w=tools.offsetWidth;
    const above=box.top-h-10, below=box.bottom+gap;
    const y=bound((touch && below+h<=bottom || above<6) ? below : above,6,bottom-h);
    tools.style.left=bound(x-w/2,6,innerWidth-w-6)+'px';
    tools.style.top=y+'px';
    if (!result.hidden) {
      const height=result.offsetHeight;
      const after=Math.max(y+h,box.bottom)+7, before=Math.min(y,box.top)-height-7;
      const top=after+height<=bottom ? after : before>=6 ? before : y<bottom/2 ? y+h+6 : y-height-6;
      result.style.left=bound(x-result.offsetWidth/2,6,innerWidth-result.offsetWidth-6)+'px';
      result.style.top=bound(top,6,bottom-height)+'px';
    }
  }
  function queuePlacement() {
    if (frame || tools.hidden) return;
    frame=requestAnimationFrame(()=>{frame=0;place();});
  }
  document.addEventListener('scroll',queuePlacement,true);
  window.addEventListener('resize',queuePlacement);
  if (window.ResizeObserver) {
    const observer=new ResizeObserver(queuePlacement);
    observer.observe(tools);observer.observe(result);
  }
  let press;
  document.addEventListener('pointerdown',e=>{
    if (tools.contains(e.target)) return;
    touch=e.pointerType==='touch';
    const title=e.target.closest('.card-title,#reader-title');
    if (!title || !touch) return;
    press={x:e.clientX,y:e.clientY,timer:setTimeout(()=>{
      if (title.isConnected && title.closest('.page.active')) {
        const selection=window.getSelection(),r=document.createRange();
        r.selectNodeContents(title);selection.removeAllRanges();selection.addRange(r);update();
      }
    },420)};
  },true);
  function cancelPress(){if(press){clearTimeout(press.timer);press=null;}}
  document.addEventListener('pointermove',e=>{if(press && Math.hypot(press.x-e.clientX,press.y-e.clientY)>9) cancelPress();},true);
  for (const event of ['pointerup','pointercancel']) document.addEventListener(event,cancelPress,true);
  document.addEventListener('contextmenu',e=>{
    if (selected && scope?.contains(e.target)) {e.preventDefault();queuePlacement();}
  });
  function dismiss() {
    revision++;
    result.hidden = true;
    translated.textContent = '';
    translate.disabled = false;
    translate.removeAttribute('aria-busy');
  }
  close.onclick = dismiss;

  function update() {
    const selection = window.getSelection();
    scope=scopeOf(selection.anchorNode);
    const valid=scope?.closest('.page.active') && scopeOf(selection.focusNode)===scope && !selection.isCollapsed;
    const text = valid ? selection.toString().trim() : '';
    heading=valid && elementOf(selection.anchorNode)?.closest('.card-title,#reader-title');
    if (heading && !heading.contains(selection.focusNode)) heading=null;
    if (text !== selected || (text && (range.anchor !== selection.anchorNode ||
        range.start !== selection.anchorOffset || range.focus !== selection.focusNode || range.end !== selection.focusOffset))) {
      dismiss();
      selected = text;
      range = text && {anchor:selection.anchorNode,start:selection.anchorOffset,focus:selection.focusNode,end:selection.focusOffset};
    }
    tools.hidden = !selected && !token;
    copy.hidden = !selected;
    translate.hidden = !selected;
    speak.hidden = !selected || !!token;
    stop.hidden = !token;
    if (tools.hidden) status.textContent = '';
    if (!selected) tools.style.visibility='visible';
    queuePlacement();
  }
  // Keep both selection handles while tapping our controls. Native copy still works.
  tools.addEventListener('pointerdown', event => event.preventDefault());
  document.addEventListener('selectionchange', update);
  window.readingSelectionActive=()=>{
    update();
    if (!selected) return false;
    touch=true;
    queuePlacement();
    return true;
  };
  function copyText(button, text, label) {
    if (!text) return;
    button.textContent = window.Native.copySelection(text) ? '✓' : '复制失败';
    clearTimeout(button.feedback);
    button.feedback = setTimeout(() => {button.textContent = label;}, 1200);
  }
  copy.onclick = () => copyText(copy,selected,'复制');
  copyResult.onclick = () => copyText(copyResult,translated.textContent,'复制译文');
  translate.onclick = async () => {
    update();
    if (!selected || translate.disabled) return;
    const request = ++revision;
    translate.disabled = true;
    translate.setAttribute('aria-busy','true');
    result.hidden = false;
    translated.textContent = '翻译中…';
    copyResult.hidden = true;
    try {
      const value = await window.translateSelected(selected,scope,heading);
      update();
      if (request !== revision) return;
      if (!value) return dismiss();
      if (heading) {window.getSelection().removeAllRanges();update();return dismiss();}
      translated.textContent = value;
      translated.scrollTop = 0;
      copyResult.hidden = false;
      queuePlacement();
    } catch (error) {
      update();
      if (request === revision) translated.textContent = error.message || '翻译未完成';
    } finally {
      if (request === revision) {
        translate.disabled = false;
        translate.removeAttribute('aria-busy');
      }
    }
  };
  window.selectionSpeechState = (id, state) => {
    if (id !== token) return;
    if (state === 'done' || state === 'unavailable') token = '';
    status.textContent = state === 'unavailable' ? '请安装对应的离线语音包' : '';
    update();
  };
  speak.onclick = () => {
    if (!selected || token) return;
    token = String(++counter);
    status.textContent = '';
    window.Native.readSelection(selected, token);
    update();
  };
  stop.onclick = () => {
    if (token) window.Native.stopReading();
    token = '';
    update();
  };
  window.stopSelectionSpeech = () => {
    cancelPress();
    dismiss();
    range = null;
    if (token) window.Native.stopReading();
    token = '';
    if (selected) window.getSelection().removeAllRanges();
    selected = '';
    tools.hidden = true;
    status.textContent = '';
  };
  document.addEventListener('visibilitychange', () => { if (document.hidden) window.stopSelectionSpeech(); });
})();
