// Measure the shipped UI, using synthetic API snapshots only. No server or account required.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync, writeFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {dirname, extname, resolve, sep} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';
import {serializeMappedAnswerParts} from '../plugins/docpin/app/extensions/answer-presentation.js';
import {sealLayout} from '../plugins/docpin/app/extensions/answer-layout.js';
import {combineLayouts} from '../plugins/docpin/app/assets/answer-layout.js';
import {citationDetailsTrace} from '../plugins/docpin/app/extensions/citation-presentation.js';

const {values} = parseArgs({options: {
  app: {type: 'string'}, output: {type: 'string'}, 'cards-only': {type:'boolean'},
  measure: {type: 'boolean'}, compare: {type: 'string'},
}});
if (values['cards-only'] && (values.measure || values.compare)) {
  throw Error('--cards-only cannot measure or compare workspace performance');
}
const app = resolve(values.app || resolve(dirname(fileURLToPath(import.meta.url)), '../plugins/docpin/app'));
const html = readFileSync(resolve(app, 'index.html'), 'utf8');
const bootstrap = '    window.setInterval(refreshWaitingCompanions,';
assert.equal(html.split(bootstrap).length, 2);
const {chromium} = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = 'https://docpin-test.invalid';
const mime = {'.js':'text/javascript','.mjs':'text/javascript','.css':'text/css','.woff2':'font/woff2',
  '.png':'image/png','.svg':'image/svg+xml','.wasm':'application/wasm'};
const browser = await chromium.launch({channel: process.env.PLAYWRIGHT_BROWSER_CHANNEL || undefined,
  args: ['--disable-background-networking', '--no-proxy-server', '--disable-sync']});
const report = {browser:browser.version(), sha256:createHash('sha256').update(html).digest('hex'),
  mode:values.measure ? 'observations' : values['cards-only'] ? 'citation-cards' : 'regression', runs:[]};
const errors = [];

function citationCase(blocks, cited, assertions) {
  const id = 'eq-0001-abcdef12';
  const placements = [];
  let start = 0;
  const parts = blocks.map((block, i) => {
    const mapped = serializeMappedAnswerParts(block);
    placements.push({start,...mapped});
    const text = mapped.text + (i === cited ? ' [' + id + ']' : '');
    start += text.length + 2;
    return {id:i, text};
  });
  const text = parts.map(p => p.text).join('\n\n');
  const mapped = sealLayout(text, combineLayouts(text, placements));
  const details = citationDetailsTrace(text, parts, assertions.map(assertion => ({
    segment_id:cited, evidence_id:id, use:'direct_fact', quote:'Test passage.', assertion,
  })), {[id]:{page:1}});
  return {role:'assistant', id:'citation-math', chatMode:'evidence', text,
    evidenceTrace:{mode:'evidence', source_id:'qa-source', artifact_generation:'qa-g1',
      finalization_observed:true, delivery_status:'reviewed_limited', sufficiency:'insufficient',
      semantic_review:{performed:true, evidence_supported:true}, citation_ids:[id],
      citation_anchors:{body_sha256:mapped.body_sha256,
        occurrences:[{start:text.indexOf('['+id+']'), evidence_id:id}]},
      ...details,
      answer_presentation_version:2, answer_presentation:mapped}};
}

async function checkCard(turn) {
  const renderer = createChatMathRenderer({document, loadKatex});
  const node = renderer.renderTurn(turn);
  node.style.cssText = 'position:fixed;top:0;left:0;width:240px';
  document.body.append(node);
  const waitFor = async ready => {
    for (let i = 0; i < 150 && !ready(); i++) await new Promise(requestAnimationFrame);
    if (!ready()) throw Error('Missing rendered answer or citation detail');
  };
  await waitFor(() => node.dataset.presentationStatus === 'verified');
  const marker = node.querySelector('.chat-citation-id');
  marker.focus();
  const card = () => document.getElementById(marker.getAttribute('aria-describedby'));
  await waitFor(() => card()?.querySelector('.chat-citation-assertion')
    && !card().querySelector('[data-math-status=loading]'));
  await document.fonts.ready;
  await new Promise(requestAnimationFrame);
  const tex = selector => [...card().querySelectorAll('.chat-citation-assertion ' + selector + ' annotation')]
    .map(n => n.textContent);
  const labels = [...card().querySelectorAll('.chat-citation-assertion .katex-display .tag')].map(tag => {
    const block = tag.closest('.arxiv-math-block');
    const terms = [...tag.parentElement.querySelectorAll(':scope > .base')];
    const gap = tag.getBoundingClientRect().left - Math.max(...terms.map(n => n.getBoundingClientRect().right));
    block.scrollLeft = block.scrollWidth;
    const label = tag.getBoundingClientRect(), clip = block.getBoundingClientRect();
    return {gap, scrollable:block.scrollWidth > block.clientWidth,
      reachable:label.width > 0 && label.right <= clip.right + 1 && label.left >= clip.left - 1};
  });
  const result = {body:[...node.querySelectorAll('annotation')].map(n => n.textContent),
    display:tex('.katex-display'), inline:tex('.arxiv-math-inline'),
    labels,
    tags:card().querySelectorAll('.katex-display .tag').length,
    errors:card().querySelectorAll('[data-math-status=failed],.katex-error').length};
  marker.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  renderer.prune([]);
  node.remove();
  return result;
}

async function checkCitations(page) {
  const run = (...args) => page.evaluate(turn => window.checkCard(turn),citationCase(...args));
  const display = text => ({type:'display_math',text});
  const numbered = 'z=\\frac{1}{3}\\tag{3}';
  const card = await run([[display(numbered),{type:'inline_math',text:'x_i'},display('u=v+w')]],0,
    ['\\['+numbered+'\\]', '\\(x_i\\)', 'v+w']);
  assert.deepEqual(card.body,[numbered,'x_i','u=v+w']);
  assert.deepEqual(card.display,[numbered]);
  assert.deepEqual(card.inline,['x_i','v+w']);
  assert.equal(card.tags,1);
  assert.equal(card.errors,0);

  const fraction = '\\frac{8}{20}', whole = display(fraction), part = display('p='+fraction);
  const repeated = [];
  for (const order of [[whole,part],[part,whole]]) for (const cited of [0,1]) {
    const result = await run(order.map(item => [item]),cited,[fraction]);
    const full = order[cited] === whole;
    assert.deepEqual(result.display,full ? [fraction] : []);
    assert.deepEqual(result.inline,full ? [] : [fraction]);
    assert.equal(result.errors,0);
    repeated.push(full ? 'block' : 'inline');
  }
  const ambiguous = await run([[whole,part]],0,[fraction]);
  assert.deepEqual(ambiguous.inline,[fraction]);
  assert.deepEqual(ambiguous.display,[]);
  // The compact wire format can point at a different, earlier copy of the same TeX.
  const packed = citationCase([[part],[whole]],1,[fraction]);
  const use = packed.evidenceTrace.citation_details[0].uses[0];
  use.assertion_range = [packed.text.indexOf(fraction),fraction.length];
  delete use.assertion;
  const restored = await page.evaluate(turn => window.checkCard(turn),packed);
  assert.deepEqual(restored.display,[fraction]);
  assert.equal(restored.errors,0);
  const code = await run([[whole],[{type:'inline_code',text:fraction}]],0,[fraction]);
  assert.deepEqual([...code.display,...code.inline],[]);
  const cut = await run([[whole]],0,['8']);
  assert.deepEqual([...cut.display,...cut.inline],[]);
  const long = 'y='+'x_1+'.repeat(32)+'x_2\\tag{123}';
  const wide = await run([[display(long)]],0,[long]);
  assert.deepEqual(wide.display,[long]);
  assert.equal(wide.errors,0);
  assert.equal(wide.tags,1);
  assert.ok(wide.labels[0].scrollable);
  for (const label of [...card.labels,...wide.labels]) {
    assert.ok(Number.isFinite(label.gap) && label.gap > 0 && label.reachable,JSON.stringify(label));
  }
  return {...card,repeated,longTag:wide.labels[0]};
}

// Inject the tests in module scope instead of exporting test-only product APIs.
async function fixture({pairs, papers}) {
  const expect = (ok, msg) => { if (!ok) throw Error(msg); };
  const sample = 'Cohort B: \\(8/20=2/5\\) [txt-0001-abcdef12]\n\n| Group | Count |\n| --- | --- |\n| B | 8 |';
  const evidence = {mode:'evidence',source_id:'qa-source',citation_ids:['txt-0001-abcdef12']};
  const now = new Date().toISOString();
  const requestId = 'test', id = 'active';
  chatTurns = Array.from({length:pairs*2+2}, (_,i) => {
    const pending = i === pairs*2+1;
    return {id:pending ? id : 'turn'+i, role:i%2?'assistant':'user',
      requestId:i>=pairs*2?requestId:'r'+Math.floor(i/2), deliveryMode:'queue',
      kind:pending?'pending':'', chatMode:'evidence', createdAt:now,
      text:pending?'Working':i%2 ? i===1 ? sample : 'Compare cohort estimates across two independent samples.' : 'What is the difference?',
      evidenceTrace:i===1?evidence:null,activityEvents:[]};
  });
  let state = {status:'running', delivery_mode:'queue', chat_mode:'evidence',activity_events:[]};
  let historyStatus;
  apiJson = async path => {
    if (path === '/api/history/status') return historyStatus;
    if (!path.startsWith('/api/chat-turn?')) throw Error('Unexpected route: '+path);
    return state;
  };
  sleep = async () => { activeStatusRequestId=''; terminalStatusRequestId=requestId; };
  const poll = async () => {
    activeStatusRequestId=requestId;
    terminalStatusRequestId='';
    await pollChatTurn(requestId, id);
  };
  await loadKatex();
  renderChatTurns();
  await poll();
  await document.fonts.ready;
  await new Promise(requestAnimationFrame);
  const earlier = chatMessages.querySelector('[data-turn-id="turn1"]');
  const cite = earlier.querySelector('button[data-citation-id]');
  expect(cite && earlier.querySelectorAll('tbody tr').length===1,'expected cited table');
  const formula = earlier.querySelector('.katex');
  expect(formula, 'expected typeset math');
  const oldClear = chatMessages.replaceChildren.bind(chatMessages);
  let clears=0;
  chatMessages.replaceChildren=(...args)=>{clears++; return oldClear(...args);};
  const median = times => times.sort((a,b)=>a-b)[Math.floor(times.length/2)];
  const activity = () => chatMessages.lastElementChild.querySelector('.chat-activity');
  const summary = activity().querySelector('summary');
  summary.focus({preventScroll:true});
  let rerenders=0, jumps=0, repeated=0;
  const times=[];
  for (let k=0;k<=15;k++) {
    state.activity_events = [{kind:'semantic_reviewed',title:'Review '+k,status:'active',text:'Checking statement '+k}];
    chatMessages.scrollTop=140;
    const top=chatMessages.scrollTop;
    expect(chatMessages.scrollHeight-top-chatMessages.clientHeight>48,'scroll fixture too short');
    clears=0;
    const t=performance.now();
    await poll();
    const end=chatMessages.scrollTop;
    if (k) {
      times.push(performance.now()-t);
      rerenders+=clears;
      if (Math.abs(top-end)>1) jumps++;
    }
    expect(activity().textContent.includes('Review '+k),'activity was not refreshed');
    clears=0;await poll(); repeated+=clears;
  }
  const stable = earlier.isConnected && cite.isConnected && formula.isConnected && document.activeElement===summary;
  activity().open=false;
  chatMessages.scrollTop=chatMessages.scrollHeight;
  state.activity_events.push({kind:'citations',title:'Citations',status:'active'});
  await poll();
  expect(!activity().open && chatMessages.scrollHeight-chatMessages.clientHeight-chatMessages.scrollTop<3,'disclosure or follow-tail lost');
  chatTurns.at(-1).waitingStartedAt='2020-01-01T00:00:00Z';
  await poll();
  expect(chatMessages.lastElementChild.querySelector('.chat-waiting-companion'),'delayed companion');
  const pendingHTML=chatMessages.lastElementChild.outerHTML;
  apiJson = async () => { activeStatusRequestId='newer'; return {...state,status:'complete',assistant_message:'obsolete'}; };
  await poll();
  expect(chatMessages.lastElementChild.outerHTML===pendingHTML,'late response replaced newer request');
  loadResearchSuggestions=async()=>{};
  apiJson=async()=>({...state,status:'complete',assistant_message:sample,evidence_trace:evidence});
  await poll();
  const final=chatMessages.lastElementChild;
  await new Promise(requestAnimationFrame);
  expect(!final.dataset.kind && final.querySelector('button[data-citation-id]') && final.querySelector('.katex')
    && final.querySelectorAll('tbody tr').length===1 && !final.querySelector('.chat-waiting-companion'),'completed answer integrity');
  for (const [status, kind] of [['failed','error'], ['cancelled','stopped']]) {
    Object.assign(chatTurns.at(-1), {kind:'pending', pollSignature:'', text:'Working'});
    renderChatTurns();
    apiJson=async()=>({...state,status,cancelled:status==='cancelled'});
    await poll();
    expect(chatMessages.lastElementChild.dataset.kind===kind && !activeStatusRequestId,'incorrect terminal state');
  }
  if (pairs === 20) {
    let viewerActions = 0;
    finalizeQuickViewerExecution = async () => { viewerActions++; };
    for (const mode of ['quick', 'evidence', 'history']) {
      for (const message of [null, '', ' \t\n', '\u200b\ufeff', {invalid:true}]) {
        Object.assign(chatTurns.at(-1), {kind:'pending', pollSignature:'', text:'Working'});
        const damaged = {...state, chat_mode:mode, status:'complete', assistant_message:message,
          evidence_trace:evidence, activity_events:[{kind:'completed',title:'Response complete',status:'complete'}]};
        apiJson=async()=>damaged;
        await poll();
        const turn=chatTurns.at(-1);
        expect(turn.kind==='error' && !activeStatusRequestId && !turn.evidenceTrace, 'empty answer accepted');
        expect(!turn.activityEvents.some(e=>e.kind==='completed') && !archivedAnswerTurn(damaged,1), 'false approval');
        expect(!conversationContextForRequest().some(t=>t.text===turn.text || t.text==='Completed'), 'phantom context');
      }
    }
    expect(viewerActions===0,'a blank response initiated a document action');
    for (const text of ['0','Completed','\u2205','  Yes.\n']) {
      expect(chatViewForState({status:'complete', assistant_message:text}).text===text, 'valid response changed');
    }
  }
  historySurface.hidden=false;
  documentSurface.hidden=true;
  historyLibraryMenu.hidden=false;
  const library = Array.from({length:papers},(_,i)=>({source_id:'paper'+i,studied:true,source_name:'Paper '+i,
    title:'Title '+i,source_type:'upload',page_count:8,ready:true,knowledge_registered:true,history_status:'ready',reader_available:true}));
  const nodes=library.map((s,i)=>({id:'n'+i, label:s.title, radius:4, x:i%25*20, y:Math.floor(i/25)*20,
    degree:0, community:0, source_ids:[s.source_id]}));
  historyGraphView.nodes=nodes;
  historyState={graph_snapshot:'graph',snapshot:'snap',library};
  historyStatus={graph_snapshot:'graph',source_enrichment:Object.fromEntries(library.map(s=>[s.source_id,{status:'complete',baseline:'complete'}]))};
  apiJson=async path=>{expect(path==='/api/history/status','unexpected history path');return historyStatus;};
  await refreshHistoryState();
  const rows = () => Array.from(historyLibraryList.children);
  const lookup = n=>historyLibraryList.querySelector('[data-open-history-source-id="paper'+n+'"]');
  expect(rows().length===papers && lookup(3),'library population');
  expect(historyLibraryList.offsetHeight>0,'hidden library');
  const control=lookup(4);
  expect(control.previousElementSibling.getAttribute('aria-label')==='Focus Title 4 in knowledge graph','focus label');
  control.focus({preventScroll:true});
  const histTimes=[[],[]], mutations=[0,0], discarded=[0,0];
  const delivered=[];
  const observer=new MutationObserver(records=>delivered.push(...records));
  observer.observe(historyLibraryList,{subtree:true,childList:true,attributes:true,characterData:true});
  for(let i=0;i<16;i++){
    const change=i%2;
    const before=rows();
    if(change)historyStatus.source_enrichment.paper3.status=i%4===1?'active':'complete';
    const t=performance.now();
    await refreshHistoryState();
    void historyLibraryList.offsetHeight;
    histTimes[change].push(performance.now()-t);
    const records=[...delivered.splice(0),...observer.takeRecords()];
    const touched=new Set(records.map(r=>r.target.closest?.('.history-paper-row')).filter(Boolean));
    const removed=before.filter(r=>!r.isConnected).length;
    discarded[change]=Math.max(discarded[change],removed);
    mutations[change]=Math.max(mutations[change],touched.size+removed);
    expect(lookup(3).closest('.history-paper-row').textContent.includes('Updating knowledge')===
      (historyStatus.source_enrichment.paper3.status==='active'),'stale enrichment label');
  }
  observer.disconnect();
  const held=control===lookup(4) && control===document.activeElement;
  historyLibraryManaging=true;
  renderHistoryLibrary();
  expect(!lookup(4) && historyLibraryList.querySelector('[data-archive-group-key]'),'manage mode');
  historyState.library[4].archived=true;
  renderHistoryLibrary();
  expect(historyLibraryList.querySelector('[data-archived="true"]')?.textContent==='Restore','archive');
  historyLibraryManaging=false;
  renderHistoryLibrary();
  expect(!lookup(4),'archived item visible');
  historyState.library[4].archived=false;
  historyGraphView.nodes=[];
  renderHistoryLibrary();
  expect(lookup(4).previousElementSibling.disabled,'stale graph membership');
  historyGraphView.nodes=[nodes[4]];
  historyGraphView.focusGroupKey='source:paper4';
  renderHistoryLibrary();
  expect(lookup(4).previousElementSibling.getAttribute('aria-pressed')==='true' && !lookup(4).previousElementSibling.disabled,'focus or knowledge membership');
  historyLibrarySearch.value='__no_such_paper__';
  renderHistoryLibrary();
  expect(historyLibraryList.querySelector('.history-empty'),'search');
  historyLibrarySearch.value='';
  renderHistoryLibrary();
  expect(rows().length===papers,'clear search');
  historyState.library[4].source_fingerprint='same';
  historyState.library[5].source_fingerprint='same';
  historyState.library[4].reader_available=false;
  renderHistoryLibrary();
  expect(rows().length===papers-1 && !lookup(4) && lookup(5)?.previousElementSibling.textContent.includes('2 imports merged'),
    'duplicate representative');
  historyState.library[4].reader_available=true;
  historyState.library[5].archived=true;
  renderHistoryLibrary();
  expect(lookup(4)?.disabled===false && !lookup(5),'old representative action still present');
  const first=historyState.library[0];
  first.title='000 <span>example</span>';
  renderHistoryLibrary();
  expect(rows()[0].querySelector('.history-paper-title').textContent===first.title
    && !rows()[0].querySelector('.history-paper-title span'),'ordering or unescaped title');
  expect(rows()[0].firstElementChild.getAttribute('aria-label')==='Focus '+first.title+' in knowledge graph','renamed focus label');
  return {rerenders,jumps,repeated,stable,chatMs:median(times),discarded,mutations,held,
    idleMs:median(histTimes[0]),updateMs:median(histTimes[1])};
}

try {
  const sizes = values['cards-only'] ? [[20,50]] : [[20,50],[50,250],[100,500]];
  for(const width of [1300,390]) for(const [pairs,papers] of sizes){
    const page=await browser.newPage({viewport:{width,height:840},serviceWorkers:'block'});
    page.on('pageerror',e=>errors.push(e.stack || e.message));
    await page.route('**/*',async route=>{
      const u=new URL(route.request().url());
      if (u.origin!==origin) {errors.push('nonlocal request');return route.abort();}
      if(u.pathname==='/')return route.fulfill({contentType:'text/html',body:html.slice(0,html.indexOf(bootstrap))
        +'window.checkCard='+checkCard.toString()+';window.exercise='+fixture.toString()+';</script></body></html>'});
      if(u.pathname.startsWith('/api/'))return route.fulfill({contentType:'application/json',body:'{}'});
      const file=resolve(app,'.'+u.pathname);
      if(!file.startsWith(app+sep) || !mime[extname(file)])return route.abort();
      return route.fulfill({path:file,contentType:mime[extname(file)]});
    });
    await page.goto(origin+'/');
    if (!values.measure && pairs === 20) {
      const card = await checkCitations(page);
      if (values['cards-only']) {
        report.runs.push({width,...card});
        await page.close();
        continue;
      }
    }
    const session=await page.context().newCDPSession(page);
    const result=await page.evaluate(args=>window.exercise(args),{pairs,papers});
    await session.send('HeapProfiler.collectGarbage');
    const heap=await session.send('Runtime.getHeapUsage');
    report.runs.push({width,pairs,papers,...result,heapBytes:heap.usedSize});
    await page.close();
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify(report));
  if(values.output) writeFileSync(values.output,JSON.stringify(report,null,2)+'\n');
  if(!values.measure && !values['cards-only']) for(const run of report.runs){
    assert.equal(run.rerenders+run.jumps+run.repeated,0);
    assert.ok(run.stable && run.held);
    assert.deepEqual(run.discarded,[0,0]);
    assert.deepEqual(run.mutations,[0,1]);
  }
  if(values.compare){
    const base=JSON.parse(readFileSync(values.compare,'utf8'));
    assert.equal(report.browser,base.browser);
    for(const [i,item] of report.runs.entries()){
      const old=base.runs[i];
      for(const key of ['width','pairs','papers']) assert.equal(item[key],old[key]);
      for(const key of ['chatMs','idleMs','updateMs']) assert.ok(item[key] <= old[key]*1.25+2, key+' regression');
      assert.ok(item.heapBytes <= old.heapBytes*1.25+1048576, 'retained heap regression');
    }
  }
} finally { await browser.close(); }
