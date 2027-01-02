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
