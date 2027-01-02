// Run with: node --test tests/js/chat_utils.test.mjs
// (also invoked from tests/test_miniprogram_chat.py so pytest covers it)
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const chat = require('../../apps/miniprogram/utils/chat.js');

test('newSessionId is short and url-safe', () => {
  const a = chat.newSessionId();
  const b = chat.newSessionId();
  assert.match(a, /^[A-Za-z0-9_-]{1,64}$/);
  assert.notEqual(a, b);
});

test('parseSseBuffer splits complete frames and keeps the remainder', () => {
  const p1 = chat.parseSseBuffer('', 'data: {"type":"delta","text":"你"}\n\ndata: {"type":"do');
  assert.deepEqual(p1.events, [{ type: 'delta', text: '你' }]);
  assert.equal(p1.rest, 'data: {"type":"do');
  const p2 = chat.parseSseBuffer(p1.rest, 'ne"}\n\n');
  assert.deepEqual(p2.events, [{ type: 'done' }]);
  assert.equal(p2.rest, '');
});

test('parseSseBuffer ignores comments, CRLF and malformed frames', () => {
  const p = chat.parseSseBuffer('', ': ping\r\n\r\ndata: not-json\r\n\r\ndata: {"type":"start","session_id":"s"}\r\n\r\n');
  assert.deepEqual(p.events, [{ type: 'start', session_id: 's' }]);
});

test('parseSseBuffer joins multi-line data fields', () => {
  const p = chat.parseSseBuffer('', 'data: {"type":"delta",\ndata: "text":"hi"}\n\n');
  assert.deepEqual(p.events, [{ type: 'delta', text: 'hi' }]);
});

test('createUtf8Decoder handles a Chinese char split across chunks', () => {
  const bytes = new TextEncoder().encode('银行理财 A');
  const dec = chat.createUtf8Decoder();
  let out = '';
  // 1 byte at a time: every multi-byte character is split
  for (let i = 0; i < bytes.length; i += 1) out += dec.decode(bytes.slice(i, i + 1));
  out += dec.flush();
  assert.equal(out, '银行理财 A');
});

test('createUtf8Decoder returns a replacement char for a dangling tail on flush', () => {
  const bytes = new TextEncoder().encode('你');
  const dec = chat.createUtf8Decoder();
  assert.equal(dec.decode(bytes.slice(0, 2)), '');
  assert.equal(dec.flush(), '\uFFFD');
  assert.equal(dec.decode(new Uint8Array([0x41])), 'A');
});

test('applyChatEvent builds tool chips, accumulates deltas and finalizes on done', () => {
  let msgs = [
    { id: 'u1', role: 'user', content: 'q', tools: [], pending: false, error: '' },
    { id: 'a1', role: 'assistant', content: '', tools: [], pending: true, error: '' }
  ];
  const idx = 1;
  let r = chat.applyChatEvent(msgs, idx, { type: 'tool', phase: 'start', name: 'get_gaps', label: '查档位缺口' });
  assert.equal(r.status, '正在调用工具：查档位缺口');
  assert.equal(r.messages[1].tools.length, 1);
  assert.equal(r.messages[1].tools[0].ok, null);
  msgs = r.messages;

  r = chat.applyChatEvent(msgs, idx, { type: 'tool', phase: 'done', name: 'get_gaps', ok: true });
  assert.equal(r.messages[1].tools[0].ok, true);
  assert.equal(r.messages[1].tools[0].label, '查档位缺口');
  msgs = r.messages;

  r = chat.applyChatEvent(msgs, idx, { type: 'delta', text: '结论：' });
  r = chat.applyChatEvent(r.messages, idx, { type: 'delta', text: 'R2 低配' });
  assert.equal(r.messages[1].content, '结论：R2 低配');
  msgs = r.messages;

  r = chat.applyChatEvent(msgs, idx, { type: 'done', reply: '结论：R2 低配', meta: { as_of: '2026-12-31' } });
  assert.equal(r.status, '');
  assert.equal(r.messages[1].pending, false);
  assert.equal(r.messages[1].content, '结论：R2 低配');
  assert.deepEqual(r.messages[1].meta, { as_of: '2026-12-31' });
  // original array was not mutated
  assert.equal(msgs[1].pending, true);
});

test('applyChatEvent marks a failed tool and handles error events', () => {
  const msgs = [{ id: 'a', role: 'assistant', content: '', tools: [], pending: true }];
  let r = chat.applyChatEvent(msgs, 0, { type: 'tool', phase: 'start', name: 'x', label: 'X' });
  r = chat.applyChatEvent(r.messages, 0, { type: 'tool', phase: 'done', name: 'x', ok: false });
  assert.equal(r.messages[0].tools[0].ok, false);
  r = chat.applyChatEvent(r.messages, 0, { type: 'error', code: 'timeout', message: '超时了' });
  assert.equal(r.messages[0].pending, false);
  assert.equal(r.messages[0].error, '超时了');
  assert.equal(r.messages[0].errorCode, 'timeout');
  assert.equal(r.status, '');
});

test('initialChatState has the fields the page binds', () => {
  const s = chat.initialChatState();
  for (const k of ['chatMessages', 'chatInput', 'chatSending', 'chatStatus', 'chatSessionId', 'chatSuggestions', 'chatScrollInto']) {
    assert.ok(k in s, `missing ${k}`);
  }
  assert.deepEqual(s.chatMessages, []);
  assert.equal(s.chatSending, false);
});

test('buildChatPayload adds attachment_text only when present', () => {
  const plain = chat.buildChatPayload('你好', 's1', '');
  assert.deepEqual(plain, { message: '你好', session_id: 's1', stream: true });
  const withAtt = chat.buildChatPayload('', 's2', '  产品代码：9K90055W  ');
  assert.equal(withAtt.message, '');
  assert.equal(withAtt.session_id, 's2');
  assert.equal(withAtt.stream, true);
  assert.equal(withAtt.attachment_text, '产品代码：9K90055W');
  const nullAtt = chat.buildChatPayload('q', 's3', null);
  assert.equal('attachment_text' in nullAtt, false);
});

test('screenshotSummary formats OCR hints', () => {
  assert.equal(chat.screenshotSummary(null), '');
  const s = chat.screenshotSummary({ charset: 'x', chars: 159, code_hint: '9K90055W', held_days: 60, amount_cny: 30000 });
  assert.equal(s, '9K90055W · 持有 60 天 · ¥30000 · 识别 159 字');
  const bare = chat.screenshotSummary({ chars: 12, held_days: null, amount_cny: null, code_hint: null });
  assert.equal(bare, '识别 12 字');
});

test('buildChatPayload supports a list of attachments (multi-screenshot)', () => {
  const body = chat.buildChatPayload('', 's4', ['第一张 OCR', { text: '  第二张 OCR  ' }, '']);
  assert.equal(body.message, '');
  assert.equal(body.session_id, 's4');
  assert.equal(body.stream, true);
  assert.deepEqual(body.attachments, [{ text: '第一张 OCR' }, { text: '第二张 OCR' }]);
  assert.equal('attachment_text' in body, false);
  const empty = chat.buildChatPayload('你好', 's5', []);
  assert.equal('attachments' in empty, false);
});

test('appendAttachments caps at max and reports skipped', () => {
  const a = { id: 'a', summary: 'A' };
  const b = { id: 'b', summary: 'B' };
  const c = { id: 'c', summary: 'C' };
  let r = chat.appendAttachments([a], [b, c], 2);
  assert.deepEqual(r.items.map(x => x.id), ['a', 'b']);
  assert.equal(r.skipped, 1);
  r = chat.appendAttachments([a, b], [c], 2);
  assert.deepEqual(r.items.map(x => x.id), ['a', 'b']);
  assert.equal(r.skipped, 1);
  assert.equal(chat.MAX_ATTACHMENTS, 9);
  assert.equal(chat.attachmentsSummary([a]), 'A');
  assert.equal(chat.attachmentsSummary([a, b]), '2 张截图');
  assert.equal(chat.attachmentsSummary([]), '');
});

test('applyChatEvent renders a normalized table event with direction classes', () => {
  const msgs = [{ id: 'a1', role: 'assistant', content: '', tools: [], pending: true }];
  const r = chat.applyChatEvent(msgs, 0, {
    type: 'table',
    id: 't1',
    title: '阶段收益对比',
    as_of: '2027-01-02',
    columns: [
      { key: 'name', label: '产品' },
      { key: 'm1', label: '1个月' },
      { key: 'm3', label: '3个月' }
    ],
    groups: [{
      title: '稳利恒盈6号X款 9个月A（2301222149）',
      subtitle: 'R2 · 浦发银行代销',
      rows: [
        { role: '图中产品', name: '稳利恒盈6号X款 9个月A', code: '2301222149', m1: '+0.13%', m3: '-0.03%', highlight: true },
        { role: '推荐候选', name: '稳添利周盈82号A', code: '9K41082A', m1: '—', m3: '+0.75%', highlight: false }
      ],
      note: '',
      footnote: ''
    }],
    footnote: '仅供个人研究记录'
  });
  const tbl = r.messages[0].tables[0];
  assert.equal(tbl.title, '阶段收益对比');
  assert.deepEqual(tbl.headers.map(h => h.label), ['1个月', '3个月']);
  assert.equal(tbl.groups[0].rows[0].highlight, true);
  assert.deepEqual(tbl.groups[0].rows[0].cells, [
    { key: 'm1', text: '+0.13%', cls: 'up' },
    { key: 'm3', text: '-0.03%', cls: 'down' }
  ]);
  assert.equal(tbl.groups[0].rows[1].cells[0].text, '—');
  assert.equal(tbl.groups[0].rows[1].cells[0].cls, 'flat');
  assert.equal(tbl.groups[0].rows[1].cells[1].cls, 'up');
  assert.equal(r.status, '已生成对比表，正在整理结论…');
});

test('newTurnId / isRetryText helpers', () => {
  const a = chat.newTurnId();
  const b = chat.newTurnId();
  assert.match(a, /^t[A-Za-z0-9]{1,63}$/);
  assert.notEqual(a, b);
  for (const t of ['重试', ' 再试一次 ', 'retry', '重发']) assert.equal(chat.isRetryText(t), true);
  for (const t of ['', '重试一下这几只产品', '要不要换', null]) assert.equal(chat.isRetryText(t), false);
});

test('error event marks message retryable, done clears it', () => {
  const msgs = [{ id: 'a1', role: 'assistant', content: '', tools: [], pending: true }];
  const r1 = chat.applyChatEvent(msgs, 0, { type: 'error', code: 'bad_reply', message: '模型只输出了工具调用' });
  assert.equal(r1.messages[0].retryable, true);
  assert.equal(r1.messages[0].pending, false);
  assert.equal(r1.messages[0].errorCode, 'bad_reply');
  const r2 = chat.applyChatEvent(r1.messages, 0, { type: 'done', reply: '好的' });
  assert.equal(r2.messages[0].retryable, false);
  assert.equal(r2.messages[0].error, '');
  assert.equal(r2.messages[0].content, '好的');
});

test('bad_reply error drops streamed pseudo tool-call fragments; other errors keep partial text', () => {
  const partial = [{ id: 'a1', role: 'assistant', content: 'invest---screen_products(bucket="R2")', tools: [], pending: true }];
  const rb = chat.applyChatEvent(partial, 0, { type: 'error', code: 'bad_reply', message: '模型只输出了工具调用' });
  assert.equal(rb.messages[0].content, '');
  assert.equal(rb.messages[0].errorCode, 'bad_reply');
  const rt = chat.applyChatEvent(partial, 0, { type: 'error', code: 'timeout', message: '超时' });
  assert.equal(rt.messages[0].content, 'invest---screen_products(bucket="R2")');
});

test('markdown table events use first-column label and neutral cell colors', () => {
  const ev = {
    type: 'table',
    id: 'm1',
    kind: 'markdown',
    title: '缺口',
    columns: [
      { key: 'name', label: '目标%' },
      { key: 'c1', label: '当前%' },
      { key: 'c2', label: '状态' }
    ],
    groups: [{
      title: '',
      rows: [{ role: '', name: '25.0', code: '', highlight: false, c1: '9.76', c2: '低配', m1: '+1.00%' }]
    }]
  };
  const r = chat.applyChatEvent([{ id: 'a', role: 'assistant', tools: [], pending: true }], 0, ev);
  const tbl = r.messages[0].tables[0];
  assert.equal(tbl.nameLabel, '目标%');
  assert.deepEqual(tbl.headers.map(h => h.label), ['当前%', '状态']);
  assert.deepEqual(tbl.groups[0].rows[0].cells, [
    { key: 'c1', text: '9.76', cls: 'flat' },
    { key: 'c2', text: '低配', cls: 'flat' }
  ]);
  assert.equal(tbl.groups[0].rows[0].role, '');
  // return_compare keeps numeric direction classes + 产品 name label
  const cmp = chat.normalizeTableEvent({
    id: 't1', kind: 'return_compare',
    columns: [{ key: 'name', label: '产品' }, { key: 'm1', label: '1个月' }],
    groups: [{ title: '', rows: [{ role: '图中产品', name: 'A', code: 'C1', m1: '+0.50%', highlight: true }] }]
  });
  assert.equal(cmp.nameLabel, '产品');
  assert.equal(cmp.groups[0].rows[0].cells[0].cls, 'up');
});

test('appendVoiceText appends recognized speech without duplicating', () => {
  assert.equal(chat.appendVoiceText('', '我持有 9K90055W 60 天'), '我持有 9K90055W 60 天');
  assert.equal(chat.appendVoiceText('  帮我看看  ', '要不要换'), '帮我看看 要不要换');
  assert.equal(chat.appendVoiceText('帮我看看', '   '), '帮我看看');
  assert.equal(chat.appendVoiceText('帮我看看 要不要换', '要不要换'), '帮我看看 要不要换');
  assert.equal(chat.appendVoiceText(null, null), '');
});
