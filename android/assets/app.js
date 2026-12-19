(function () {
  'use strict';
  const clamp = (n, a, b) => Math.max(a, Math.min(b, n));
  function layoutFor(height, zoom, locked) {
    const scale = clamp(Number(zoom) || 100, 70, 130) / 100;
    const card = locked ? Math.max(1, Math.min(132, Math.floor(height / 5))) : Math.round(126 * scale);
    const pad = card < 44 ? 0 : card < 75 ? 2 : card < 90 ? 5 : 6;
    const gap = card < 60 ? 1 : card < 75 ? 2 : 4;
    const actionHeight = card < 44 ? 10 : card < 60 ? 14 : card < 75 ? 18 : card < 100 ? 22 : 26;
    const actionSize = Math.min(card < 60 ? 9 : 12, Math.max(8,11*scale));
    const summaryLines = card >= 105 ? 2 : 1, titleLines = card >= 145 ? 2 : 1;
    const budget = card - pad*2 - gap*2 - actionHeight - 1;
    // Keep line counts independent of zoom so text scales monotonically.
    const summaryCap = Math.min(15, Math.max(7, budget / (summaryLines*1.45 + titleLines*1.38*1.22)));
    const summary = Math.min(summaryCap,Math.max(8,13*scale));
    const titleCap = (budget-summaryCap*1.45*summaryLines)/(1.38*titleLines);
    const title = Math.min(titleCap, Math.max(9,17*scale));
    return {card,pad,gap,title,titleLine:title*1.38,titleLines,summary,summaryLine:summary*1.45,summaryLines,actionHeight,actionSize};
  }
  function createReaderWheelGate() {
    let lastTime=-Infinity, edgeAtStart=false, direction=0, spent=false, distance=0, blockedUntil=0;
    return {
      reset(){lastTime=-Infinity;edgeAtStart=false;direction=0;spent=false;distance=0;blockedUntil=0;},
      consume({now,deltaY,deltaX=0,deltaMode=0,atBottom,atTop=false,modified=false}){
        if(!Number.isFinite(now)||!Number.isFinite(deltaY)||modified)return 0;
        const step=Math.sign(deltaY),atEdge=step<0?atTop:atBottom;
        if(now-lastTime>=320){edgeAtStart=atEdge&&now>=blockedUntil;direction=step;spent=false;distance=0;}
        lastTime=now;
        if(!step||direction!==step||Math.abs(deltaX)>Math.abs(deltaY)){spent=true;return 0;}
        if(!atEdge){edgeAtStart=false;return 0;}
        if(!edgeAtStart||spent||now<blockedUntil)return 0;
        distance+=Math.abs(deltaY)*(deltaMode===1?16:deltaMode===2?48:1);
        if(distance<48)return 0;
        spent=true;blockedUntil=now+600;return step;
      }
    };
  }
  function requestTimeout(action, generationActive = false) {
    // Ten serial completions plus source/comment fetches can exceed three minutes.
    if (['fetch','article','translate','summarize'].includes(action) || generationActive) return 30 * 60 * 1000;
    if (['ensureSummary','aiComments','translateSelection','translateTitle'].includes(action)) return 5 * 60 * 1000;
    return 180000;
  }
  function sourceView(item, full) {
    const source=item.sourceText || '', available=!!source && source!==item.summary && !item.directText;
    const bilingual=!!item.translationTail && source.startsWith(item.summary);
    const expanded=available && full, swap=!item.englishOriginal;
    return {available,expanded,hideSummary:expanded && swap,tail:expanded && bilingual,
      label:expanded?(swap?'返回简报':'收起来源正文'):bilingual?'展开后文和翻译':'展开来源正文',
      body:expanded?(bilingual?source.slice(item.summary.length).trimStart():source):''};
  }
  function impactView(value) {
    if (!value || !['event','reading'].every(key=>Number.isInteger(value[key]) && value[key]>=0 && value[key]<=5 &&
        typeof value[key+'_reason']==='string' && value[key+'_reason'].trim())) return null;
    return {label:'现实影响 '+value.event+'/5　·　阅读影响 '+value.reading+'/5',
      event:value.event_reason, reading:value.reading_reason};
  }
  if (typeof module === 'object' && module.exports) module.exports = {layoutFor,createReaderWheelGate,requestTimeout,sourceView,impactView};
  if (typeof document === 'undefined') return;
  const $ = id => document.getElementById(id);
  const root = document.documentElement;
  const snapshot = {settings: {}, keyStatus: {}, sources: [], messages: []};
  let page = 'home', previousPage = 'home', readerId = null, readerQueue = [], listReturn = null;
  let zoom = 100, readerZoom = 100, locked = true, requestNumber = 0, activeFetch = false, chatBusy = false;
  let zoomTimer = null, toastTimer = null, proposal = null;
  let sourceExpanded = false, nextAutoRefresh = 0, touchStartY = null, inline = null;
  const editing = new Set(), cards = new Map();
  let articles = new Map();
  let renderedPage = null, loadedArticle = null, filter = "", shuffledDuringFetch = false, changingHistory = false;
  const commentsOpen=new Set(), commentsPending=new Set(), commentReturn=new Map(), commentOrder=new Map();
  const pending = new Map();
  const readerWheel = createReaderWheelGate();
  const feedbackTimers = new WeakMap();
  const menuSaving = new Set();
  const themes = new Set(['desk','sky','stars','plain']);
  let themeChoice = null, themeRevision = 0;
  let chatDraft = null, chatFrame = null, chatReturn = null, menuArticleId = null;
  let lastPointerType='',lastPointerAt=-Infinity;
  const interruptedChats = [];
  try { locked = localStorage.getItem('zhigeng-fit-five') !== 'false'; } catch (_) {}
  try {const saved=localStorage.getItem('zhigeng-theme');if(themes.has(saved))themeChoice=saved;} catch (_) {}
  function applyTheme(value) {
    const theme=themes.has(value)?value:'desk';root.dataset.theme=theme;$('theme-select').value=theme;
    const colors={desk:'#f4eddf',sky:'#dff3ff',stars:'#0a1429',plain:'#ffffff'};
    document.querySelector('meta[name="theme-color"]').content=colors[theme];
    try{if(window.Native&&typeof window.Native.appearance==='function')window.Native.appearance(theme);}catch(_){}
  }
  function chooseTheme(value) {
    if(!themes.has(value))return;
    const revision=++themeRevision;themeChoice=value;applyTheme(value);let localSaved=false;
    try{localStorage.setItem('zhigeng-theme',value);localSaved=true;}catch(_){}
    $('theme-status').textContent='◌';$('theme-status').className='state-busy';$('theme-status').setAttribute('aria-label','正在保存主题');
    rpc('saveSettings',{theme:value}).then(()=>{if(revision!==themeRevision)return;snapshot.settings.theme=value;$('theme-status').textContent='✓';$('theme-status').className='state-success';$('theme-status').setAttribute('aria-label','主题已保存');})
      .catch(()=>{if(revision!==themeRevision)return;$('theme-status').textContent='!';$('theme-status').className='state-error';$('theme-status').setAttribute('aria-label','主题保存未完成');failure(new Error(localSaved?'主题保存在本机，设置同步未完成':'主题暂未保存，请重试'));});
  }
  applyTheme(themeChoice||'desk');
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = String(text);
    return node;
  }
  function rpc(action, args = {}, onDelta = null) {
    return new Promise((resolve, reject) => {
      if (!window.Native || typeof window.Native.request !== 'function') return reject(new Error('请在知更简报安卓应用中使用此功能。'));
      const id = String(++requestNumber);
      const timer = setTimeout(() => {pending.delete(id); reject(new Error('请求用时较长，请稍后查看结果。'));}, requestTimeout(action,activeFetch));
      pending.set(id, {action, resolve, reject, timer, onDelta});
      try {window.Native.request(id, action, JSON.stringify(args));}
      catch (error) {clearTimeout(timer); pending.delete(id); reject(error);}
    });
  }
  window.nativeResult = function (id, payload) {
    const entry = pending.get(String(id));
    if (!entry) return;
    pending.delete(String(id)); clearTimeout(entry.timer);
    try {
      const result = typeof payload === 'string' ? JSON.parse(payload) : payload;
      if (!result || result.ok !== true) throw new Error(result && result.error || '这次操作未完成，请重试。');
      entry.resolve(result.data);
    } catch (error) {entry.reject(error);}
  };
  window.nativeChatDelta = function (id, text) {
    const entry = pending.get(String(id));
    if (entry && entry.action === 'chat' && entry.onDelta && typeof text === 'string') entry.onDelta(text);
  };
  window.nativeBrief = function (id, data) {
    const entry = pending.get(String(id));
    if (!entry || entry.action !== 'fetch' || !entry.onDelta) return;
    entry.onDelta(typeof data === 'string' ? JSON.parse(data) : data);
  };
  function toast(message, duration = 4600) {
    clearTimeout(toastTimer); $('notice').textContent = String(message); $('notice').hidden = false;
    toastTimer = setTimeout(() => {$('notice').hidden = true;}, duration);
  }
  function failure(error) {toast(error && error.message || '操作未完成，请重试。', 6500);}
  function issueNotice(message) {return typeof message==='string'&&/(失败|无法|暂不可用|暂未|未能|未找到|请先|格式无效|没有可用|未完成|连接中断|不可读)/.test(message);}
  function feedback(button,state) {
    if(!button)return;clearTimeout(feedbackTimers.get(button));
    button.classList.remove('is-busy','is-success','is-error');button.classList.add('is-'+state);
    button.disabled=state==='busy';button.setAttribute('aria-busy',String(state==='busy'));
    if(state!=='busy')feedbackTimers.set(button,setTimeout(()=>button.classList.remove('is-'+state),1800));
  }
  async function controlled(button,action) {
    if(button.disabled)return;feedback(button,'busy');
    try{const data=await action();feedback(button,issueNotice(data&&data.notice)?'error':'success');return data;}
    catch(error){feedback(button,'error');failure(error);}
  }
  function dateLabel(value) {
    if (!value) return '';
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return String(value).slice(0, 16);
    return (parsed.getMonth() + 1) + '月' + parsed.getDate() + '日';
  }
  function matches(item) {
    if (!filter) return true;
    if (filter === 'read' || filter === 'unread') return !!item.read === (filter === 'read');
    return item.category === filter;
  }
  function itemsForView() {
    return [...articles.values()].filter(i => !i.deleted && !i.dismissed && (page === 'saved' ? i.saved : matches(i)));
  }
  function setFilter(value) {
    filter = value;
    $('feed-filter').value = value;
    $('feed-filter').classList.toggle('active', !!value);
    renderedPage = null;
    showPage('home');
    $('feed-list').scrollTop = 0;
  }
  function currentArticle() {
    const item = articles.get(readerId);
    return item && loadedArticle && loadedArticle.id === readerId ? {...item, ...loadedArticle} : item;
  }
  function applyLayout() {
    $('zoom').value = String(zoom); $('zoom-label').textContent = zoom + '%';
    $('zoom-out').disabled = zoom <= 70; $('zoom-in').disabled = zoom >= 130;
    $('fit-five').classList.toggle('active', locked); $('fit-five').setAttribute('aria-pressed', String(locked));
    $('fit-five').textContent = locked ? '至少5条' : '自由字号';
    // Opening a card reserves a bottom toolbar. Keep the other cards at their
    // original height so the saved scroll anchor doesn't move with the toolbar.
    const height = $('feed-page').clientHeight;
    if (height > 0) {
      const l = layoutFor(height, zoom, locked);
      for (const [key, value] of Object.entries({'card-height':l.card, 'card-pad':l.pad, 'card-gap':l.gap, 'title-size':l.title, 'title-line':l.titleLine, 'summary-size':l.summary, 'summary-line':l.summaryLine,'action-height':l.actionHeight,'action-size':l.actionSize})) root.style.setProperty('--' + key, value + 'px');
      root.style.setProperty('--title-lines', String(l.titleLines)); root.style.setProperty('--summary-lines', String(l.summaryLines));
    }
    root.style.setProperty('--reader-size', (19 * readerZoom / 100) + 'px');
  }
  function changeZoom(value) {
    zoom = clamp(Math.round(Number(value) / 5) * 5, 70, 130); applyLayout();
    clearTimeout(zoomTimer); zoomTimer = setTimeout(() => {zoomTimer = null; rpc('saveSettings', {zoom}).then(data => {if (data && data.settings) snapshot.settings = data.settings;}).catch(failure);}, 450);
  }
  function rememberList() {
    const list = $('feed-list'), top = list.getBoundingClientRect().top;
    const rows = Array.from(list.children);
    const anchor = rows.find(n => n.getBoundingClientRect().bottom > top + 2);
    return {scroll:list.scrollTop, id:anchor && anchor.dataset.id, offset:anchor ? anchor.getBoundingClientRect().top - top : 0, order: rows.map(row=>row.dataset.id)};
  }
  function restoreList(state) {
    if (!state) return;
    requestAnimationFrame(() => {
      const list = $('feed-list');
      const ids = state.order || [], originalIndex = ids.indexOf(state.id);
      let anchorId = state.preferredId || state.id;
      if (!cards.has(anchorId)) anchorId = ids.slice(originalIndex + 1).find(id => cards.has(id)) || ids.slice(0,originalIndex).reverse().find(id => cards.has(id));
      const anchor = cards.get(anchorId);
      if (anchor) list.scrollTop += anchor.getBoundingClientRect().top - list.getBoundingClientRect().top - (anchorId === state.preferredId ? state.preferredOffset : state.offset);
      else list.scrollTop = state.scroll;
    });
  }
  function cardIcon(name) {
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
    const paths={save:'m12 2 3.1 6.3 6.9 1-5 4.9 1.2 6.9L12 17.8l-6.2 3.3L7 14.2 2 9.3l6.9-1z',comments:'M12 3C6.5 3 2 6.6 2 11c0 3 2 5.6 5 7l-1 4 5-3h1c5.5 0 10-3.6 10-8S17.5 3 12 3z',share:'m14 3 8 7-8 7v-4C7 13 4 16 2 21c0-9 4-13 12-13z',more:'M5 10a2 2 0 1 0 0 4 2 2 0 0 0 0-4m7 0a2 2 0 1 0 0 4 2 2 0 0 0 0-4m7 0a2 2 0 1 0 0 4 2 2 0 0 0 0-4'};
    const path=document.createElementNS('http://www.w3.org/2000/svg','path');path.setAttribute('d',paths[name]||paths.more);svg.append(path);return svg;
  }
  function closeTools(){if($('tools-dialog').open)$('tools-dialog').close();}
  function menuArticle(){const item=articles.get(menuArticleId);return item&&!item.deleted&&!item.dismissed?item:null;}
  function menuQueue(){return $('reader-page').classList.contains('active')&&readerId===menuArticleId?readerQueue:itemsForView().map(item=>String(item.id));}
  function syncToolsState(){
    const item=menuArticle(),reading=$('reader-page').classList.contains('active');
    $('card-menu').hidden=!item;
    $('menu-back').hidden=!reading;
    if(item){
      const queue=menuQueue(),index=queue.indexOf(menuArticleId);
      $('card-menu-title').textContent=item.title||'当前简报';$('card-menu-original').disabled=!item.url;
      $('card-menu-share').disabled=!item.url;$('card-menu-save').textContent=item.saved?'取消收藏':'收藏简报';
      $('card-menu-comments').textContent='评论 '+commentCount(item); $('card-menu-save').setAttribute('aria-pressed',String(!!item.saved));$('card-menu-edit').disabled=editing.has(menuArticleId);$('card-menu-edit').hidden=!!item.directText;
      $('card-menu-save').disabled=menuSaving.has(menuArticleId);$('card-menu-save').classList.toggle('is-busy',menuSaving.has(menuArticleId));$('card-menu-save').setAttribute('aria-busy',String(menuSaving.has(menuArticleId)));
      $('menu-previous').disabled=index<=0;$('menu-next').disabled=index<0||index>=queue.length-1;
    }
    $('menu-reader-zoom').hidden=!reading;
  }
  function openTools(item){
    if(item===undefined)item=$('reader-page').classList.contains('active')?currentArticle():null;
    const nextId=item?String(item.id):null;
    if(nextId!==menuArticleId){const button=$('card-menu-save');clearTimeout(feedbackTimers.get(button));button.classList.remove('is-success','is-error');}
    menuArticleId=nextId;syncToolsState();
    if(!$('tools-dialog').open)$('tools-dialog').showModal();$('tools-dialog').scrollTop=0;
  }
  function openCardMenu(item){openTools(item);}
  function menuRead(item){if(item&&(!$('reader-page').classList.contains('active')||readerId!==String(item.id)))openArticle(item.id);}
  function menuNavigate(step){const item=menuArticle(),queue=menuQueue(),next=item&&queue[queue.indexOf(String(item.id))+step];closeTools();if(next)openArticle(next,$('reader-page').classList.contains('active')&&readerId===String(item.id));}
  function contextMenu(event){
    const target=event.target instanceof Element?event.target:null;if(!target)return;
    if(target.closest('input,textarea,select,[contenteditable]:not([contenteditable="false"]),dialog'))return;
    if(window.getSelection()&&!window.getSelection().isCollapsed)return;
    if(event.pointerType==='touch'||(lastPointerType==='touch'&&performance.now()-lastPointerAt<900))return;
    event.preventDefault();
    const card=target.closest('.brief-card'),item=card?articles.get(card.dataset.id):undefined;
    openTools(item);
  }
  function shareArticle(item){if(!item.url)return toast('这条简报没有可分享的原文链接');rpc('share',{title:item.title||'简报',url:item.url}).catch(failure);}
  async function mark(item, patch) {
    const id = String(item.id);
    await rpc('mark', {id, ...patch});
    const current = articles.get(id);
    if (!current) return;
    Object.assign(current, patch);
    const card = cards.get(id);
    if (card && patch.read) {
      card.classList.add('read');
      card.setAttribute('aria-label', '已读，' + current.title);
    }
    if (patch.saved !== undefined) {
      if (renderedPage === 'saved') {
        renderedPage = null;
        if ($('feed-page').classList.contains('active')) renderFeed(true);
      } else if (card) {
        const button = card.querySelector('.card-save');
        button.setAttribute('aria-pressed', String(current.saved));
        button.querySelector('span').textContent = current.saved ? '已收藏' : '收藏';
      }
      if (readerId === id) $('reader-save').textContent = current.saved ? '已收藏 ◇' : '收藏 ◇';
      if (menuArticleId === id) syncToolsState();
    }
  }
  function renderFeed(keepPosition) {
    if (renderedPage === page) { applyLayout(); return; }
    const state = keepPosition ? rememberList() : null;
    const previous = inline;
    if (previous) collapseInline(false);
    renderedPage = page; cards.clear();
    const items = itemsForView();
    $('feed-count').textContent = (page === 'saved' ? '收藏 ' : '') + items.length + ' 条 · 读后留原位';
    $('feed-empty').hidden = items.length > 0; $('feed-list').hidden = items.length === 0;
    $('empty-message').textContent = page === 'saved' ? '读到值得留存的内容，点一下“收藏”。' : filter ? '没有符合筛选条件的简报。' : '获取第一份简报，重要变化会慢慢留在这里。';
    $('empty-fetch').hidden = page === 'saved';
    $('feed-list').replaceChildren();
    const fragment = document.createDocumentFragment();
    for (const item of items) fragment.append(makeCard(item));
    $('feed-list').append(fragment); applyLayout(); requestAnimationFrame(applyLayout);
    if (previous && page===previous.page && keepPosition && cards.has(previous.id)) {
      expandInline(cards.get(previous.id), previous);
    }
    if (state) restoreList(state);
  }
  function makeCard(item) {
      const row = el('article', 'brief-card' + (item.read ? ' read' : ''));
      row.dataset.id = String(item.id); row.setAttribute('role', 'listitem'); row.tabIndex = 0;
      row.setAttribute('aria-label', (item.read ? '已读，' : '') + item.title);
      const summaryWrap=el('div','card-summary-wrap'),summary=el('p','card-summary');
      const author=item.author||item.source||'简报';summary.append(el('span','card-author',author+(item.sourceScope==='excerpt'?' · 节选':'')+'：'),document.createTextNode(item.summary||'展开阅读'));
      const expand=el('button','read-full','阅读全文⌄');
      expand.setAttribute('aria-expanded','false');
      expand.onclick=event=>{event.stopPropagation();if(inline?.row===row) collapseInline();else expandInline(row);};
      summaryWrap.onclick=event=>{event.stopPropagation();if(!window.getSelection()?.toString()) expandInline(row);};
      summaryWrap.append(summary,expand);
      const actions=el('div','card-actions');
      const action=(name,label,handler,primary=false)=>{const button=el('button',(primary?'card-primary ':'')+'card-'+name);button.type='button';button.setAttribute('aria-label',label);button.append(cardIcon(name),el('span','',label));button.addEventListener('click',event=>{event.stopPropagation();handler(button);});return button;};
      const save=action('save',item.saved?'已收藏':'收藏',button=>controlled(button,()=>mark(item,{saved:!item.saved})),true);save.setAttribute('aria-pressed',String(!!item.saved));
      const down=el('button','card-down','▾');down.setAttribute('aria-label','更多简报操作');down.addEventListener('click',event=>{event.stopPropagation();openCardMenu(item);});
      actions.append(save,down,action('comments','评论',()=>toggleComments(String(item.id))),action('share','分享',()=>shareArticle(item)),action('more','更多',()=>openCardMenu(item)));
      row.append(el('h2','card-title',item.title||'简报'),summaryWrap,actions);
      row.querySelector('.card-title').title='点按进入阅读页，长按可翻译标题';
      if (item.titleTranslation) showTranslatedTitle(row,item.titleTranslation);
      const panel=el('section','inline-comments');panel.dataset.commentsId=String(item.id);panel.addEventListener('click',e=>e.stopPropagation());row.append(panel);renderCardComments(panel,item);
      row.addEventListener('click', event => {
        if (window.getSelection()?.toString() || event.target.closest('.title-translation')) return;
        if (inline?.row!==row || event.target.closest('.card-title')) openArticle(item.id);
      });
      row.addEventListener('keydown', event => {if (event.target===row&&(event.key === 'Enter' || event.key === ' ')) {event.preventDefault(); openArticle(item.id);}});
      cards.set(row.dataset.id, row);
      return row;
  }
  function showTranslatedTitle(row,text) {
    const title=row.querySelector('.card-title,#reader-title');
    let node=row.querySelector('.title-translation');
    if (!text) { node?.remove(); row.classList.remove('has-title-translation'); return; }
    if (!node) {node=el('p','title-translation');title.after(node);}
    node.textContent=text;
    row.classList.add('has-title-translation');
  }
  function prependBrief(item) {
    if (!item || !item.id || item.pendingBrief || item.deleted || !item.summary) return;
    const id = String(item.id);
    if (articles.has(id)) return;
    articles = new Map([[id, item], ...articles]);
    if (renderedPage !== 'home' || !matches(item)) return;
    const list = $('feed-list'), top = list.scrollTop, oldFirst = list.firstElementChild;
    const offset = top > 1 && oldFirst ? oldFirst.getBoundingClientRect().top : 0;
    $('feed-empty').hidden = true; list.hidden = false;
    list.prepend(makeCard(item));
    $('feed-count').textContent = cards.size + ' 条 · 读后留原位';
    if (!oldFirst) applyLayout();
    list.scrollTop = top > 1 && oldFirst ? top + oldFirst.getBoundingClientRect().top - offset : 0;
  }
  function showPage(nextPage, keepPosition = false) {
    if (!$('feed-page').hidden && nextPage!==page) window.stopSelectionSpeech?.();
    if (nextPage !== 'reader') {
      if ($('reader-page').classList.contains('active')) window.stopSelectionSpeech?.();
      page = nextPage;
    }
    const name = nextPage === 'home' || nextPage === 'saved' ? 'feed' : nextPage;
    for (const node of document.querySelectorAll('.page')) {const active = node.id === name + '-page'; node.classList.toggle('active', active); node.hidden = !active;}
    for (const node of document.querySelectorAll('.tool-nav button, [data-tab]')) node.classList.toggle('selected', (node.dataset.page || node.dataset.tab) === (nextPage === 'reader' ? previousPage : nextPage));
    if (name === 'feed') renderFeed(keepPosition);
    else if (name === 'sources') renderSources();
    else if (name === 'settings') renderSettings();
  }
  function openArticle(id, navigate = false) {
    if (!navigate) {
      readerWheel.reset();
      previousPage = page; listReturn = rememberList(); readerQueue = itemsForView().map(i => String(i.id));
      const card = cards.get(String(id));
      if (card) {listReturn.preferredId = String(id); listReturn.preferredOffset = card.getBoundingClientRect().top - $('feed-list').getBoundingClientRect().top;}
    }
    window.stopSelectionSpeech?.();
    sourceExpanded = false;
    readerId = String(id); showPage('reader'); renderReader(); $('reader-scroll').scrollTop = 0;
    const item = currentArticle();
    if (item && !item.read) mark(item,{read:true}).catch(failure);
    loadArticle(String(id)).catch(failure);
  }
  function backFromReader() {showPage(previousPage); restoreList(listReturn);}
  function readerWheelNext(event) {
    if(!$('reader-page').classList.contains('active')||!$('assistant').hidden||document.querySelector('dialog[open]'))return;
    if(event.target.closest('input,textarea,select,[contenteditable="true"],#comments-section,.comment-scroll'))return;
    const scroll=$('reader-scroll');
    const step=readerWheel.consume({now:performance.now(),deltaY:event.deltaY,deltaX:event.deltaX,deltaMode:event.deltaMode,
      atBottom:scroll.scrollHeight-scroll.clientHeight-scroll.scrollTop<=2,atTop:scroll.scrollTop<=2,modified:event.ctrlKey||event.metaKey||event.altKey||event.shiftKey});
    if(!step)return;
    const next=readerQueue[readerQueue.indexOf(readerId)+step];
    if(next){event.preventDefault();openArticle(next,true);}
  }
  async function readDetail(id) {
    const result = await rpc('article', {id});
    if (!result || !result.article || String(result.article.id) !== String(id)) return null;
    const {summary,sourceText,interpretation,englishOriginal,translation,translationTail,translationIncomplete,sourceScope,titleTranslation} = result.article;
    const item=articles.get(String(id)), card=cards.get(String(id));
    if (item && (!result.article.title || result.article.title===item.title)) {
      item.impact=result.article.impact;
      if (titleTranslation && titleTranslation!==item.titleTranslation) {
        item.titleTranslation=titleTranslation;
        if (card) showTranslatedTitle(card,titleTranslation);
      }
      if (sourceScope && (result.article.pageText || sourceScope==='excerpt')) {
        for (const field of ['appraisal','aiPrepared','sourceScope','englishOriginal','pageText','commentsStatus','appraisalGeneratedAt','directText'])
          if (field in result.article) item[field]=result.article[field];
        item.summary=summary?.slice(0,900);
        if (card) {
          card.querySelector('.card-author').textContent=(item.author||item.source||'简报')+(sourceScope==='excerpt'?' · 节选':'')+'：';
          card.querySelector('.card-summary').lastChild.nodeValue=item.summary;
          renderCommentPanels(String(id));
        }
      }
    }
    return {id, summary, directText:result.article.directText, impact:result.article.impact, sourceText:sourceText ?? summary, interpretation, englishOriginal, translation, translationTail, translationIncomplete, sourceScope};
  }
  async function loadArticle(id) {
    const detail=await readDetail(id);
    if (!detail) return;
    if (inline?.id===id) {inline.detail=detail; renderInline(inline);}
    if (readerId === String(id) && $('reader-page').classList.contains('active')) {
      // Only the detail response owns the full text. Saved/read flags stay on the list item.
      loadedArticle=detail;
      const top = $('reader-scroll').scrollTop; renderReader(); $('reader-scroll').scrollTop = top;
    }
  }
  async function editArticle(id = readerId) {
    if (!id || editing.has(String(id))) return;
    editing.add(String(id)); renderReader();feedback($('reader-summarize'),'busy');let edited=false;
    try {
      const result = await rpc('summarize', {id});
      edited=!!(result&&result.summaryEdited);
      acceptSnapshot(result);
      await loadArticle(String(id));
    } catch (error) {failure(error);}
    finally {editing.delete(String(id)); if (readerId === String(id)) {renderReader();feedback($('reader-summarize'),edited?'success':'error');}}
  }
  const translating = new Set();
  // Clone the empty reader once, before any article (possibly book-length) is loaded.
  const inlineTemplate=document.createDocumentFragment();
  for (const name of ['impact','summary','translation','interpretation','source']) inlineTemplate.append($('reader-'+name).cloneNode(true));
  for (const node of inlineTemplate.querySelectorAll('[id]')) node.id=node.id.replace('reader-','inline-');
  inlineTemplate.querySelector('#inline-source-toggle').setAttribute('aria-controls','inline-source-body');
  function collapseInline(restore=true) {
    if (!inline) return;
    const {row,panel,offset}=inline;
    inline=null;
    if (restore && commentsOpen.delete(row.dataset.id)) {
      commentReturn.delete('feed-list:'+row.dataset.id);
      renderCommentPanels(row.dataset.id);
    }
    if (!$('feed-page').hidden) window.stopSelectionSpeech?.();
    const wrap=row.querySelector('.card-summary-wrap'), button=row.querySelector('.read-full');
    button.textContent='阅读全文⌄'; button.setAttribute('aria-expanded','false');
    wrap.append(button); wrap.hidden=false;
    row.classList.remove('is-expanded');
    $('feed-list').classList.remove('with-inline');
    panel.remove();
    if (restore && row.isConnected) {
      const list=$('feed-list');
      list.scrollTop+=row.getBoundingClientRect().top-list.getBoundingClientRect().top-offset;
    }
  }
  async function expandInline(row, previous=null) {
    if (inline?.row===row) return;
    const id=row.dataset.id,item=articles.get(id),list=$('feed-list');
    if (!item) return;
    const offset=previous?.offset ?? row.getBoundingClientRect().top-list.getBoundingClientRect().top;
    if (inline) collapseInline(false);
    const button=row.querySelector('.read-full'),actions=row.querySelector('.card-actions');
    const panel=el('section','inline-reading');
    panel.append(el('p','reader-meta'),inlineTemplate.cloneNode(true));
    panel.onclick=e=>e.stopPropagation();
    const entry=inline={row,panel,id,offset,page,full:previous?.full || false, detail:previous?.detail};
    row.classList.add('is-expanded');
    list.classList.add('with-inline');
    row.querySelector('.card-summary-wrap').hidden=true;
    button.textContent='收起';button.setAttribute('aria-expanded','true');
    actions.append(button); actions.before(panel);
    $('inline-source-toggle').onclick=()=>{entry.full=!entry.full;toggleSource(entry.detail,entry.full,'inline-');};
    $('inline-translate').onclick=()=>translateArticle(entry);
    renderInline(entry);
    if (!previous) {
      const target=Math.max(0,Math.min(offset,list.clientHeight*.28));
      list.scrollTop+=row.getBoundingClientRect().top-list.getBoundingClientRect().top-target;
    }
    if (entry.detail) return;
    try {
      const detail=await readDetail(id);
      if (inline!==entry) return;
      if (!detail) throw new Error('未能读取正文，请重试');
      entry.detail=detail;
      renderInline(entry);
      if (!item.read) mark(item,{read:true}).catch(failure);
    } catch(error) { if (inline===entry) {collapseInline();failure(error);} }
  }
  function renderInline(entry) {
    const item=entry.detail || articles.get(entry.id);
    const card=articles.get(entry.id);
    entry.panel.querySelector('.reader-meta').textContent=[card.author||card.source,dateLabel(card.published),item.sourceScope==='excerpt'?'来源节选':''].filter(Boolean).join(' · ');
    entry.panel.setAttribute('aria-busy',String(!entry.detail));
    renderBody(item,entry.full,'inline-',!!entry.detail);
  }
  window.translateSelected = async (text, scope, title) => {
    const id=scope?.dataset.id || readerId;
    const item=articles.get(id);
    if (!item) return null;
    if (title && item.titleTranslation) return item.titleTranslation;
    if (!snapshot.keyStatus[snapshot.settings.provider]) { $('ai-settings').click(); return null; }
    if (Array.from(text).length > 4000) throw new Error('每次最多翻译 4000 个字符，请缩小选区');
    const response=title ? await rpc('translateTitle',{id}) : await rpc('translateSelection',{id,text});
    if (response.needsKey) throw new Error('请在 AI 设置中保存所选模型的密钥');
    if (title) {
      if (id!==response.id || response.title!==articles.get(id)?.title) return null;
      articles.get(id).titleTranslation=response.translation;
      if (cards.has(id)) showTranslatedTitle(cards.get(id),response.translation);
      if (readerId===id) showTranslatedTitle($('reader-scroll'),response.translation);
    }
    return response.translation;
  };
  async function translateArticle(entry=null) {
    const item=entry ? entry.detail : currentArticle();
    if (!item?.englishOriginal || (item.translation && !item.translationIncomplete) || translating.has(item.id)) return;
    const id=String(item.id);
    if (!snapshot.keyStatus[snapshot.settings.provider]) { $('ai-settings').click(); return; }
    function refresh(value) {
      if (inline?.detail?.id===id && inline.detail.summary===item.summary) {
        if (value) Object.assign(inline.detail,value);
        renderTranslation(inline.detail,'inline-',true);
        renderSource(inline.detail,inline.full,'inline-');
      }
      if (loadedArticle?.id===id && loadedArticle.summary===item.summary) {
        if (value) Object.assign(loadedArticle,value);
        if (readerId===id) {renderTranslation(loadedArticle,'reader-',true);renderSource(loadedArticle,sourceExpanded,'reader-');}
      }
    }
    let text;
    translating.add(id); refresh();
    try {
      const response=await rpc('translate',{id});
      if (response.id===id) text={translation:response.translation,translationTail:response.translationTail,translationIncomplete:response.translationIncomplete};
      if (response.needsKey && (entry ? inline===entry : readerId===id)) $('ai-settings').click();
    } catch(error) {failure(error);}
    finally {translating.delete(id); refresh(text);}
  }
  function renderTranslation(item,prefix,ready) {
    const button=$(prefix+'translate');
    $(prefix+'translation').hidden=!item.englishOriginal;
    $(prefix+'translation-body').textContent=item.translation||'';
    button.hidden=!!item.translation && !item.translationIncomplete;
    button.textContent=snapshot.keyStatus[snapshot.settings.provider] ? (item.translationIncomplete?'补译后文':'翻译全文') : '前往 AI 设置';
    feedback(button,translating.has(String(item.id))?'busy':'idle');
    if (!ready) button.disabled=true;
  }
  function renderSource(item,full,prefix) {
    const view=sourceView(item,full),button=$(prefix+'source-toggle');
    $(prefix+'source').hidden=!view.available;
    $(prefix+'summary').hidden=view.hideSummary;
    button.textContent=view.label;
    button.setAttribute('aria-expanded',String(view.expanded));
    $(prefix+'source-body').hidden=!view.expanded;
    $(prefix+'source-body').textContent=view.body;
    $(prefix+'tail').hidden=!view.tail;
    $(prefix+'tail-body').textContent=view.tail ? item.translationTail : '';
  }
  function toggleSource(item,full,prefix) {
    renderSource(item,full,prefix);
    if (!item.englishOriginal) $(prefix+(full?'source':'summary')).scrollIntoView({block:'start'});
  }
  function renderImpact(item,prefix) {
    const node=$(prefix+'impact'), view=impactView(item.impact);
    if (!node) return;
    if (!view || node.dataset.article!==String(item.id)) node.open=false;
    node.dataset.article=String(item.id);
    node.hidden=!view;
    node.replaceChildren();
    if (!view) return;
    node.append(el('summary','',view.label),el('p','','现实影响　'+view.event),el('p','','阅读影响　'+view.reading));
  }
  function renderBody(item,full,prefix,ready) {
    renderImpact(item,prefix);
    const body=$(prefix+'summary');
    body.textContent=item.summary || '这条内容暂时没有摘要。';
    body.lang=item.englishOriginal?'en':'';
    renderTranslation(item,prefix,ready);
    const interpretation=item.englishOriginal && item.interpretation || '';
    $(prefix+'interpretation').hidden=!interpretation;
    $(prefix+'interpretation-body').textContent=interpretation;
    renderSource(item,full,prefix);
  }
  function renderReader() {
    const item = currentArticle(); if (!item) return;
    $('reader-category').textContent = readingLabels[item.reading] || item.category || '简报'; $('reader-title').textContent = item.title || '';
    $('reader-meta').textContent = [item.source, dateLabel(item.published),item.sourceScope==='excerpt'?'来源节选':''].filter(Boolean).join(' · ');
    showTranslatedTitle($('reader-scroll'),item.titleTranslation);
    renderBody(item,sourceExpanded,'reader-',loadedArticle?.id===readerId);
    $('reader-save').textContent = item.saved ? '已收藏 ◇' : '收藏 ◇';
    $('reader-summarize').hidden=!!item.directText; $('reader-summarize').disabled = editing.has(String(item.id));
    $('reader-summarize').textContent = editing.has(String(item.id)) ? '正在整理…' : item.aiPrepared || item.appraisal ? '重新整理' : 'AI 整理';
    $('reader-original').disabled = !item.url;
    const index = readerQueue.indexOf(String(item.id));
    $('reader-position').textContent = (index + 1) + ' / ' + readerQueue.length;
    $('previous').disabled = index <= 0; $('next').disabled = index < 0 || index >= readerQueue.length - 1;
    renderComments(item); updateAssistantContext();
  }
  function opinionParts(text) {
    const seen=[];return String(text||'').split(/^\s*\d+(?:[.．](?=\s|【)|[、)）])\s*/m).map(s=>s.trim()).filter(s=>{const key=s.replace(/^【[^】]{1,36}】\s*/,'').replace(/[\s\p{P}]+/gu,'').toLowerCase();if(!key||seen.some(earlier=>nearDuplicate(earlier,key)))return false;seen.push(key);return true;});
  }
  function nearDuplicate(a,b) {
    if(a===b)return true;if(2*Math.min(a.length,b.length)/(a.length+b.length)<.9)return false;
    let previous=new Uint16Array(b.length+1),current=new Uint16Array(b.length+1);
    for(let i=1;i<=a.length;i++){for(let j=1;j<=b.length;j++)current[j]=a[i-1]===b[j-1]?previous[j-1]+1:Math.max(previous[j],current[j-1]);[previous,current]=[current,previous];current[0]=0;}
    return 2*previous[b.length]/(a.length+b.length)>=.9;
  }
  function opinionView(text) {
    const match=String(text).match(/^【([^】]{1,36})】\s*([\s\S]*)$/),body=match?match[2].trim():String(text).trim();
    let title=match?match[1]:'';
    if(!title||/^(AI评议|AI点评|点评|评论|宏观意义|核心洞察)/i.test(title))title=(body.split(/[，。！？；\n]/).find(x=>x.trim())||body).trim().slice(0,22);
    return {title:title||'阅读观察',body};
  }
  function publicCommentText(entry) {return [entry.text,entry.summary,entry.content,entry.title].find(value=>typeof value==='string'&&value.trim())||'';}
  function publicComments(item) {
    const supplied=Array.isArray(item.comments)?item.comments:item.comments&&item.comments.entries,entries=Array.isArray(supplied)?supplied:[],seen=new Set();
    return entries.filter(entry=>{if(!entry||typeof entry!=='object')return false;const text=publicCommentText(entry).trim();if(!text)return false;const key=JSON.stringify([text.replace(/\s+/g,' '),entry.author||'',entry.source||'',entry.url||'']);if(seen.has(key))return false;seen.add(key);return true;});
  }
  function commentCount(item) {return opinionParts(item.appraisal).length+publicComments(item).length;}
  function commentButton(button,item,opened,compact=false) {
    const count=String(commentCount(item)),verb=opened?'收起评论':'评论',label=verb+' '+count;
    button.setAttribute('aria-expanded',String(opened));button.setAttribute('aria-label',label);button.title=label;
    if(compact){const text=button.querySelector('span');text.replaceChildren(el('span','comment-verb',verb+' '),el('span','comment-count',count));}
    else button.textContent=label;
  }
  function fillComments(panel,item) {
    const id=String(item.id),opened=commentsOpen.has(id);panel.hidden=!opened;if(!opened)return;
    const oldScroll=panel.querySelector('.comment-scroll'),saved=oldScroll?oldScroll.scrollTop:0;
    panel.replaceChildren();panel.setAttribute('aria-busy',String(commentsPending.has(id)));
    const header=el('header','comment-panel-header'),tabs=el('div','comment-sort'),order=commentOrder.get(id)||'default';
    header.append(el('h2','comments-heading',commentCount(item)+' 条评论'));
    for(const [key,label] of [['default','默认'],['latest','最新']]){const control=el('button',key===order?'selected':'',label);control.setAttribute('aria-pressed',String(key===order));control.onclick=()=>{commentOrder.set(id,key);renderCommentPanels(id);};tabs.append(control);}
    const refresh=el('button','comment-refresh',commentsPending.has(id)?'◌':'↻');refresh.title='刷新评论';refresh.setAttribute('aria-label','刷新评论');refresh.disabled=commentsPending.has(id);refresh.onclick=()=>fetchComments(id);
    const generate=el('button','comment-generate','AI');generate.title='生成 AI 评论';generate.setAttribute('aria-label',generate.title);generate.disabled=commentsPending.has(id);generate.onclick=()=>fetchComments(id,true);
    const close=el('button','comment-close','×');close.setAttribute('aria-label','关闭评论');close.onclick=()=>toggleComments(id);
    header.append(tabs,generate,refresh,close);panel.append(header);
    const list=el('div','comment-scroll');list.setAttribute('aria-label','评论内容');
    list.addEventListener('wheel',event=>event.stopPropagation(),{passive:true});
    const rows=opinionParts(item.appraisal).map(raw=>({...opinionView(raw),kind:'ai',date:item.appraisalGeneratedAt||'',source:'AI'}));
    for(const entry of publicComments(item))rows.push({title:entry.author||entry.source||'来源讨论',body:publicCommentText(entry),kind:'public',date:entry.createdAt||entry.published_at||entry.published||'',source:[entry.label,entry.source||(item.aid?'B站':'')].filter(Boolean).join(' · '),url:entry.url});
    if(order==='latest')rows.sort((a,b)=>(Date.parse(b.date)||0)-(Date.parse(a.date)||0));
    for(const entry of rows){const row=el('section','comment '+(entry.kind==='ai'?'ai-comment':'source-comment')),avatar=el('span','comment-avatar',entry.kind==='ai'?'AI':entry.title.slice(0,1)),content=el('div','comment-content');avatar.setAttribute('aria-hidden','true');content.append(el('p','comment-author',entry.title),el('p','comment-text',entry.body));const meta=el('div','comment-meta',[entry.source,dateLabel(entry.date)].filter(Boolean).join(' · '));if(entry.url){const link=el('button','text-button','查看来源 ↗');link.onclick=()=>rpc('openUrl',{url:entry.url}).catch(failure);meta.append(link);}content.append(meta);row.append(avatar,content);list.append(row);}
    if(commentsPending.has(id)){const loading=el('span','comment-loading','◌');loading.setAttribute('aria-label','正在刷新评论');list.append(loading);}
    else {if(item.commentsError)list.append(el('p','hint comment-state',item.commentsError));if(item.commentsSourceMessage)list.append(el('p','hint comment-state',item.commentsSourceMessage));if(!rows.length&&!item.commentsError)list.append(el('p','hint comment-state','还没有缓存评论，可点上方刷新。'));}
    panel.append(list);list.scrollTop=saved;
  }
  function renderCommentPanels(id) {
    const item=articles.get(String(id));if(!item)return;
    const card=cards.get(String(id));if(card)renderCardComments(card.querySelector('.inline-comments'),item);
    if(readerId===String(id)&&$('reader-page').classList.contains('active'))renderComments(currentArticle());
  }
  function renderCardComments(panel,item) {
    const opened=commentsOpen.has(String(item.id)),card=panel.closest('.brief-card');
    fillComments(panel,item);card.classList.toggle('comments-expanded',opened);commentButton(card.querySelector('.card-comments'),item,opened,true);
  }
  function toggleComments(id) {
    const scroll=$('reader-page').classList.contains('active')?$('reader-scroll'):$('feed-list'),key=scroll.id+':'+id;
    if(commentsOpen.has(id)){commentsOpen.delete(id);renderCommentPanels(id);const top=commentReturn.get(key);if(top!==undefined){scroll.scrollTop=top;requestAnimationFrame(()=>{if(!commentsOpen.has(id))scroll.scrollTop=top;});}return;}
    commentReturn.set(key,scroll.scrollTop);commentsOpen.add(id);renderCommentPanels(id);
    if (scroll===$('feed-list') && inline?.id===id) {
      const panel=inline.row.querySelector('.inline-comments');
      scroll.scrollTop+=panel.getBoundingClientRect().top-scroll.getBoundingClientRect().top-48;
    }
    // Opening is deliberately cache-only. Refreshing is an explicit action.
  }
  async function fetchComments(id,generate=false) {
    if(commentsPending.has(id))return;commentsPending.add(id);renderCommentPanels(id);
    try {const merge=result=>{const fresh=result&&result.items&&result.items.find(i=>String(i.id)===id),item=articles.get(id);
      if(fresh&&item){
        for(const key of ['appraisal','comments','commentsError','commentsStatus','commentsSourceMessage','commentsSourceStatus','appraisalGeneratedAt'])if(key in fresh)item[key]=fresh[key];
        if(generate) {
          item.impact=fresh.impact;
          if(inline?.id===id){if(inline.detail)inline.detail.impact=item.impact;renderImpact(item,'inline-');}
          if(loadedArticle?.id===id)loadedArticle.impact=item.impact;
          if(readerId===id)renderImpact(item,'reader-');
        }
        renderCommentPanels(id);
      }};
      await rpc(generate?'aiComments':'comments',{id,force:true}).then(merge);
    }catch(error){const item=articles.get(id);if(item)item.commentsError=error.message||'评论暂未完成，可重试。';}
    finally{commentsPending.delete(id);renderCommentPanels(id);}
  }
  function renderComments(item) {
    const opened=commentsOpen.has(String(item.id));$('comments-section').hidden=!opened;commentButton($('reader-comments-load'),item,opened);fillComments($('reader-comments'),item);
  }
  const readingLabels = {english:'英语阅读', stories:'小说与短文'};
  function renderSources() {
    const all = snapshot.sources || [], query = $('sources-search').value.trim().toLowerCase(), filter = $('sources-filter').value;
    const active = all.filter(s => s.enabled !== false).length;
    const visible = all.filter(s => (!query || [s.name, s.url, s.category, readingLabels[s.reading]].join(' ').toLowerCase().includes(query))
      && (!filter || (filter === 'enabled' ? s.enabled !== false : filter === 'disabled' ? s.enabled === false : s.category === filter || s.reading === filter || s.added === filter)));
    $('sources-count').textContent = '已启用 ' + active + ' / ' + all.length + ' 个来源' + (query || filter ? ' · 找到 ' + visible.length + ' 个' : ' · 按栏目轮换抓取');
    const fragment = document.createDocumentFragment();
    for (const source of visible) {
      const row = el('div', 'source-row'), heading = el('div', 'source-heading'), label = el('label');
      const enabled = document.createElement('input'); enabled.type = 'checkbox'; enabled.checked = source.enabled !== false;
      enabled.setAttribute('aria-label', '启用' + source.name);
      enabled.addEventListener('change', () => rpc('toggleSource', {id:source.id, enabled:enabled.checked}).then(acceptSnapshot).catch(error => {enabled.checked = !enabled.checked; failure(error);}));
      label.append(enabled, document.createTextNode(source.name || '订阅'));
      const remove = el('button', '', '移除');
      remove.addEventListener('click', async () => {if (await confirmAction('移除订阅', '停止从“' + source.name + '”获取新内容，已保存简报会保留。')) rpc('removeSource', {id:source.id}).then(acceptSnapshot).catch(failure);});
      const detail = [source.category, readingLabels[source.reading], source.checkedAt ? dateLabel(source.checkedAt) : '', source.enabled === false ? '已停用' : source.status || '等待获取'];
      heading.append(label, remove); row.append(heading, el('p', 'source-status', detail.filter(Boolean).join(' · ')));
      if (source.type === 'github') row.append(el('p', 'source-status', '近30天新建、累计至少100星。搜索不可用时读取周趋势。'));
      fragment.append(row);
    }
    if (!visible.length) fragment.append(el('p','hint','没有匹配的来源'));
    $('sources-list').replaceChildren(fragment);
  }
  function renderSettings() {
    const settings = snapshot.settings || {};
    for (const group of Object.keys(readingLabels)) $(group).checked = settings[group] !== false;
    $('profile').value = settings.profile || '';
    $('provider').value = settings.provider || 'openai';
    $('morning').value = settings.morning || '08:00'; $('evening').value = settings.evening || '20:00';
    $('notifications').checked = settings.notifications !== false; fillProvider();
  }
  function fillProvider() {
    const provider = $('provider').value;
    $('model').value = snapshot.settings[provider + 'Model'] || (provider === 'openai' ? 'gpt-6.2-sol' : 'deepseek-flash');
    $('api-key').value = ''; $('key-status').textContent = snapshot.keyStatus && snapshot.keyStatus[provider] ? '密钥已保存在本机 · 不回显' : '尚未保存密钥';
    $('models').replaceChildren(); $('model-picker').replaceChildren(el('option', '', '读取列表后选择，也可直接填写')); $('model-picker').firstChild.value = '';
    $('model-status').textContent = '';
  }
  function acceptSnapshot(data, options = {}) {
    if (!data || typeof data !== 'object') return;
    const oldScroll = $('reader-scroll').scrollTop;
    for (const key of ['settings','keyStatus','sources','messages','clearedCount']) if (data[key] !== undefined) snapshot[key] = data[key];
    if(data.settings)applyTheme(themeChoice||snapshot.settings.theme||'desk');
    if (!Array.isArray(snapshot.sources)) snapshot.sources = [];
    if (!Array.isArray(snapshot.messages)) snapshot.messages = [];
    if (Array.isArray(data.items) && !options.streamed) {
      renderedPage = null;
      // Local edits retain the reader's order. Refresh and shuffle use the saved order.
      if (options.resetOrder || options.refresh) articles.clear();
      const present = new Set();
      for (const item of data.items) { const id = String(item.id); articles.set(id, item); present.add(id); }
      for (const id of articles.keys()) if (!present.has(id)) articles.delete(id);
    }
    if (data.settings && !zoomTimer) zoom = clamp(Number(data.settings.zoom) || 100, 70, 130);
    if ($('reader-page').classList.contains('active')) {renderReader(); $('reader-scroll').scrollTop = oldScroll;}
    else if (page === 'home' || page === 'saved') {renderFeed(!options.resetOrder); if (options.resetOrder) $('feed-list').scrollTop = 0;}
    else if (page === 'sources') renderSources();
    if (page === 'settings' && options.settings) renderSettings();
    if (data.keyStatus && page === 'settings') $('key-status').textContent = data.keyStatus[$('provider').value] ? '密钥已保存在本机 · 不回显' : '尚未保存密钥';
    if (data.preferenceProposal && typeof data.preferenceProposal.profile === 'string') {proposal = data.preferenceProposal; $('proposal-text').textContent = proposal.profile; $('preference-proposal').hidden = false;}
    renderMessages(); updateAssistantContext();
    syncHistoryButtons();
    if($('tools-dialog').open)syncToolsState();
    if (issueNotice(data.notice)) toast(data.notice, 6500);
  }
  const fetchButtons = ['fetch','menu-fetch','empty-fetch'].map($);
  function syncHistoryButtons() {
    for (const id of ['clear-history','settings-clear','undo-history','settings-undo']) {
      $(id).disabled = activeFetch || changingHistory;
      if (id.includes('undo')) $(id).hidden = !snapshot.clearedCount;
    }
  }
  async function changeHistory(restore) {
    if (activeFetch || changingHistory) return;
    closeTools();
    const title = restore ? '恢复已清空简报' : '清空历史简报';
    const message = restore ? '恢复本机清空的 ' + snapshot.clearedCount + ' 条记录，保留之后获取的新内容。'
      : '清空所有未收藏的简报和待整理稿？收藏、偏好、密钥都会保留。可在常用功能里恢复。';
    if (!await confirmAction(title, message) || activeFetch) return;
    changingHistory = true;
    syncHistoryButtons();
    try {
      const data = await rpc(restore ? 'restoreHistory' : 'clearHistory', {confirmed:true});
      if ($('reader-page').classList.contains('active') && !data.items.some(item => String(item.id) === readerId)) {
        showPage('home'); loadedArticle = readerId = null;
      }
      if (!restore) { commentsOpen.clear(); commentReturn.clear(); commentOrder.clear(); }
      acceptSnapshot(data, {resetOrder:true});
      nextAutoRefresh = Date.now() + 30000;
    } catch (error) { failure(error); }
    finally { changingHistory = false; syncHistoryButtons(); }
  }
  function shuffle() {
    closeTools();
    if (inline) collapseInline(false);
    const visible = renderedPage === page ? [...$('feed-list').children].map(node => node.dataset.id) : itemsForView().map(item => String(item.id));
    const first = visible[0];
    feedback($('refresh'),'busy');
    setTimeout(() => feedback($('refresh'),'success'),320);
    nextAutoRefresh = Date.now() + 1500;
    if (visible.length < 2) return;
    for (let i = visible.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [visible[i], visible[j]] = [visible[j], visible[i]];
    }
    if (first === visible[0]) visible.push(visible.shift());
    const subset = new Set(visible);
    let index = 0;
    const ids = [...articles.keys()].map(id => subset.has(id) ? visible[index++] : id);
    articles = new Map(ids.map(id => [id, articles.get(id)]));
    if (activeFetch) shuffledDuringFetch = true;
    if (renderedPage === page) {
      const list = $('feed-list');
      const fragment = document.createDocumentFragment();
      for (const id of visible) if (cards.has(id)) fragment.append(cards.get(id));
      list.replaceChildren(fragment);
      list.scrollTop = 0;
    } else renderedPage = null;
    rpc('shuffle', {ids}).catch(failure);
  }
  async function fetchBriefs(automatic = false) {
    closeTools();
    if (activeFetch || changingHistory) return;
    activeFetch = true; shuffledDuringFetch = false;
    for (const button of fetchButtons) feedback(button,'busy');
    syncHistoryButtons();
    if (!automatic && $('feed-page').classList.contains('active')) {
      if (page !== 'home' || filter) setFilter('');
      $('feed-list').scrollTop = 0;
    }
    let completed = false;
    try {
      const data = await rpc('fetch', {}, prependBrief);
      const order = [...articles.keys()];
      const streamed = Array.isArray(data.items) && data.items.length === order.length &&
        data.items.every((item,i)=>String(item.id) === order[i] || (shuffledDuringFetch && articles.has(String(item.id))));
      acceptSnapshot(data, {refresh:!shuffledDuringFetch, streamed});
      completed = !issueNotice(data && data.notice);
    } catch (error) { failure(error); }
    finally {
      activeFetch = false; nextAutoRefresh = Date.now() + 30000;
      for (const button of fetchButtons) feedback(button,completed?'success':'error');
      syncToolsState(); syncHistoryButtons();
    }
  }
  function continueAtEnd() {
    const list = $('feed-list');
    if (page !== 'home' || filter || list.hidden || !$('feed-page').classList.contains('active') || activeFetch || Date.now() < nextAutoRefresh) return;
    if (list.scrollTop + list.clientHeight >= list.scrollHeight - 24) fetchBriefs(true);
  }
  async function confirmAction(title, message) {
    const dialog = $('confirm-dialog'); $('confirm-title').textContent = title; $('confirm-message').textContent = message;
    return new Promise(resolve => {
      let done = false;
      const finish = value => {if (done) return; done = true; dialog.close(); $('confirm-ok').onclick = null; $('confirm-cancel').onclick = null; dialog.oncancel = null; resolve(value);};
      $('confirm-ok').onclick = () => finish(true); $('confirm-cancel').onclick = () => finish(false); dialog.oncancel = e => {e.preventDefault(); finish(false);};
      dialog.showModal();
    });
  }
  function updateAssistantContext() {
    const item = !$('reader-page').hidden ? currentArticle() : !$('feed-page').hidden && articles.get(inline?.id);
    $('assistant-context').textContent = item ? '正在阅读 · ' + item.title : '聊阅读，也可以整理自己的阅读偏好';
    const settings = snapshot.settings || {};
    $('assistant-model').textContent = (settings.provider === 'deepseek' ? 'DeepSeek' : 'OpenAI') + ' · ' + (settings[settings.provider + 'Model'] || '');
  }
  function openAssistant() {closeTools();const opening=$('assistant').hidden;$('assistant').hidden = false; $('assistant-shade').hidden = false; updateAssistantContext(); renderMessages();if(opening){const view=$('chat-messages');view.scrollTop=chatReturn&&!chatReturn.atEnd?chatReturn.top:view.scrollHeight;}}
  function closeAssistant() {const view=$('chat-messages');chatReturn={top:view.scrollTop,atEnd:view.scrollTop+view.clientHeight>=view.scrollHeight-60};$('assistant').hidden = true; $('assistant-shade').hidden = true; $('chat-input').blur();}
  function renderMessages() {
    const scroller = $('chat-messages'), previousTop = scroller.scrollTop, atEnd = previousTop + scroller.clientHeight >= scroller.scrollHeight - 60;
    scroller.replaceChildren();
    const messages = snapshot.messages || [];
    if (!messages.length) scroller.append(el('p', 'chat-empty', '读到感兴趣的地方，可以一起聊聊。\n也可以告诉我，你希望今后多了解什么。'));
    for (const message of messages) {
      const row = el('div', 'chat-message ' + (message.role === 'user' ? 'user' : 'assistant'));
      if (message.role !== 'user') row.append(el('span', 'chat-role', '知更'));
      row.append(document.createTextNode(String(message.content || ''))); scroller.append(row);
    }
    for (const draft of [...interruptedChats, ...(chatDraft ? [chatDraft] : [])]) {
      scroller.append(el('div','chat-message user',draft.message));
      const row=el('div','chat-message assistant'+(draft === chatDraft ? ' chat-stream' : ''));
      row.append(el('span','chat-role',draft.interrupted ? '知更 · 回复中断，未保存' : '知更'));
      row.append(el('span','chat-stream-text',draft.text || draft.status)); scroller.append(row);
    }
    scroller.scrollTop = atEnd ? scroller.scrollHeight : previousTop;
  }
  function updateChatDelta(draft, text) {
    if (chatDraft !== draft || !chatBusy) return;
    draft.text=text;draft.status=text ? '正在回复…' : '正在连接模型…';
    if (chatFrame !== null) return;
    chatFrame=requestAnimationFrame(() => {
      chatFrame=null;if(chatDraft!==draft)return;
      const scroller=$('chat-messages'),atEnd=scroller.scrollTop+scroller.clientHeight>=scroller.scrollHeight-60;
      const body=scroller.querySelector('.chat-stream .chat-stream-text');if(body)body.textContent=draft.text||draft.status;
      $('chat-status').textContent=draft.status;
      if(atEnd)scroller.scrollTop=scroller.scrollHeight;
    });
  }
  async function sendChat(event) {
    event.preventDefault(); if (chatBusy) return;
    const message = $('chat-input').value.trim(); if (!message) return;
    chatBusy = true; $('chat-send').disabled = true; $('chat-status').textContent = '等待当前任务，随后连接模型…';
    const draft={message,text:'',status:'等待当前任务，随后连接模型…'};chatDraft=draft;
    $('chat-input').value='';renderMessages();$('chat-messages').scrollTop=$('chat-messages').scrollHeight;
    const args = {message}; if (!$('reader-page').hidden && readerId) args.articleId=readerId; else if (!$('feed-page').hidden && inline) args.articleId=inline.id;
    try {const data = await rpc('chat', args, text=>updateChatDelta(draft,text)); chatDraft=null;acceptSnapshot(data); if (data && data.reply && !data.messages) {snapshot.messages.push({role:'user',content:message},{role:'assistant',content:data.reply}); renderMessages();}}
    catch (error) {chatDraft=null;draft.interrupted=true;draft.status='回复未完成，可重新发送。';interruptedChats.push(draft);if(interruptedChats.length>10)interruptedChats.shift();renderMessages();if(!$('chat-input').value)$('chat-input').value=message;failure(error);}
    finally {chatBusy = false; $('chat-send').disabled = false; $('chat-status').textContent = '围绕当前文章或阅读偏好交流';}
  }
  function bind() {
    $('brand').addEventListener('click', () => filter ? setFilter('') : showPage('home'));
    for (const button of document.querySelectorAll('[data-tab]')) button.onclick = () => {
      if (button.dataset.tab === 'settings' && $('settings-page').classList.contains('active')) $('settings-page').scrollTop = 0;
      else showPage(button.dataset.tab);
    };
    $('feed-filter').onchange = event => setFilter(event.target.value);
    $('quick-chat').onclick = openAssistant;
    $('ai-settings').addEventListener('click', () => {
      if (!$('settings-page').classList.contains('active')) showPage('settings');
      $('ai-panel').scrollIntoView({block:'start'});
    });
    $('tools-open').addEventListener('click',()=>openTools());$('tools-close').addEventListener('click',closeTools);
    document.addEventListener('pointerdown',event=>{lastPointerType=event.pointerType;lastPointerAt=performance.now();},{capture:true,passive:true});
    document.addEventListener('contextmenu',contextMenu);
    $('theme-select').addEventListener('change',event=>chooseTheme(event.target.value));
    document.querySelectorAll('.tool-nav button').forEach(button => button.addEventListener('click', () => {closeTools();if(!$('assistant').hidden)closeAssistant();showPage(button.dataset.page);}));
    for (const button of fetchButtons) button.onclick = () => fetchBriefs();
    $('refresh').onclick = $('menu-refresh').onclick = shuffle;
    $('clear-history').onclick = $('settings-clear').onclick = () => changeHistory(false);
    $('undo-history').onclick = $('settings-undo').onclick = () => changeHistory(true);
    $('empty-settings').onclick = () => showPage('settings');
    $('card-menu-read').addEventListener('click',()=>{const item=menuArticle();closeTools();menuRead(item);});
    $('card-menu-original').addEventListener('click',()=>{const item=menuArticle();closeTools();if(item&&item.url)rpc('openUrl',{url:item.url}).catch(failure);});
    $('card-menu-share').addEventListener('click',()=>{const item=menuArticle();closeTools();if(item)shareArticle(item);});
    $('card-menu-save').addEventListener('click',async()=>{const item=menuArticle();if(!item||menuSaving.has(String(item.id)))return;const id=String(item.id);menuSaving.add(id);syncToolsState();try{await mark(item,{saved:!item.saved});}catch(error){if(menuArticleId===id)feedback($('card-menu-save'),'error');failure(error);}finally{menuSaving.delete(id);syncToolsState();}});
    $('card-menu-comments').addEventListener('click',()=>{const item=menuArticle();closeTools();if(item){if(!commentsOpen.has(String(item.id)))toggleComments(String(item.id));}});
    $('card-menu-edit').addEventListener('click',()=>{const item=menuArticle();closeTools();if(item){menuRead(item);editArticle(String(item.id));}});
    $('card-menu-chat').addEventListener('click',()=>{const item=menuArticle();closeTools();if(item){menuRead(item);openAssistant();}});
    $('card-menu-delete').addEventListener('click',async()=>{const item=menuArticle();closeTools();if(item&&await confirmAction('删除这条简报',item.title)){try{acceptSnapshot(await rpc('delete',{id:item.id}));if($('reader-page').classList.contains('active')&&readerId===String(item.id))backFromReader();}catch(error){failure(error);}}});
    $('menu-back').addEventListener('click',()=>{closeTools();if($('reader-page').classList.contains('active'))backFromReader();});
    $('menu-previous').addEventListener('click',()=>menuNavigate(-1));$('menu-next').addEventListener('click',()=>menuNavigate(1));
    $('menu-reader-smaller').addEventListener('click',()=>$('reader-smaller').click());$('menu-reader-larger').addEventListener('click',()=>$('reader-larger').click());
    $('feed-list').addEventListener('wheel', event => {if (event.deltaY > 0) continueAtEnd();}, {passive:true});
    $('feed-page').addEventListener('touchstart', event => {touchStartY = event.touches.length === 1 ? event.touches[0].clientY : null;}, {passive:true});
    $('feed-page').addEventListener('touchend', event => {if (touchStartY !== null && event.changedTouches.length && touchStartY - event.changedTouches[0].clientY > 45) continueAtEnd(); touchStartY = null;}, {passive:true});
    $('zoom').addEventListener('input', event => changeZoom(event.target.value)); $('zoom-out').addEventListener('click', () => changeZoom(zoom - 5)); $('zoom-in').addEventListener('click', () => changeZoom(zoom + 5));
    $('fit-five').addEventListener('click', () => {locked = !locked; try {localStorage.setItem('zhigeng-fit-five', String(locked));} catch (_) {} applyLayout();});
    $('reader-back').addEventListener('click', backFromReader);
    $('reader-scroll').addEventListener('wheel',readerWheelNext,{passive:false});
    $('reader-smaller').addEventListener('click', () => {readerZoom = clamp(readerZoom - 10, 70, 160); applyLayout();});
    $('reader-larger').addEventListener('click', () => {readerZoom = clamp(readerZoom + 10, 70, 160); applyLayout();});
    for (const [id, step] of [['previous',-1],['next',1]]) $(id).addEventListener('click', () => {const next = readerQueue[readerQueue.indexOf(readerId) + step]; if (next) openArticle(next, true);});
    $('reader-save').addEventListener('click', () => {const item = currentArticle(); if (item) mark(item,{saved:!item.saved}).catch(failure);});
    $('reader-translate').addEventListener('click', () => translateArticle());
    $('reader-summarize').addEventListener('click', () => editArticle());
    $('reader-source-toggle').addEventListener('click', () => {sourceExpanded=!sourceExpanded;toggleSource(currentArticle(),sourceExpanded,'reader-');});
    $('reader-original').addEventListener('click', () => {const item = currentArticle(); if (item && item.url) rpc('openUrl', {url:item.url}).catch(failure);});
    $('reader-delete').addEventListener('click', async () => {const item = currentArticle(); if (item && await confirmAction('删除这条简报', item.title)) {controlled($('reader-delete'),async()=>{const data=await rpc('delete',{id:item.id});acceptSnapshot(data);backFromReader();return data;});}});
    $('reader-comments-load').addEventListener('click',()=>{if(currentArticle())toggleComments(String(readerId));});
    $('sources-search').addEventListener('input', renderSources);
    $('sources-filter').addEventListener('change', renderSources);
    $('add-source-form').addEventListener('submit', event => {event.preventDefault();const args={name:$('source-name').value.trim(),url:$('source-url').value.trim(),category:$('source-category').value};controlled(event.target.querySelector('button[type="submit"]'),async()=>{const data=await rpc('addSource',args);$('sources-search').value=args.name;$('sources-filter').value='';acceptSnapshot(data);$('source-name').value='';$('source-url').value='';$('source-add').open=false;return data;});});
    $('provider').addEventListener('change', fillProvider);
    $('model-picker').addEventListener('change', event => {if (event.target.value) $('model').value = event.target.value;});
    $('load-models').addEventListener('click',async()=>{const provider=$('provider').value,button=$('load-models');feedback(button,'busy');let outcome='idle';$('model-status').textContent='正在读取…';try{const result=await rpc('models',{provider});if(provider!==$('provider').value)return;const models=result&&Array.isArray(result.models)?result.models:[];$('models').replaceChildren();$('model-picker').replaceChildren();for(const id of models){const option=el('option','',id);option.value=id;$('model-picker').append(option);const hint=el('option');hint.value=id;$('models').append(hint);}if(models.includes($('model').value))$('model-picker').value=$('model').value;else if(models.length)$('model-picker').selectedIndex=-1;$('model-status').textContent=models.length+' 个可选模型';outcome=models.length?'success':'error';}catch(error){outcome='error';$('model-status').textContent='读取未完成';failure(error);}finally{feedback(button,outcome);}});
    $('save-key').addEventListener('click',()=>{const key=$('api-key').value.trim(),provider=$('provider').value;if(!key){feedback($('save-key'),'error');return failure(new Error('先输入密钥'));}controlled($('save-key'),async()=>{const data=await rpc('saveKey',{provider,key});acceptSnapshot(data);$('api-key').value='';return data;});});
    $('delete-key').addEventListener('click',async()=>{const provider=$('provider').value;if(await confirmAction('删除密钥','删除当前服务商的本机密钥，之后可以重新填写。'))controlled($('delete-key'),async()=>{const data=await rpc('deleteKey',{provider});acceptSnapshot(data);$('api-key').value='';return data;});});
    $('settings-form').addEventListener('submit',event=>{event.preventDefault();const provider=$('provider').value,settings={provider,profile:$('profile').value.trim(),morning:$('morning').value,evening:$('evening').value,notifications:$('notifications').checked,english:$('english').checked,stories:$('stories').checked,zoom};settings[provider+'Model']=$('model').value.trim();controlled(event.target.querySelector('button[type="submit"]'),async()=>{const data=await rpc('saveSettings',settings);acceptSnapshot(data,{settings:true});return data;});});
    $('notification-permission').addEventListener('click',()=>rpc('notifications').catch(failure));
    $('assistant-open').addEventListener('click', openAssistant); $('reader-discuss').addEventListener('click', openAssistant); $('assistant-close').addEventListener('click', closeAssistant); $('assistant-shade').addEventListener('click', closeAssistant); $('chat-form').addEventListener('submit', sendChat);
    $('apply-proposal').addEventListener('click',()=>{if(!proposal)return;controlled($('apply-proposal'),async()=>{const data=await rpc('saveSettings',{profile:proposal.profile});acceptSnapshot(data);$('preference-proposal').hidden=true;proposal=null;if(page==='settings')$('profile').value=snapshot.settings.profile||'';return data;});});
    window.addEventListener('resize', applyLayout);
    if (window.visualViewport) window.visualViewport.addEventListener('resize', applyLayout);
    if (typeof ResizeObserver === 'function') new ResizeObserver(applyLayout).observe($('feed-list'));
  }
  window.onNativeBack = function () {
    if ($('confirm-dialog').open) {$('confirm-cancel').click(); return true;}
    if ($('tools-dialog').open) {closeTools();return true;}
    if (!$('assistant').hidden) {closeAssistant(); return true;}
    if ($('reader-page').classList.contains('active')&&commentsOpen.has(String(readerId))) {toggleComments(String(readerId));return true;}
    if ($('reader-page').classList.contains('active')) {backFromReader(); return true;}
    if (!$('feed-page').hidden && inline) {
      if (commentsOpen.has(inline.id)) toggleComments(inline.id);
      else collapseInline();
      return true;
    }
    if (page !== 'home') {showPage('home'); return true;}
    return false;
  };
  window.appResume = function () {if (!activeFetch && !chatBusy) return rpc('snapshot').then(data=>acceptSnapshot(data,{refresh:true})).catch(failure);};
  window.ZhiGengUI = {
    renderSnapshot: data => {zoomTimer = null; acceptSnapshot(data); applyLayout();},
    setZoom: value => {zoom = clamp(Number(value) || 100,70,130); applyLayout();},
    metrics: () => {const viewport = $('feed-list').getBoundingClientRect(); const cards = Array.from($('feed-list').children).map(n => {const r = n.getBoundingClientRect(); return {id:n.dataset.id,top:r.top,bottom:r.bottom,height:r.height};}); const count=cards.filter(r => r.top >= viewport.top - .5 && r.bottom <= viewport.bottom + .5).length; return {zoom,locked,page,viewport:{top:viewport.top,bottom:viewport.bottom,height:viewport.height},cards,completeCards:count,fullyVisibleCount:count,titleSize:getComputedStyle(root).getPropertyValue('--title-size')};}
  };
  bind();
  const now = new Date(); $('edition-date').textContent = (now.getMonth()+1) + '月' + now.getDate() + '日 · ' + ['星期日','星期一','星期二','星期三','星期四','星期五','星期六'][now.getDay()];
  showPage('home');
  rpc('snapshot').then(data => {acceptSnapshot(data); zoomTimer = null; zoom = clamp(Number(snapshot.settings.zoom) || 100,70,130); applyLayout();}).catch(failure);
})();
