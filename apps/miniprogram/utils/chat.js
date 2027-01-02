// Pure helpers for the chat tab. No wx.* calls here so they can be unit-tested in Node.
// Wire protocol: see docs/03-CHAT-AGENT.md (SSE frames, `data: {json}\n\n`).

function newSessionId() {
  return 's' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
}

// Incremental UTF-8 decoder. Chunk boundaries from wx.request(onChunkReceived) can split
// a multi-byte Chinese character; incomplete tail bytes are kept for the next chunk.
function createUtf8Decoder() {
  var pending = [];

  function decode(input) {
    if (!input) return '';
    var bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
    var all = pending.length ? pending.concat(Array.prototype.slice.call(bytes)) : Array.prototype.slice.call(bytes);
    var out = '';
    var i = 0;
    while (i < all.length) {
      var b = all[i];
      if (b < 0x80) {
        out += String.fromCharCode(b);
        i += 1;
        continue;
      }
      var need = 0;
      var cp = 0;
      if ((b & 0xE0) === 0xC0) { need = 2; cp = b & 0x1F; }
      else if ((b & 0xF0) === 0xE0) { need = 3; cp = b & 0x0F; }
      else if ((b & 0xF8) === 0xF0) { need = 4; cp = b & 0x07; }
      else { out += '\uFFFD'; i += 1; continue; }
      if (i + need > all.length) break; // incomplete sequence: wait for more bytes
      var ok = true;
      for (var k = 1; k < need; k++) {
        var c = all[i + k];
        if ((c & 0xC0) !== 0x80) { ok = false; break; }
        cp = (cp << 6) | (c & 0x3F);
      }
      if (!ok) { out += '\uFFFD'; i += 1; continue; }
      if (cp > 0xFFFF) {
        cp -= 0x10000;
        out += String.fromCharCode(0xD800 + (cp >> 10), 0xDC00 + (cp & 0x3FF));
      } else {
        out += String.fromCharCode(cp);
      }
      i += need;
    }
    pending = all.slice(i);
    return out;
  }

  function flush() {
    if (!pending.length) return '';
    pending = [];
    return '\uFFFD';
  }

  return { decode: decode, flush: flush };
}

// Parse SSE `data:` frames from buffered text. Returns {events, rest}.
function parseSseBuffer(buffer, chunk) {
  var text = ((buffer || '') + (chunk || '')).replace(/\r\n/g, '\n');
  var parts = text.split('\n\n');
  var rest = parts.pop();
  var events = [];
  parts.forEach(function (block) {
    var dataLines = [];
    block.split('\n').forEach(function (line) {
      var l = line.replace(/\r$/, '');
      if (l.indexOf('data:') === 0) dataLines.push(l.slice(5).replace(/^ /, ''));
    });
    if (!dataLines.length) return;
    try {
      events.push(JSON.parse(dataLines.join('\n')));
    } catch (e) {
      // ignore a malformed frame; the stream continues
    }
  });
  return { events: events, rest: rest };
}

// Apply one server event to the messages array (pure: returns new array + status text).
function applyChatEvent(messages, assistantIndex, ev) {
  var list = messages.slice();
  var msg = Object.assign({}, list[assistantIndex]);
  if (!msg.tools) msg.tools = [];
  if (ev.type === 'tool' && ev.phase === 'start') {
    var tools = msg.tools.concat([{
      key: 't' + (msg.tools.length + 1),
      name: ev.name,
      label: ev.label || ev.name,
      ok: null
    }]);
    msg.tools = tools;
    list[assistantIndex] = msg;
    return { messages: list, status: '正在调用工具：' + (ev.label || ev.name) };
  }
  if (ev.type === 'tool' && ev.phase === 'done') {
    var updated = msg.tools.slice();
    for (var i = updated.length - 1; i >= 0; i--) {
      if (updated[i].name === ev.name && updated[i].ok === null) {
        updated[i] = Object.assign({}, updated[i], { ok: !!ev.ok });
        break;
      }
    }
    msg.tools = updated;
    list[assistantIndex] = msg;
    return { messages: list, status: '正在整理答案…' };
  }
  if (ev.type === 'delta') {
    msg.content = (msg.content || '') + (ev.text || '');
    list[assistantIndex] = msg;
    return { messages: list, status: '正在生成…' };
  }
  if (ev.type === 'done') {
    if (ev.reply) msg.content = ev.reply;
    msg.pending = false;
    msg.meta = ev.meta || {};
    list[assistantIndex] = msg;
    return { messages: list, status: '' };
  }
  if (ev.type === 'error') {
    msg.pending = false;
    msg.error = ev.message || '请求失败';
    msg.errorCode = ev.code || 'error';
    list[assistantIndex] = msg;
    return { messages: list, status: '' };
  }
  return { messages: list, status: null };
}

function buildChatPayload(message, sessionId, attachmentText) {
  var body = { message: message || '', session_id: sessionId, stream: true };
  var att = typeof attachmentText === 'string' ? attachmentText.trim() : '';
  if (att) body.attachment_text = att;
  return body;
}

function screenshotSummary(d) {
  if (!d || typeof d !== 'object') return '';
  var parts = [];
  if (d.code_hint) parts.push(String(d.code_hint));
  if (d.held_days !== null && d.held_days !== undefined) parts.push('持有 ' + d.held_days + ' 天');
  if (d.amount_cny !== null && d.amount_cny !== undefined) parts.push('¥' + String(d.amount_cny));
  parts.push('识别 ' + (d.chars || 0) + ' 字');
  return parts.join(' · ');
}

function initialChatState() {
  return {
    chatMessages: [],
    chatInput: '',
    chatSending: false,
    chatStatus: '',
    chatSessionId: '',
    chatSuggestions: [],
    chatScrollInto: ''
  };
}

module.exports = {
  newSessionId: newSessionId,
  createUtf8Decoder: createUtf8Decoder,
  parseSseBuffer: parseSseBuffer,
  applyChatEvent: applyChatEvent,
  buildChatPayload: buildChatPayload,
  screenshotSummary: screenshotSummary,
  initialChatState: initialChatState
};
