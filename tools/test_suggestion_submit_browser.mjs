// Offline DOM regression. Every API path is intercepted; nothing is submitted to a real server.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {dirname, extname, resolve, sep} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';

const app = resolve(dirname(fileURLToPath(import.meta.url)), '../plugins/docpin/app');
const base = 'https://docpin-fixture.invalid';
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
function localAsset(route) {
  const p = new URL(route.request().url()).pathname;
  const file = resolve(app, '.' + (p === '/' ? '/index.html' : p));
  if (!file.startsWith(app + sep)) return route.abort();
  let body;
  try { body = readFileSync(file); }
  catch (error) { if (error.code !== 'ENOENT') throw error; return route.fulfill({status: 404, body: ''}); }
  return route.fulfill({body, contentType: mime[extname(file)] || 'application/octet-stream'});
}

const matches = (r, method, name) => r.method() === method && new URL(r.url()).pathname === name;
const deferred = () => {
  let release;
  const promise = new Promise(r => { release = r; });
  return {promise, release};
};

const fixtureQuestion = 'How many members of cohort B passed? Give the count and cite the PDF passage.';
const draftQuestion = 'My own draft: what is the total cohort size?';
const changedDraft = 'I changed my own question while the recommendation was checked.';
const head = '20261202T010000Z-000000000001';
const older = '20261202T005900Z-000000000002';
const accepted = '20261202T010100Z-000000000003';
const source = {source_type: 'pdf', source_id: '20261202T005500Z-000000000004', name: 'Synthetic cohort.pdf', page_count: 1};
const alternateSource = {...source, source_id: '20261202T010200Z-000000000005', name: 'Synthetic alternate.pdf'};
const answer = 'Eight of the twenty members of cohort B passed.';
const earlier = 'This is the synthetic earlier answer version.';
const suggestion = {ok: true, status: 'ready', request_id: head, source_id: source.source_id,
  answer_sha256: digest(answer), context_sha256: digest('synthetic-context'), policy_version: 2,
  items: [{kind: 'verify', question: fixtureQuestion}]};
const binding = ({request_id, answer_sha256, context_sha256, policy_version}) => ({request_id, answer_sha256,
  ...(context_sha256 === undefined ? {} : {context_sha256}), ...(policy_version === undefined ? {} : {policy_version})});
const chat = {ok: true, request_id: head, status: 'complete', delivery_mode: 'queue', chat_mode: 'evidence',
  ...source, user_message: 'Summarize the synthetic cohort.', assistant_message: answer,
  revision: {root_id: older, previous_answer_id: older}};

function fixturePdf(label = 'Cohort B: 20 members; 8 passed.') {
  const stream = `BT /F1 12 Tf 20 200 Td (${label}) Tj ET\n`;
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 360 240] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    `<< /Length ${stream.length} >>\nstream\n${stream}endstream`, '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
  let pdf = '%PDF-1.4\n';
  const offsets = objects.map((obj, i) => {
    const offset = pdf.length;
    pdf += `${i + 1} 0 obj\n${obj}\nendobj\n`;
    return offset;
  });
  return Buffer.from(pdf + `xref\n0 6\n0000000000 65535 f \n${offsets.map(n => `${String(n).padStart(10, '0')} 00000 n \n`).join('')}`
    + `trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n${pdf.length}\n%%EOF\n`);
}
const pdf = fixturePdf();
const mime = {'.html': 'text/html', '.js': 'application/javascript', '.mjs': 'application/javascript', '.css': 'text/css',
  '.woff2': 'font/woff2', '.svg': 'image/svg+xml', '.png': 'image/png', '.wasm': 'application/wasm'};

async function browserContext(browser, mode = 'evidence') {
  const ctx = await browser.newContext({serviceWorkers: 'block', viewport: {width: 1440, height: 900}});
  await ctx.addInitScript(initialMode => {
    localStorage.setItem('pdf_annotation_chat_mode', initialMode);
    // A value written and cleared in one event loop turn is still a composer leak.
    window.composerWrites = [];
    for (const type of [HTMLTextAreaElement, HTMLInputElement]) {
      const desc = Object.getOwnPropertyDescriptor(type.prototype, 'value');
      Object.defineProperty(type.prototype, 'value', {...desc, set(value) {
        if (this.id === 'chat-input' || this.id === 'task-input') window.composerWrites.push(String(value));
        desc.set.call(this, value);
      }});
    }
  }, mode);
  return ctx;
}

const composer = page => page.getByTestId('chat-input');
const send = page => page.getByTestId('chat-send');
const button = (page, question = fixtureQuestion) => page.getByTestId('research-suggestions').getByRole('button').filter({hasText: question});
const replace = page => page.getByRole('button', {name: 'Replace and send', exact: true});
const status = page => page.locator('#chatStatus');
const shownQuestion = (page, text) => page.locator('.chat-turn[data-role="user"]').getByText(text, {exact: true});
const composerContains = (page, question = fixtureQuestion) => page.evaluate(q =>
  window.composerWrites.some(value => value.includes(q)) ||
  ['chat-input', 'task-input'].some(id => document.getElementById(id)?.value.includes(q)), question);
const noComposerLeak = async (page, question) => assert.equal(await composerContains(page, question), false,
  'recommendation was written into a composer field');
// Bound the negative observation beyond the fetch continuation and subsequent event dispatch.
const settle = async () => new Promise(resolve => setTimeout(resolve, 180));

async function fixture(browser, exercise, origin, serveAsset) {
  if (exercise.managed) origin = 'http://127.0.0.1:39171';
  const ctx = await browserContext(browser, exercise.history ? 'history' : 'evidence');
  const page = await ctx.newPage();
  page.setDefaultTimeout(exercise.managed ? 8000 : 3800);
  const faults = [];
  page.on('pageerror', error => faults.push(String(error.stack || error).slice(0, 1000)));
  const reads = [], writes = [], apiReads = new Set();
  const updater = {enabled: true, installation: exercise.installation, instance: 'a'.repeat(32), version: '0.1.50', mode: 'auto', selected: true,
    revision: 1, online: true, phase: 'preparing', ticket: null,
    offer: {version: '0.1.51', commit: 'b'.repeat(40), zip_sha256: 'c'.repeat(64)}};
  const activity = [];
  let configAvailable = !exercise.configFails;
  let current = source;
  let missedLookup = false;
  let refresh = null;
  let heldPost = null;
  const gates = [];
  const hold = () => {
    const gate = deferred();
    gates.push(gate);
    return gate;
  };
  await ctx.route('**/*', async route => {
    const req = route.request();
    const u = new URL(req.url());
    if (u.origin !== origin) return route.abort();
    const p = u.pathname;
    const json = (body, status = 200) => route.fulfill({status, json: body});
    if (p === '/api/app-updates') {
      const body = req.postDataJSON();
      if (body?.action?.startsWith('watch-')) return route.abort();
      if (body) activity.push(body);
      return updater.error ? json({}, updater.error) : json(updater);
    }
    if (p === '/healthz') return json({ok: true, runtime: {instance_id: updater.instance}});
    if (exercise.history) {
      if (p === '/api/history') return json({ok: true, snapshot: 's1', sources: [], submission_scope: 'a'.repeat(32),
        submission_installation: exercise.installation,
        graph: {revision: 1, nodes: [{id: 'a', kind: 'concept', label: 'Study', source_ids: [source.source_id]}],
          edges: [], main_node_id: 'a'}});
      if (p === '/api/history/status') return json({ok: true, snapshot: 's1'});
      if (p === '/api/chat-latest') return json({ok: true, chat: null});
      if (p === '/api/config' && !configAvailable) return json({error: 'unavailable'}, 503);
    }
    if (req.method() === 'POST' && p === '/api/request') {
      const body = req.postDataJSON();
      const ordinal = writes.push(body);
      if (heldPost) await heldPost.promise;
      if (exercise.lostReceipt) return route.abort();
      return exercise.conflict || (exercise.racingTabs && ordinal > 1)
        ? json({ok: false, error: 'The research suggestion has changed.'}, 409)
        : json({ok: true, request_id: accepted}, 201);
    }
    if (req.method() === 'POST' && p === '/api/paper') {
      current = alternateSource;
      return json({ok: true, source: current, submission_installation: exercise.installation,
        submission_scope: exercise.managed ? 'a'.repeat(32) : undefined}, 201);
    }
    if (!['GET', 'HEAD'].includes(req.method())) return route.abort();
    if (p.startsWith('/api/')) apiReads.add(p);
    if (p === '/api/state') return json({ok: true, source: current, submission_installation: exercise.installation,
      submission_scope: exercise.managed ? 'a'.repeat(32) : undefined});
    if (p === '/api/config') return json({auth_required: false, max_pdf_bytes: 83886080,
      submission_receipts: Boolean(exercise.lostReceipt || exercise.receipts || exercise.managed)});
    if (p === '/api/request-receipt') {
      if (writes.length && !missedLookup) {
        missedLookup = true;
        return route.abort();
      }
      const id = req.headers()['x-docpin-submission'];
      return json({scope: 'a'.repeat(32), head: writes.length ? accepted : head,
        request_id: id && id === writes[0]?.submission?.operation_id ? accepted : ''});
    }
    if (p === '/api/agent-settings') return json({ok: true, models: [], worker_online: false});
    if (p === '/api/annotations') return json({ok: true, source_id: current.source_id, revision: 0, annotations: []});
    if (p === '/api/paper') return route.fulfill({body: pdf, contentType: 'application/pdf'});
    if (p === '/api/document') return json({ok: true, source_id: current.source_id, pages: []});
    if (p === '/api/chat-latest' && exercise.lostReceipt && writes.length) {
      return json({ok: true, chat: {...chat, request_id: accepted, user_message: fixtureQuestion,
        assistant_message: 'Accepted recommendation.'}, answer_count: 1, is_latest: true});
    }
    if (p === '/api/chat-latest') return json({ok: true, chat, answer_count: 2, is_latest: true});
    if (p === '/api/chat-version') return json({ok: true, answer_number: 1,
      chat: {...chat, request_id: older, assistant_message: earlier, revision: {root_id: older}}});
    if (p === '/api/chat-turn') return json({...chat, ...current, request_id: accepted,
      user_message: writes.at(-1)?.task, assistant_message: 'Synthetic transport acknowledgement.'});
    if (p === '/api/research-suggestions') {
      const id = u.searchParams.get('request_id');
      reads.push(id);
      if (exercise.lostReceipt && writes.length) return json({ok: true, status: 'empty', items: []});
      if (id !== head) return json({ok: true, status: 'empty', items: []});
      const pending = refresh;
      if (pending) await pending.gate.promise;
      return json(pending?.body || suggestion);
    }
    if (p.startsWith('/api/')) return json({ok: true});
    return serveAsset(route);
  });
  const startGet = async (activate, body = suggestion) => {
    refresh = {gate: hold(), body};
    const seen = page.waitForRequest(r => matches(r, 'GET', '/api/research-suggestions'));
    await Promise.all([seen, activate()]);
    return async () => {
      const result = page.waitForResponse(r => matches(r.request(), 'GET', '/api/research-suggestions'));
      refresh.gate.release();
      await result;
    };
  };
  const verifyPosted = async (question = fixtureQuestion, expectedBinding = binding(suggestion)) => {
    await settle();
    assert.equal(writes.length, 1, 'wrong number of /api/request attempts');
    const [body] = writes;
    assert.equal(body.task, question);
    assert.equal(body.source_id, source.source_id);
    assert.equal(body.chat_mode, 'evidence');
    assert.deepEqual(body.research_suggestion, expectedBinding ?? undefined);
    await noComposerLeak(page);
  };
  const verifyRefused = async value => {
    await settle();
    assert.equal(writes.length, 0, 'stale recommendation attempted POST /api/request');
    assert.equal(await composer(page).inputValue(), value);
    assert.equal(await shownQuestion(page, fixtureQuestion).count(), 0);
    await noComposerLeak(page);
  };
  try {
    await page.goto(origin, {waitUntil: 'domcontentloaded'});
    if (exercise.history) await page.waitForFunction(() =>
      document.querySelector('#chat-mode-history').getAttribute('aria-pressed') === 'true'
      && !document.querySelector('#chat-input').disabled);
    else await button(page).waitFor();
    if (exercise.managed) await page.locator('#app-updates-toggle').waitFor();
    assert.equal(await composer(page).inputValue(), '');
    await exercise.run({page, getReads: () => reads.length, writes, startGet, verifyPosted, verifyRefused,
      updater, activity, hold, restoreConfig: () => { configAvailable = true; },
      holdPost: () => (heldPost = hold()).release, async openPeer() {
        const peer = await ctx.newPage();
        peer.setDefaultTimeout(3800);
        peer.on('pageerror', error => faults.push(error.message));
        await peer.goto(origin, {waitUntil: 'domcontentloaded'});
        await button(peer).waitFor();
        return peer;
      }});
    assert.deepEqual(faults, [], 'page script errors');
    return {name: exercise.name, ok: true, request_posts_intercepted: writes.length};
  } catch (error) {
    return {name: exercise.name, ok: false, request_posts_intercepted: writes.length,
      error: String(error.stack || error).slice(0, 2000), page_errors: faults, fixture_api_reads: [...apiReads],
      suggestion_reads: reads, recommendation_in_composer: await composerContains(page).catch(() => null),
      ui_status: await status(page).textContent({timeout: 500}).catch(() => '')};
  } finally {
    for (const gate of gates) gate.release();
    await ctx.close();
  }
}

async function pendingInputs(page) {
  const box = await send(page).boundingBox();
  assert.ok(box, 'Send control is absent');
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await page.keyboard.press('Enter');
  // Also exercise queued DOM events whose targets became disabled after they were queued.
  await send(page).dispatchEvent('click');
  await composer(page).dispatchEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true});
}

const first = {ok: true, chat_mode: 'history', delivery_mode: 'queue', status: 'complete', request_id: accepted,
  user_message: 'Question one', assistant_message: 'Completed answer one.'};
const second = {...first, request_id: '20261202T010102Z-000000000222',
  user_message: 'Question two', assistant_message: 'Completed answer two.'};
const pulse = page => page.evaluate(() => window.dispatchEvent(new Event('online')));

async function selectCohort(page) {
  const span = page.locator('.text-layer span').filter({hasText: 'Cohort B'}).first();
  await span.waitFor();
  await page.locator('#textMode').click();
  const b = await span.boundingBox();
  await page.mouse.move(b.x + 1, b.y + b.height / 2);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width - 2, b.y + b.height / 2, {steps: 15});
  await page.mouse.up();
}

const cases = [
  {name:'startup-identity-during-file-check', managed:true, installation:'c'.repeat(32),
    async run({page, hold, writes}) {
      const startup = hold();
      await page.route('**/api/app-updates', r => r.fulfill({status:503,json:{}}));
      await page.route('**/api/state', async r => {
        await startup.promise;
        return r.fulfill({json:{ok:true,source,submission_scope:'a'.repeat(32),submission_installation:'c'.repeat(32)}});
      });
      const delayed = page.waitForRequest('**/api/state');
      await page.reload({waitUntil:'domcontentloaded'});
      await delayed;
      await page.evaluate(() => {
        const read = File.prototype.arrayBuffer;
        File.prototype.arrayBuffer = async function() {
          await new Promise(resolve => { window.resumeReading = resolve; });
          return read.call(this);
        };
      });
      await page.route('**/api/paper?filename=*', r => r.fulfill({status:409,json:{error:'Installation changed'}}));
      await page.getByTestId('source-upload-input').setInputFiles({name:alternateSource.name, mimeType:'application/pdf', buffer:pdf});
      await page.waitForFunction(() => typeof window.resumeReading === 'function');
      const initial = page.waitForResponse('**/api/state');
      startup.release();
      await (await initial).finished();
      await settle();
      const request = page.waitForRequest('**/api/paper?filename=*');
      await page.evaluate(() => window.resumeReading());
      const headers = (await request).headers();
      assert.equal(headers['x-docpin-installation'],'c'.repeat(32));
      assert.equal(headers['x-docpin-research'],'a'.repeat(32));
      assert.equal(writes.length,0);
    }
  },
  {name:'late-startup-after-library', managed:true, async run({page, hold, writes}) {
    const initial = hold();
    await page.route('**/api/state', async r => {
      await initial.promise;
      return r.fulfill({json:{ok:true, source, submission_scope:'a'.repeat(32)}});
    });
    const pending = page.waitForRequest('**/api/state');
    await page.reload({waitUntil:'domcontentloaded'});
    await pending;
    await page.route('**/api/chat-latest', r => r.fulfill({json:{ok:true,chat:null}}));
    await page.route('**/api/request-receipt', r => r.fulfill({json:{scope:'a'.repeat(32),head:'',request_id:''}}));
    await page.route('**/api/history', r => r.fulfill({json:{ok:true, submission_scope:'a'.repeat(32), snapshot:'b',
      library:[{...alternateSource,studied:true,reader_available:true,ready:true}],
      graph:{revision:1,nodes:[{id:'b',kind:'concept',label:'Study',source_ids:[alternateSource.source_id]}],edges:[],main_node_id:'b'}}}));
    await page.route('**/api/history/open', r => r.fulfill({json:{ok:true,source:alternateSource}}));
    await page.route('**/api/paper?*', r => r.fulfill({body:fixturePdf('Cohort B: 72 members; 5 passed.'),
      contentType:'application/pdf',headers:{'X-DocPin-Source-Id':alternateSource.source_id}}));
    await page.locator('#chat-mode-history').click();
    await page.locator('#history-library-toggle').click();
    await page.locator('#history-library-list [data-open-history-source-id]').click();
    await page.locator('.text-layer span').filter({hasText:'72 members'}).first().waitFor();
    const reply = page.waitForResponse('**/api/state');
    initial.release();
    await (await reply).finished();
    await settle();
    await selectCohort(page);
    await page.locator('#task-input').fill(draftQuestion);
    await page.locator('#task-input').press('Enter');
    await settle();
    assert.equal(writes.length,1);
    assert.equal(writes[0].source_id,alternateSource.source_id);
    assert.match(writes[0].selected_text,/72 members/);
  }},
  ...['replacement','unmanaged','original'].map(target => ({
    name: 'first-import-' + target, managed: true, installation: 'c'.repeat(32),
    async run({page, updater, writes}) {
      Object.assign(updater, {phase: 'current', offer: null, ticket: null});
      await page.route('**/api/config', r => r.fulfill({status:503, json:{}}), {times:1});
      const failed = page.waitForResponse('**/api/config');
      await page.reload({waitUntil:'domcontentloaded'});
      assert.equal((await failed).status(),503);
      await page.locator('#app-updates-toggle').waitFor();
      let originalHeader;
      await page.route('**/api/paper?filename=*', r => {
        originalHeader = r.request().headers()['x-docpin-installation'];
        const receipt = target === 'unmanaged' ? {} : {submission_installation:
          (target === 'original' ? 'c' : 'd').repeat(32), submission_scope:'a'.repeat(32)};
        return r.fulfill({status:201, json:{...receipt, source:alternateSource}});
      });
      const receipt = page.waitForResponse('**/api/paper?filename=*');
      await page.getByTestId('source-upload-input').setInputFiles({name:alternateSource.name, mimeType:'application/pdf', buffer:pdf});
      await (await receipt).finished();
      await settle();
      assert.equal(originalHeader, 'c'.repeat(32));
      if (target === 'original') await selectCohort(page);
      else assert.equal(await page.locator('.text-layer span').count(), 0);
      assert.equal(writes.length, 0);
    }
  })),
  ...[false,true].flatMap(navigateFirst => [false,true].map(revised => ({
    name: (navigateFirst ? 'library-before-receipt' : 'inline-recovery-other-composer-edit') + (revised ? '-revised' : ''),
    managed:true, installation:'c'.repeat(32), async run({page, writes, hold}) {
    const owner = {submission_scope:'a'.repeat(32), submission_installation:'c'.repeat(32)};
    const deferred = hold();
    let lost = false;
    const acceptedTurn = {...chat, request_id:accepted, revision:null,
      user_message:draftQuestion, assistant_message:'Answered only for the first PDF.'};
    const currentTurn = revised ? {...chat, request_id:'20261202T010101Z-000000000099',
      user_message:'Revised Q1.', assistant_message:'Revised answer for the first PDF.',
      revision:{parent_id:accepted, root_id:accepted, action:'edit', operation_id:'d'.repeat(32),
        previous_answer_id:accepted, previous_answer_count:1}} : acceptedTurn;
    if (revised) acceptedTurn.replaced_by = currentTurn.request_id;
    await page.route('**/api/request', async r => {
      writes.push(r.request().postDataJSON());
      if (writes.length === 2) return r.fulfill({status:201,json:{request_id:second.request_id}});
      await deferred.promise;
      return r.abort();
    });
    await page.route('**/api/request-receipt', r => {
      if (writes.length && !lost) {lost = true; return r.abort();}
      return r.fulfill({json:{scope:owner.submission_scope, installation:owner.submission_installation, head: lost ? currentTurn.request_id : head,
        request_id: lost && r.request().headers()['x-docpin-submission'] === writes[0].submission.operation_id ? accepted : ''}});
    });
    await page.route('**/api/chat-turn?request_id='+accepted, r => r.fulfill({json:acceptedTurn}));
    await page.route('**/api/chat-latest', r => r.fulfill({json:{ok:true,chat:lost ? currentTurn : chat,
      previous_answer:lost && revised ? acceptedTurn : null, is_latest:true, answer_count:lost && revised ? 2 : 1}}));
    await page.route('**/api/history', r => r.fulfill({json:{ok:true, ...owner, snapshot:'b',
      library:[{...alternateSource,studied:true,reader_available:true,ready:true}],
      graph:{revision:1,nodes:[{id:'b',kind:'concept',label:'Study',source_ids:[alternateSource.source_id]}],edges:[],main_node_id:'b'}}}));
    await page.route('**/api/history/open', r => r.fulfill({json:{ok:true, ...owner,source:alternateSource}}));
    await page.route('**/api/paper?*', r => r.fulfill({body:fixturePdf('Cohort B: 72 members; 5 passed.'),
      contentType:'application/pdf',headers:{'X-DocPin-Source-Id':alternateSource.source_id}}));
    await selectCohort(page);
    const field = page.locator('#task-input');
    await field.fill(draftQuestion);
    const post = page.waitForRequest('**/api/request');
    await field.press('Enter');
    await post;
    const priorHead = page.waitForResponse('**/api/chat-latest');
    await page.locator('#chat-mode-history').click();
    await (await priorHead).finished();
    await settle();
    const missed = page.waitForEvent('requestfailed', req => matches(req, 'GET', '/api/request-receipt'));
    deferred.release();
    await missed;
    await composer(page).fill(changedDraft);
    const recover = async () => {
      await composer(page).press('Enter');
      await settle();
      assert.equal(await page.getByText(currentTurn.assistant_message,{exact:true}).count(),1);
    };
    if (!navigateFirst) await recover();
    await page.locator('#history-library-toggle').click();
    await page.locator('#history-library-list [data-open-history-source-id]').click();
    await page.locator('.text-layer span').filter({hasText: '72 members'}).first().waitFor();
    if (navigateFirst) await recover();
    await selectCohort(page);
    assert.equal(writes.length,1);
    assert.match(writes[0].selected_text,/20 members/);
    assert.equal(await composer(page).inputValue(),changedDraft);
    assert.equal(await field.inputValue(),'');
    await send(page).click();
    await settle();
    assert.deepEqual(writes.map(r => r.task),[draftQuestion,changedDraft]);
    assert.equal(writes[1].submission.parent,currentTurn.request_id);
    assert.notEqual(writes[0].submission.operation_id,writes[1].submission.operation_id);
    assert.equal(writes[1].source_id,alternateSource.source_id);
    assert.match(writes[1].selected_text,/72 members/);
    assert.deepEqual(writes[1].conversation_context,[
      {role:'user',text:chat.user_message},{role:'assistant',text:answer},
      {role:'user',text:currentTurn.user_message},{role:'assistant',text:currentTurn.assistant_message}]);
  }}))),
  {name: 'batch-installation-binding', history: true, managed: true, installation: 'c'.repeat(32),
    async run({page}) {
      const calls = [];
      await page.route('**/api/history/batch/**', route => {
        const req = route.request();
        const headers = req.headers();
        const path = new URL(req.url()).pathname;
        calls.push([path, headers['x-docpin-installation'], headers['x-docpin-research']]);
        if (path.endsWith('/control')) return route.fulfill({json: {ok:true, paused:false, jobs:[]}});
        if (calls.length === 2) return route.fulfill({status:201, json:{ok:true, job_id:'accepted'}});
        return route.fulfill({status:409, json:{error:'Research changed.'}});
      });
      await page.locator('#history-batch-toggle').click();
      await page.locator('#history-batch-files').setInputFiles([pdf, fixturePdf('Synthetic second paper')].map(
        (buffer,i) => ({buffer, name:'Study-'+i+'.pdf', mimeType:'application/pdf'})));
      const rejected = page.waitForResponse(r => r.url().includes('/api/history/batch/file?') && r.status() === 409);
      await page.locator('#history-batch-start').click();
      await rejected;
      await settle();
      assert.deepEqual(calls, ['control','file','file'].map(k => ['/api/history/batch/'+k, 'c'.repeat(32), 'a'.repeat(32)]));
    }},
  {name: 'frozen-editor-lease', managed: true, async run({page}) {
    await page.evaluate(() => {
      window.leases = [];
      window.WebSocket = class {
        constructor(url, protocol) { window.leases.push({url, protocol, closed: false}); }
        close() { window.leases.at(-1).closed = true; }
      };
      document.dispatchEvent(new Event('freeze'));
      document.dispatchEvent(new Event('resume'));
    });
    await composer(page).fill(draftQuestion);
    await settle();
    assert.equal(await page.evaluate(() => window.leases.length), 0);
    const opened = await page.evaluate(() => {
      document.dispatchEvent(new Event('freeze'));
      document.dispatchEvent(new Event('freeze'));
      return window.leases;
    });
    assert.equal(opened.length, 1);
    assert.equal(opened[0].url, 'ws://127.0.0.1:39171/api/app-updates');
    assert.match(opened[0].protocol, /^docpin-draft\.a{32}\.[a-f0-9]{32}$/);
    assert.equal(opened[0].closed, false);
    assert.equal(await page.evaluate(() => {
      document.dispatchEvent(new Event('resume'));
      return window.leases[0].closed;
    }), true);
    assert.equal(await composer(page).inputValue(), draftQuestion);
  }},
  ...[true, false].map(reciprocal => ({
    name: reciprocal ? 'edited-history-while-quick' : 'unrelated-history-while-quick',
    managed: true, history: true, async run({page, writes}) {
      let latest = null;
      await page.route('**/api/request-receipt', r => r.fulfill({json: {
        scope: 'a'.repeat(32), head: latest?.request_id || '', request_id: ''
      }}));
      await page.route('**/api/chat-latest', r => r.fulfill({json: {ok: !!latest, chat: latest}}));
      await page.route('**/api/chat-turn?request_id=' + accepted, r => r.fulfill({json: {
        ...first, replaced_by: reciprocal && latest ? second.request_id : ''
      }}));
      await composer(page).fill(first.user_message);
      await composer(page).press('Enter');
      await page.getByText(first.assistant_message, {exact: true}).first().waitFor();
      await page.locator('#chat-mode-quick').click();
      await page.waitForFunction(() => !document.querySelector('#chat-input').disabled);
      latest = {...second, revision: {action: 'edit', parent_id: accepted, root_id: accepted}};
      await composer(page).fill(draftQuestion);
      await send(page).click();
      await settle();
      assert.equal(await composer(page).inputValue(), draftQuestion);
      assert.equal(writes.length, 1);
      assert.equal(await shownQuestion(page, second.user_message).count(), reciprocal ? 1 : 0);
      if (reciprocal) {
        await send(page).click();
        await settle();
        assert.equal(writes.length, 2);
        assert.deepEqual(writes[1].conversation_context, [{role:'user',text: second.user_message},
          {role:'assistant',text: second.assistant_message}]);
      }
    }
  })),
  ...['config', 'state', 'unchanged', 'new-installation', 'unmanaged'].map(which => ({
    name: ['config', 'state'].includes(which) ? 'selection-' + which + '-scope' : 'selection-upload-' + which,
    managed: true, installation: 'c'.repeat(32), async run({page, writes}) {
      const api = '**/api/' + (which === 'state' ? 'state' : 'config');
      await page.route(api, r => r.fulfill({status: 503, json: {error: 'unavailable'}}), {times: 1});
      const failed = page.waitForResponse(api);
      await page.reload({waitUntil: 'domcontentloaded'});
      assert.equal((await failed).status(), 503);
      await page.getByTestId('source-upload-input').setInputFiles({name: alternateSource.name, mimeType: 'application/pdf', buffer: pdf});
      await page.waitForFunction(() => !document.querySelector('#chat-input').disabled);
      await selectCohort(page);
      const field = page.locator('#task-input');
      await field.fill(draftQuestion);
      if (which === 'unmanaged') await page.route('**/api/config', r => r.fulfill({json: {auth_required: false}}));
      await page.route('**/api/request-receipt', r => r.fulfill({json: {
        scope: (['config', 'state'].includes(which) ? 'b' : 'a').repeat(32),
        installation: (which === 'new-installation' ? 'd' : 'c').repeat(32), head: '', request_id: ''
      }}));
      await field.press('Enter');
      await settle();
      assert.equal(writes.length, which === 'unchanged' ? 1 : 0);
      if (writes.length) assert.match(writes[0].selected_text, /Cohort B/);
      else assert.equal(await field.inputValue(), draftQuestion);
    }
  })),
  ...[true, false].map(inline => ({
    name: inline ? 'selection-post-before-history' : 'chat-post-before-history',
    managed: true, async run({page, writes, holdPost}) {
      const turn = {...chat, request_id: accepted, revision: null, user_message: draftQuestion,
        assistant_message: 'Selected text answered.'};
      let latest = chat;
      await page.route('**/api/request-receipt', r => r.fulfill({json: {
        scope: 'a'.repeat(32), head: latest.request_id, request_id: ''
      }}));
      await page.route('**/api/chat-latest', r => r.fulfill({json: {ok: true, chat: latest, is_latest: true}}));
      await page.route('**/api/chat-turn?request_id=' + accepted, r => r.fulfill({json: turn}));
      if (!inline) await composer(page).fill(draftQuestion);
      await selectCohort(page);
      const field = inline ? page.locator('#task-input') : composer(page);
      const release = holdPost();
      const sent = page.waitForRequest('**/api/request');
      if (inline) {
        await field.fill(draftQuestion);
        await field.press('Enter');
      } else await send(page).click();
      await sent;
      await page.locator('#chat-mode-history').click();
      await settle();
      latest = turn;
      release();
      await page.getByText(turn.assistant_message, {exact: true}).first().waitFor();
      await page.locator('#chat-mode-evidence').click();
      await settle();
      if (inline) await selectCohort(page);
      assert.equal(await field.inputValue(), '');
      assert.equal(writes.length, 1);
      assert.match(writes[0].selected_text, /Cohort B/);
    }
  })),
  {name: 'library-peer-head', managed: true, async run({page, writes}) {
    let latest = chat;
    await page.route('**/api/request-receipt', r => r.fulfill({json: {scope: 'a'.repeat(32), head: latest.request_id, request_id: ''}}));
    await page.route('**/api/chat-latest', r => r.fulfill({json: {ok: true, chat: latest}}));
    await page.route('**/api/chat-turn?request_id=' + head, r => r.fulfill({json: chat}));
    await page.route('**/api/history', r => r.fulfill({json: {snapshot: 'b', submission_scope: 'a'.repeat(32),
      library: [{...alternateSource, studied: true, reader_available: true, ready: true}],
      graph: {revision: 1, nodes: [{id: 'b', kind: 'concept', label: 'Study', source_ids: [alternateSource.source_id]}],
        edges: [], main_node_id: 'b'}}}));
    await page.route('**/api/history/open', r => r.fulfill({json: {ok: true, source: alternateSource}}));
    await page.route('**/api/paper?*', r => r.fulfill({body: fixturePdf('Alternate study'), contentType: 'application/pdf',
      headers: {'X-DocPin-Source-Id': alternateSource.source_id}}));
    await page.locator('#chat-mode-history').click();
    await page.locator('#history-library-toggle').click();
    await page.locator('#history-library-list [data-open-history-source-id]').click();
    await page.waitForFunction(() => document.querySelector('#chat-mode-evidence').getAttribute('aria-pressed') === 'true'
      && !document.querySelector('#chat-input').disabled);
    await page.locator('.text-layer span').filter({hasText: 'Alternate study'}).first().waitFor();
    latest = {...second, chat_mode: 'evidence', ...alternateSource};
    await composer(page).fill(draftQuestion);
    await composer(page).press('Enter');
    await settle();
    assert.equal(writes.length, 0);
    assert.equal(await composer(page).inputValue(), draftQuestion);
    assert.equal(await shownQuestion(page, second.user_message).count(), 1);
    await composer(page).press('Enter');
    await settle();
    assert.equal(writes.length, 1);
    assert.equal(writes[0].source_id, alternateSource.source_id);
    assert.equal(writes[0].submission.parent, second.request_id);
    assert.equal(writes[0].conversation_context.at(-1).text, second.assistant_message);
  }},
  {name: 'retry-after-library-document-change', managed: true, async run({page, writes}) {
    await page.route('**/api/request-receipt', r =>
      r.fulfill({json: {scope: 'a'.repeat(32), head, request_id: ''}}));
    await page.route('**/api/request', r => {
      writes.push(r.request().postDataJSON());
      return writes.length === 1 ? r.abort() : r.fulfill({status: 201, json: {request_id: accepted}});
    });
    await page.route('**/api/history', r => r.fulfill({json: {snapshot: 'b',
      library: [{...alternateSource, studied: true, reader_available: true, ready: true}],
      graph: {revision: 1, nodes: [{id: 'b', kind: 'concept', label: 'Study', source_ids: [alternateSource.source_id]}],
        edges: [], main_node_id: 'b'}}}));
    await page.route('**/api/history/open', r => r.fulfill({json: {ok: true, source: alternateSource}}));
    await composer(page).fill(draftQuestion);
    await composer(page).press('Enter');
    await settle();
    await page.locator('#chat-mode-history').click();
    await page.locator('#history-library-toggle').click();
    await page.locator('#history-library-list [data-open-history-source-id]').click();
    await page.waitForFunction(() => document.querySelector('#chat-mode-evidence').getAttribute('aria-pressed') === 'true'
      && !document.querySelector('#chat-input').disabled);
    assert.equal(await composer(page).inputValue(), draftQuestion);
    await composer(page).press('Enter');
    await settle();
    assert.deepEqual(writes.map(w => w.source_id), [source.source_id, alternateSource.source_id]);
    assert.notEqual(writes[0].submission.operation_id, writes[1].submission.operation_id);
  }},
  {name: 'late-post-behind-two-peers', managed: true, history: true, async run({page, writes, holdPost}) {
    const third = {...second, request_id: '20261202T010103Z-000000000333',
      user_message: 'Question three', assistant_message: 'Completed answer three.'};
    let latest = null;
    await page.route('**/api/request-receipt', r =>
      r.fulfill({json: {scope: 'a'.repeat(32), head: latest?.request_id || '', request_id: ''}}));
    await page.route('**/api/chat-latest', r => r.fulfill({json: {ok: !!latest, chat: latest}}));
    for (const t of [first, second, third]) {
      await page.route('**/api/chat-turn?request_id=' + t.request_id, r => r.fulfill({json: t}));
    }
    const release = holdPost();
    const sent = page.waitForRequest('**/api/request');
    await composer(page).fill(first.user_message);
    await composer(page).press('Enter');
    await sent;
    for (const t of [second, third]) {
      latest = t;
      await page.locator('#chat-mode-history').click();
      await shownQuestion(page, t.user_message).waitFor();
    }
    release();
    await page.waitForFunction(() => !document.querySelector('#chat-input').value);
    const follow = page.waitForRequest('**/api/request');
    await composer(page).fill('What came second?');
    await composer(page).press('Enter');
    assert.deepEqual((await follow).postDataJSON().conversation_context.map(t => t.text),
      [first, second, third].flatMap(t => [t.user_message, t.assistant_message]));
    await settle();
    assert.equal(writes.length, 2);
  }},
  {name: 'history-receipt-before-quick', managed: true, history: true, async run({page, writes}) {
    let missed = false;
    await page.route('**/api/request-receipt', r => {
      if (writes.length && !missed) { missed = true; return r.abort(); }
      const op = r.request().headers()['x-docpin-submission'];
      return r.fulfill({json: {scope: 'a'.repeat(32), head: writes.length ? accepted : '',
        request_id: op === writes[0]?.submission.operation_id ? accepted : ''}});
    });
    await page.route('**/api/request', r => {
      writes.push(r.request().postDataJSON());
      return writes.length === 1 ? r.abort() : r.fulfill({status: 201, json: {request_id: second.request_id}});
    });
    await page.route('**/api/chat-latest', r => r.fulfill({json: {ok: !!writes.length, chat: first}}));
    await composer(page).fill(first.user_message);
    await composer(page).press('Enter');
    await settle();
    await page.locator('#chat-mode-quick').click();
    await page.waitForFunction(() => !document.querySelector('#chat-input').disabled);
    await composer(page).fill(draftQuestion);
    await composer(page).press('Enter');
    await settle();
    assert.equal(await composer(page).inputValue(), draftQuestion);
    await composer(page).press('Enter');
    await settle();
    assert.deepEqual(writes.map(w => w.task), [first.user_message, draftQuestion]);
    assert.equal(writes[1].chat_mode, 'quick');
    assert.equal(writes[1].submission.parent, accepted);
  }},
  ...[true, false].map(downgrade => ({
    name: downgrade ? 'managed-reader-cannot-downgrade' : 'managed-reader-rejects-new-installation',
    installation: 'd'.repeat(32), managed: true, history: true, configFails: downgrade,
    async run({page, writes}) {
      if (downgrade) await page.route('**/api/config', r => r.fulfill({json: {auth_required: false}}));
      await page.route('**/api/request-receipt', r =>
        r.fulfill({json: {scope: 'a'.repeat(32), installation: 'e'.repeat(32), head: '', request_id: ''}}));
      await composer(page).fill(first.user_message);
      await composer(page).press('Enter');
      await settle();
      assert.equal(writes.length, 0);
      assert.equal(await composer(page).inputValue(), first.user_message);
      assert.match(await status(page).textContent(), /reopen|research/i);
    }
  })),
  {name: 'edit-after-empty-receipt', managed: true, history: true, async run({page, writes}) {
    await page.route('**/api/request-receipt', r =>
      r.fulfill({json: {scope: 'a'.repeat(32), head: '', request_id: ''}}));
    await page.route('**/api/request', r => {
      writes.push(r.request().postDataJSON());
      return writes.length === 1 ? r.abort() : r.fulfill({status: 201, json: {request_id: second.request_id}});
    });
    for (const text of [first.user_message, second.user_message]) {
      await composer(page).fill(text);
      await composer(page).press('Enter');
      await settle();
    }
    assert.deepEqual(writes.map(w => w.task), [first.user_message, second.user_message]);
    assert.notEqual(writes[0].submission.operation_id, writes[1].submission.operation_id);
  }},
  {name: 'accepted-post-while-view-changes', managed: true, history: true, async run({page, writes, holdPost}) {
    await page.route('**/api/request-receipt', r =>
      r.fulfill({json: {scope: 'a'.repeat(32), head: '', request_id: ''}}));
    await page.route('**/api/chat-turn?request_id=*', route => route.fulfill({json: first}));
    const release = holdPost();
    const sent = page.waitForRequest('**/api/request');
    await composer(page).fill(first.user_message);
    await composer(page).press('Enter');
    await sent;
    await page.locator('#chat-mode-quick').click();
    await settle();
    release();
    await settle();
    assert.equal(writes.length, 1);
    assert.equal(await shownQuestion(page, first.user_message).count(), 1);
    await page.getByText(first.assistant_message, {exact: true}).first().waitFor();
    assert.equal(await composer(page).inputValue(), '');
  }},
  ...[true, false].map(late => ({
    name: late ? 'history-commit-during-resend' : 'history-retry-reuses-ticket',
    managed: true, history: true, async run({page, writes, hold}) {
      const restore = hold(), check = hold();
      let latest = null, reads = 0;
      await page.route('**/api/request-receipt', async route => {
        const op = route.request().headers()['x-docpin-submission'];
        if (++reads === 3) await check.promise;
        return route.fulfill({json: {scope: 'a'.repeat(32), head: latest?.request_id || '',
          request_id: latest && writes[0]?.submission.operation_id === op ? accepted : ''}});
      });
      await page.route('**/api/chat-latest', async route => {
        const snapshot = latest;
        await restore.promise;
        return route.fulfill({json: snapshot ? {ok: true, chat: snapshot} : {ok: false}});
      });
      await page.route('**/api/chat-turn?request_id=*', route => route.fulfill({json: latest || first}));
      await page.route('**/api/request', route => {
        writes.push(route.request().postDataJSON());
        if (writes.length === 1) return route.abort('connectionreset');
        latest = late ? {...second, user_message: first.user_message} : first;
        return route.fulfill({status: 201, json: {ok: true, request_id: latest.request_id}});
      });
      await settle();
      await composer(page).fill(first.user_message);
      await composer(page).press('Enter');
      await settle();
      assert.equal(writes.length, 1);
      assert.equal(await composer(page).inputValue(), first.user_message);
      if (late) {
        latest = first;
        const restoring = page.waitForRequest('**/api/chat-latest');
        await page.locator('#chat-mode-quick').click();
        await page.locator('#chat-mode-history').click();
        await restoring;
        assert.equal(await shownQuestion(page, first.user_message).count(), 0);
      }
      const checking = page.waitForRequest('**/api/request-receipt');
      await composer(page).press('Enter');
      await checking;
      restore.release();
      if (late) await shownQuestion(page, first.user_message).waitFor();
      check.release();
      await settle();
      assert.equal(writes.length, late ? 1 : 2);
      if (!late) assert.deepEqual(writes[1], writes[0], 'retry must retain the original idempotency key and body');
      assert.equal(await shownQuestion(page, first.user_message).count(), 1);
      assert.equal(await composer(page).inputValue(), '');
    }
  })),
  ...['lost', 'accepted', 'quick'].map(scenario => ({
    name: scenario === 'quick' ? 'history-late-pdf-after-quick' :
      scenario === 'lost' ? 'history-load-during-lost-receipt' : 'history-load-during-accepted-post',
    managed: true, history: true, lostReceipt: scenario === 'lost', async run({page, writes, hold, holdPost}) {
      const config = hold(), active = hold(), release = holdPost();
      let committed = false, miss = true;
      await page.route('**/api/config', async route => {
        await config.promise;
        return route.fulfill({json: {auth_required: false, submission_receipts: true}});
      });
      await page.route('**/api/state', async route => {
        await active.promise;
        return route.fulfill({json: {ok: true, source, submission_scope: 'a'.repeat(32)}});
      });
      await page.route('**/api/request-receipt', route => {
        if (committed && miss) { miss = false; return route.abort(); }
        const op = route.request().headers()['x-docpin-submission'];
        return route.fulfill({json: {scope: 'a'.repeat(32), head: committed ? accepted : '',
          request_id: committed && op === writes[0]?.submission.operation_id ? accepted : ''}});
      });
      await page.route('**/api/chat-latest', route =>
        route.fulfill({json: committed ? {ok: true, chat: first} : {ok: false}}));
      await page.route('**/api/chat-turn?request_id=*', route => route.fulfill({json: first}));
      await page.reload({waitUntil: 'domcontentloaded'});
      await page.waitForFunction(() => !document.querySelector('#chat-input').disabled);
      await settle();
      const posted = page.waitForRequest('**/api/request');
      await composer(page).fill(first.user_message);
      await composer(page).press('Enter');
      await settle();
      assert.equal(writes.length, 0);
      config.release();
      await posted;
      if (scenario === 'quick') {
        committed = true;
        miss = false;
        release();
        await page.getByText(first.assistant_message, {exact: true}).first().waitFor();
        await page.locator('#chat-mode-quick').click();
        await settle();
      }
      const loaded = page.waitForResponse('**/api/state');
      active.release();
      await loaded;
      await settle();
      committed = true;
      release();
      await settle();
      if (scenario === 'lost') {
        assert.equal(await composer(page).inputValue(), first.user_message);
        await composer(page).press('Enter');
        await settle();
      }
      assert.equal(writes.length, 1);
      assert.equal(await shownQuestion(page, first.user_message).count(), 1);
      assert.equal(await composer(page).inputValue(), '');
      await page.getByText(first.assistant_message, {exact: true}).first().waitFor();
    }
  })),
  ...['unmanaged', 'rollback', 'replacement'].map(kind => ({
    name: 'reconnect-' + kind, managed: true, installation: 'e'.repeat(32), async run({page, writes, updater}) {
      await composer(page).fill(draftQuestion);
      await settle();
      let checks = 0;
      await page.route('**/healthz', route => route.fulfill({json: {ok: true, runtime: kind === 'rollback'
        ? {instance_id: 'd'.repeat(32), version: '0.1.49'} : undefined}}));
      await page.route('**/api/app-updates', route => {
        checks++;
        if (kind === 'replacement') return route.fulfill({json: {...updater, instance: 'f'.repeat(32), installation: 'b'.repeat(32)}});
        return route.request().method() === 'POST' || kind === 'rollback'
          ? route.fulfill({status: 404, json: {}}) : route.fulfill({json: {enabled: false}});
      });
      await pulse(page);
      await page.locator('[data-reconnect-failed]').waitFor({timeout: 5200});
      const before = checks;
      await pulse(page);
      await composer(page).press('Enter');
      await settle();
      assert.equal(writes.length, 0);
      assert.equal(await composer(page).inputValue(), draftQuestion);
      assert.ok(await send(page).isDisabled());
      assert.equal(checks, before);
    }
  })),
  {name: 'new-scope-before-first-post', managed: true, history: true, async run({page, writes}) {
    await page.route('**/api/request-receipt', route =>
      route.fulfill({json: {scope: 'b'.repeat(32), head: '', request_id: ''}}));
    await composer(page).fill(first.user_message);
    await composer(page).press('Enter');
    await settle();
    assert.equal(writes.length, 0);
    assert.equal(await composer(page).inputValue(), first.user_message);
    assert.match(await status(page).textContent(), /research/i);
  }},
  ...[true, false].map(drop => ({
    name: drop ? 'restored-poll-outlives-lost-receipt' : 'late-post-behind-peer-head',
    managed: true, history: true, async run({page, writes, holdPost, hold}) {
      let latest = null;
      let miss = drop;
      const poll = hold();
      await page.route('**/api/request-receipt', route => {
        if (writes.length && miss) {
          miss = false;
          return route.abort();
        }
        const id = route.request().headers()['x-docpin-submission'];
        return route.fulfill({json: {scope: 'a'.repeat(32), head: latest?.request_id || '',
          request_id: id && id === writes[0]?.submission?.operation_id ? accepted : ''}});
      });
      await page.route('**/api/chat-latest', route => route.fulfill({json: {ok: true, chat: latest, answer_count: 1}}));
      await page.route('**/api/chat-turn?request_id=' + accepted, async route => {
        await poll.promise;
        return route.fulfill({json: first});
      });
      const release = holdPost();
      const sent = page.waitForRequest(r => matches(r, 'POST', '/api/request'));
      await composer(page).fill(first.user_message);
      await composer(page).press('Enter');
      await sent;
      latest = drop ? {...first, status: 'pending', assistant_message: ''} : second;
      await page.locator('#chat-mode-quick').click();
      await page.locator('#chat-mode-history').click();
      await shownQuestion(page, latest.user_message).waitFor();
      const missed = drop && page.waitForEvent('requestfailed', r => matches(r, 'GET', '/api/request-receipt'));
      release();
      if (drop) {
        await missed;
        latest = first;
      }
      poll.release();
      await page.locator('.chat-turn[data-role=assistant]').filter({hasText: first.assistant_message}).waitFor();
      if (drop) await composer(page).press('Enter');
      await page.waitForFunction(() => !document.querySelector('#chat-input').value);
      assert.equal(writes.length, 1);
      const follow = page.waitForRequest(r => matches(r, 'POST', '/api/request'));
      await composer(page).fill('Follow up');
      await composer(page).press('Enter');
      const body = (await follow).postDataJSON();
      assert.equal(body.submission.parent, latest.request_id);
      assert.deepEqual(body.conversation_context.map(t => t.text),
        (drop ? [first] : [first, second]).flatMap(t => [t.user_message, t.assistant_message]));
    }, lostReceipt: drop
  })),
  {name: 'history-config-outage', managed: true, history: true, configFails: true,
    async run({page, writes, restoreConfig}) {
      await page.route('**/api/request-receipt', route => route.fulfill({json: {
        scope: 'a'.repeat(32), head: '', request_id: ''}}));
      await composer(page).fill(draftQuestion);
      await composer(page).press('Enter');
      await settle();
      assert.equal(writes.length, 0);
      assert.equal(await composer(page).inputValue(), draftQuestion);
      restoreConfig();
      await composer(page).press('Enter');
      await shownQuestion(page, draftQuestion).waitFor();
      assert.match(writes[0].submission.operation_id, /^[a-f0-9]{32}$/);
      assert.equal(writes.length, 1);
    }},
  ...['inline-while-checking-for-updates', 'inline-chat-enter', 'inline-chat-button', 'inline-chat-scroll'].map(name => ({
    name, managed: true, async run({page, activity, writes}) {
    await selectCohort(page);
    const field = page.locator('#task-input');
    await field.fill(draftQuestion);
    for (const escape of [false, true]) {
      await page.locator('#app-updates-toggle').click();
      await page.locator('#app-updates-dialog').waitFor();
      if (escape) await page.keyboard.press('Escape');
      else await page.locator('#app-updates-dialog [data-action=close]').click();
      await page.locator('#app-updates-dialog').waitFor({state: 'hidden'});
      assert.ok(await field.isVisible());
      assert.equal(await field.inputValue(), draftQuestion);
    }
    await page.clock.setFixedTime(new Date(Date.now() + 25000));
    const fresh = page.waitForResponse(r => matches(r.request(), 'POST', '/api/app-updates')
      && r.request().postDataJSON()?.action === 'presence');
    await pulse(page);
    await fresh;
    assert.equal(activity.at(-1).busy, true);
    assert.ok(!JSON.stringify(activity).includes(draftQuestion));
    if (name === 'inline-chat-scroll') {
      await page.locator('.surface-scroll').evaluate(el => { el.scrollTop += 3; el.dispatchEvent(new Event('scroll')); });
      await send(page).click();
    } else if (name === 'inline-chat-enter') await composer(page).press('Enter');
    else if (name === 'inline-chat-button') await send(page).click();
    else await field.press('Enter');
    await settle();
    assert.equal(writes.length, 1);
    assert.equal(writes[0].task, draftQuestion);
    await shownQuestion(page, draftQuestion).waitFor();
    assert.match(writes[0].selected_text, /Cohort B/);
  }})),
  ...['preparing', 'waiting'].map(phase => ({
    name: 'reader-during-update-outage-' + phase, managed: true, async run({page, updater, writes}) {
      Object.assign(updater, {phase, ticket: phase === 'waiting' ? 'd'.repeat(32) : null});
      await pulse(page);
      await settle();
      await composer(page).fill(draftQuestion);
      updater.error = 503;
      const failed = page.waitForResponse(r => r.url().endsWith('/api/app-updates') && r.status() === 503);
      await pulse(page);
      await failed;
      await settle();
      assert.ok(await send(page).isEnabled());
      await composer(page).press('Enter');
      await shownQuestion(page, draftQuestion).waitFor();
      assert.equal(writes.length, 1);
      assert.equal(writes[0].submission.parent, head);
    }
  })),
  ...['conflict', 'different-instance', 'switching'].map(block => ({
    name: 'draft-during-restart-' + block, managed: true, async run({page, updater, writes}) {
      const original = updater.instance;
      await composer(page).fill(draftQuestion);
      await settle();
      if (block === 'switching') updater.phase = 'switching';
      else if (block === 'conflict') updater.error = 409;
      else {
        updater.instance = 'd'.repeat(32);
        updater.error = 503;
      }
      await pulse(page);
      await page.waitForFunction(() => document.querySelector('[data-testid="chat-send"]').disabled);
      await composer(page).dispatchEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true});
      await settle();
      assert.equal(writes.length, 0);
      assert.equal(await composer(page).inputValue(), draftQuestion);
      Object.assign(updater, {instance: original, phase: 'current', error: null});
      await pulse(page);
      await page.waitForFunction(() => !document.querySelector('[data-testid="chat-send"]').disabled);
      assert.equal(writes.length, 0);
      await composer(page).press('Enter');
      await shownQuestion(page, draftQuestion).waitFor();
      assert.equal(writes.length, 1);
      assert.equal(writes[0].task, draftQuestion);
    }
  })),
  {name: 'unconfirmed-generation-then-recovered-result', async run({page, startGet, writes}) {
    const refresh = () => page.evaluate(() => window.dispatchEvent(new Event('online')));
    const unknown = await startGet(refresh, {...suggestion, status: 'unconfirmed', items: []});
    await unknown();
    await page.getByText('No suggestion result was confirmed. Your answer is unchanged.', {exact:true}).waitFor();
    assert.equal(await button(page).count(), 0);
    const recovered = await startGet(refresh);
    await recovered();
    await button(page).waitFor();
    assert.equal(writes.length, 0);
    await noComposerLeak(page);
  }},
  ...['click', 'keyboard'].map(name => ({name, async run({page, verifyPosted}) {
    if (name === 'click') await button(page).click();
    else { await button(page).focus(); await page.keyboard.press('Enter'); }
    await shownQuestion(page, fixtureQuestion).waitFor();
    await verifyPosted();
    assert.equal(await shownQuestion(page, fixtureQuestion).count(), 1);
    assert.equal(await composer(page).inputValue(), '');
  }})),
  {name: 'rapid-double-click-enter-send', async run({page, startGet, holdPost, verifyPosted, getReads, writes}) {
    const baseline = getReads();
    const releasePost = holdPost();
    const releaseGet = await startGet(() => button(page).dblclick());
    await pendingInputs(page);
    assert.equal(getReads(), baseline + 1, 'two activations started revalidation');
    assert.equal(writes.length, 0, 'a request bypassed in-flight revalidation');
    const sent = page.waitForRequest(r => matches(r, 'POST', '/api/request'));
    await releaseGet();
    await sent;
    await pendingInputs(page);
    await verifyPosted();
    assert.equal(await shownQuestion(page, fixtureQuestion).count(), 0, 'unaccepted question appeared as sent');
    releasePost();
    await shownQuestion(page, fixtureQuestion).waitFor();
    assert.equal(await shownQuestion(page, fixtureQuestion).count(), 1);
  }},
  {name: 'cancel-preserves-draft-then-replace-and-send', async run({page, startGet, verifyRefused, verifyPosted, writes}) {
    await composer(page).fill(draftQuestion);
    await button(page).click();
    await replace(page).waitFor();
    await page.getByTestId('research-suggestions').getByRole('button', {name: 'Cancel', exact: true}).click();
    assert.equal(await replace(page).count(), 0);
    await verifyRefused(draftQuestion);
    await button(page).click();
    const releaseGet = await startGet(() => replace(page).click());
    assert.equal(await composer(page).inputValue(), draftQuestion);
    await pendingInputs(page);
    assert.equal(writes.length, 0, 'Send bypassed the pending replacement');
    await releaseGet();
    await shownQuestion(page, fixtureQuestion).waitFor();
    await verifyPosted();
    assert.equal(await composer(page).inputValue(), '');
    assert.equal(await shownQuestion(page, draftQuestion).count(), 0);
  }},
  ...['draft-changed-during-refresh', 'draft-changed-and-restored-during-refresh'].map((name, index) => ({name, async run({page, startGet, verifyRefused}) {
    await composer(page).fill(draftQuestion);
    await button(page).click();
    const release = await startGet(() => replace(page).click());
    const edit = async value => {
      if (await composer(page).isEnabled()) await composer(page).fill(value);
      else await composer(page).evaluate((input, value) => {
        input.value = value;
        input.dispatchEvent(new Event('input', {bubbles: true}));
      }, value);
    };
    await edit(changedDraft);
    if (index) await edit(draftQuestion);
    await release();
    await verifyRefused(index ? draftQuestion : changedDraft);
  }})),
  ...Object.entries({
    'stale-source-in-refresh': {source_id: alternateSource.source_id},
    'stale-answer-version-in-refresh': {request_id: older},
    'stale-answer-hash-in-refresh': {answer_sha256: digest('new answer')},
    'stale-context-hash-in-refresh': {context_sha256: digest('new context')},
    'stale-policy-version-in-refresh': {policy_version: 3},
    'stale-item-in-refresh': {items: [{kind: 'verify', question: 'What was the sample size?'}]},
    'no-longer-ready': {status: 'unavailable', items: []},
  }).map(([name, update]) => ({name, async run({page, startGet, verifyRefused}) {
    const release = await startGet(() => button(page).click(), {...suggestion, ...update});
    await release();
    await verifyRefused('');
  }})),
  {name: 'viewer-source-changes-during-refresh', async run({page, startGet, verifyRefused}) {
    const release = await startGet(() => button(page).click());
    const uploaded = page.waitForResponse(r => matches(r.request(), 'POST', '/api/paper'));
    await page.getByTestId('source-upload-input').setInputFiles({name: alternateSource.name, mimeType: 'application/pdf', buffer: pdf});
    assert.equal((await uploaded).status(), 201);
    await button(page).waitFor({state: 'hidden'});
    await release();
    await verifyRefused('');
  }},
  {name: 'viewer-answer-version-changes-during-refresh', async run({page, startGet, verifyRefused}) {
    const release = await startGet(() => button(page).click());
    const previous = page.getByRole('button', {name: 'Previous answer version', exact: true});
    await previous.click();
    await page.getByText(earlier, {exact: true}).waitFor();
    await release();
    await verifyRefused('');
  }},
  {name: 'post-conflict-after-fresh-get', conflict: true, async run({page, startGet, verifyPosted}) {
    await composer(page).fill(draftQuestion);
    await button(page).click();
    const release = await startGet(() => replace(page).click());
    const response = page.waitForResponse(r => matches(r.request(), 'POST', '/api/request'));
    await release();
    assert.equal((await response).status(), 409);
    await page.waitForFunction(() => ['warning', 'error'].includes(document.querySelector('#chatStatus')?.dataset.kind));
    assert.match(await status(page).textContent(), /suggestion has changed/i);
    await verifyPosted();
    assert.equal(await composer(page).inputValue(), draftQuestion);
    assert.equal(await shownQuestion(page, fixtureQuestion).count(), 0);
  }},
  {name: 'racing-tabs-one-shows-acceptance-other-shows-409', racingTabs: true, async run({page, openPeer, holdPost, writes}) {
    const peer = await openPeer();
    const tabs = [page, peer];
    const release = holdPost();
    const wait = tab => tab.waitForRequest(r => matches(r, 'POST', '/api/request'));
    await Promise.all([...tabs.map(wait), ...tabs.map(tab => button(tab).click())]);
    const responses = tabs.map(tab => tab.waitForResponse(r => matches(r.request(), 'POST', '/api/request')));
    release();
    const codes = (await Promise.all(responses)).map(reply => reply.status());
    assert.deepEqual([...codes].sort(), [201, 409]);
    await shownQuestion(tabs[codes.indexOf(201)], fixtureQuestion).waitFor();
    const rejected = tabs[codes.indexOf(409)];
    await rejected.waitForFunction(() => /suggestion has changed/i.test(document.querySelector('#chatStatus')?.textContent));
    await settle();
    assert.equal(await shownQuestion(rejected, fixtureQuestion).count(), 0);
    assert.equal(writes.length, 2);
    for (const body of writes) {
      assert.equal(body.task, fixtureQuestion);
      assert.deepEqual(body.research_suggestion, binding(suggestion));
    }
    for (const tab of tabs) await noComposerLeak(tab);
  }},
  {name: 'accepted-recommendation-loses-post-and-receipt', lostReceipt: true, async run({page, verifyPosted, writes}) {
    const failed = page.waitForEvent('requestfailed', req => matches(req, 'GET', '/api/request-receipt'));
    await button(page).click();
    await failed;
    await settle();
    assert.equal(writes[0].submission.parent, head);
    assert.match(writes[0].submission.operation_id, /^[a-f0-9]{32}$/);
    await button(page).click();
    await shownQuestion(page, fixtureQuestion).waitFor();
    await verifyPosted();
    assert.equal(await shownQuestion(page, fixtureQuestion).count(), 1);
  }},
  ...[false, true].map(advanced => ({
    name: advanced ? 'history-peer-edit-before-new-head' : 'history-restored-question-edited-by-peer',
    lostReceipt: true, async run({page, writes}) {
      const edited = '20261202T010200Z-000000000004';
      await page.route('**/api/history', route => route.fulfill({json: {
        ok: true, graph: {revision: 1, nodes: [], edges: []}
      }}));
      await page.route('**/api/chat-turn?request_id=' + head, route => route.fulfill({json: chat}));
      const failed = page.waitForEvent('requestfailed', req => matches(req, 'GET', '/api/request-receipt'));
      await button(page).click();
      await failed;
      await page.locator('#chat-mode-history').click();
      await shownQuestion(page, fixtureQuestion).waitFor();
      await page.locator('#chat-mode-evidence').click();
      const peer = {...chat, request_id: edited, user_message: 'Edited by peer', assistant_message: 'Revised answer.',
        revision: {parent_id: accepted, root_id: accepted, action: 'edit'}};
      const latest = advanced ? {...chat, request_id: '20261202T010300Z-000000000005', revision: null,
        user_message: 'Separate question', assistant_message: 'Separate answer.'} : peer;
      await page.route('**/api/request-receipt', route => route.fulfill({json: {
        scope: 'a'.repeat(32), head: latest.request_id,
        request_id: route.request().headers()['x-docpin-submission'] === writes[0].submission.operation_id ? accepted : ''
      }}));
      await page.route('**/api/chat-latest', route => route.fulfill({json: {ok: true, chat: latest, is_latest: true}}));
      await page.route('**/api/chat-turn?request_id=' + accepted, route => route.fulfill({json: {
        ...chat, request_id: accepted, user_message: fixtureQuestion, revision: null, replaced_by: edited
      }}));
      await page.route('**/api/chat-turn?request_id=' + edited, route => route.fulfill({json: peer}));
      await composer(page).fill(draftQuestion);
      await send(page).click();
      await shownQuestion(page, latest.user_message).waitFor();
      assert.equal(await shownQuestion(page, peer.user_message).count(), 1);
      assert.equal(await shownQuestion(page, fixtureQuestion).count(), 0);
      assert.equal(await composer(page).inputValue(), draftQuestion);
      assert.equal(writes.length, 1);
      const next = page.waitForRequest(req => matches(req, 'POST', '/api/request'));
      await send(page).click();
      const payload = (await next).postDataJSON();
      assert.equal(payload.task, draftQuestion);
      assert.equal(payload.submission.parent, latest.request_id);
      const expected = [chat, peer, ...(advanced ? [latest] : [])];
      assert.deepEqual(payload.conversation_context, expected.flatMap(turn => [
        {role: 'user', text: turn.user_message}, {role: 'assistant', text: turn.assistant_message}
      ]));
  }})),
  {name: 'lost-receipt-and-different-visible-revision', lostReceipt: true, async run({page, writes}) {
    const original = {...chat, request_id: accepted, revision: null, user_message: fixtureQuestion,
      assistant_message: 'Accepted original.'};
    const visible = {...chat, request_id: '20261202T010200Z-000000000004', revision: null,
      user_message: 'Discard this follow-up', assistant_message: 'Obsolete.'};
    const edit = {...chat, request_id: '20261202T010300Z-000000000005',
      revision: {parent_id: visible.request_id, root_id: visible.request_id, action: 'edit'},
      user_message: 'Edited follow-up', assistant_message: 'Corrected.'};
    const latest = {...chat, request_id: '20261202T010400Z-000000000006', revision: null,
      user_message: 'Later independent question', assistant_message: 'Latest answer.'};
    const failed = page.waitForEvent('requestfailed', req => matches(req, 'GET', '/api/request-receipt'));
    await button(page).click();
    await failed;
    await page.route('**/api/history', route => route.fulfill({json: {ok: true, graph: {revision: 1, nodes: [], edges: []}}}));
    await page.route('**/api/chat-turn?request_id=' + head, route => route.fulfill({json: chat}));
    let current = visible;
    await page.route('**/api/chat-latest', route => route.fulfill({json: {ok: true, chat: current}}));
    await page.locator('#chat-mode-history').click();
    await shownQuestion(page, visible.user_message).waitFor();
    await page.locator('#chat-mode-evidence').click();
    current = latest;
    for (const turn of [original, {...visible, replaced_by: edit.request_id}, edit]) {
      await page.route('**/api/chat-turn?request_id=' + turn.request_id, route => route.fulfill({json: turn}));
    }
    await page.route('**/api/request-receipt', route => route.fulfill({json: {
      scope: 'a'.repeat(32), head: latest.request_id,
      request_id: route.request().headers()['x-docpin-submission'] === writes[0].submission.operation_id ? accepted : ''
    }}));
    await composer(page).fill(draftQuestion);
    await send(page).click();
    await shownQuestion(page, latest.user_message).waitFor();
    assert.equal(await shownQuestion(page, visible.user_message).count(), 0);
    assert.equal(writes.length, 1);
    assert.equal(await composer(page).inputValue(), draftQuestion);
    const next = page.waitForRequest(req => matches(req, 'POST', '/api/request'));
    await send(page).click();
    const payload = (await next).postDataJSON();
    assert.equal(payload.submission.parent, latest.request_id);
    assert.deepEqual(payload.conversation_context.map(turn => turn.text),
      [original, edit, latest].flatMap(t => [t.user_message, t.assistant_message]));
  }},
  {name: 'rejected-draft-after-head-race', receipts: true, async run({page, writes}) {
    const peer = {...chat, request_id: '20261202T010200Z-000000000004', revision: null,
      user_message: 'Peer won the race', assistant_message: 'Independent answer.'};
    await page.route('**/api/chat-turn?request_id=' + head, route => route.fulfill({json: chat}));
    await page.route('**/api/chat-latest', route => route.fulfill({json: {ok: true, chat: peer}}));
    let lookups = 0;
    await page.route('**/api/request-receipt', route => {
      if (++lookups === 2) return route.abort();
      return route.fulfill({json: {scope: 'a'.repeat(32), head: lookups === 1 ? head : peer.request_id, request_id: ''}});
    });
    await page.route('**/api/request', route => route.fulfill({status: 409, json: {error: 'Head changed'}}), {times: 1});
    const missed = page.waitForEvent('requestfailed', req => matches(req, 'GET', '/api/request-receipt'));
    await composer(page).fill(draftQuestion);
    await send(page).click();
    await missed;
    await send(page).click();
    await shownQuestion(page, peer.user_message).waitFor();
    assert.equal(writes.length, 0);
    assert.equal(await composer(page).inputValue(), draftQuestion);
    await send(page).click();
    await shownQuestion(page, draftQuestion).waitFor();
    assert.equal(writes.length, 1);
    assert.equal(writes[0].submission.parent, peer.request_id);
    assert.equal(writes[0].task, draftQuestion);
  }},
  {name: 'missing-initial-head-retains-draft', receipts: true, async run({page, writes}) {
    const missed = page.waitForEvent('requestfailed', req => matches(req, 'GET', '/api/chat-latest'));
    await page.route('**/api/chat-latest', route => route.abort(), {times: 1});
    await page.reload();
    await missed;
    await composer(page).fill(draftQuestion);
    await send(page).click();
    await shownQuestion(page, chat.user_message).waitFor();
    assert.equal(writes.length, 0);
    assert.equal(await composer(page).inputValue(), draftQuestion);
    await send(page).click();
    await shownQuestion(page, draftQuestion).waitFor();
    assert.equal(writes.length, 1);
    assert.deepEqual(writes[0].conversation_context.map(turn => turn.text), [chat.user_message, answer]);
  }},
  {name: 'normal-typed-send', async run({page, verifyPosted}) {
    await composer(page).fill(draftQuestion);
    await send(page).click();
    await shownQuestion(page, draftQuestion).waitFor();
    await verifyPosted(draftQuestion, null);
    assert.equal(await composer(page).inputValue(), '');
  }},
];

export {binding, browserContext, button, composer, matches, noComposerLeak, send, settle, shownQuestion};

export async function runFixtureCases(browser, {origin = base, serveAsset = localAsset, names, onCase = () => {}} = {}) {
  const selected = cases.filter(c => !names || names.includes(c.name));
  assert.equal(selected.length, names?.length ?? cases.length, 'unknown or duplicate --case');
  const results = [];
  for (const exercise of selected) {
    const result = await fixture(browser, exercise, origin, serveAsset);
    results.push(result);
    onCase(result);
  }
  return results;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const {values} = parseArgs({options: {case: {type: 'string', multiple: true}}});
  const {chromium} = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright');
  const channel = process.env.PLAYWRIGHT_BROWSER_CHANNEL;
  const browser = await chromium.launch({...(channel ? {channel} : {}), args: ['--disable-background-networking', '--no-proxy-server']});
  try {
    const results = await runFixtureCases(browser, {names: values.case,
      onCase: result => console.log(`${result.ok ? 'PASS' : 'FAIL'} ${result.name}`)});
    const failures = results.filter(result => !result.ok);
    for (const failure of failures) console.error(JSON.stringify(failure, null, 2));
    console.log(`${results.length - failures.length}/${results.length} passed (synthetic fixtures, no live POSTs)`);
    if (failures.length) process.exitCode = 1;
  } finally {
    await browser.close();
  }
}
