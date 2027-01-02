const snapshot = require('../../data/snapshot.js');
const chatConfig = require('../../config.js');
const chatUtil = require('../../utils/chat.js');

const DEFAULT_SUGGESTIONS = [
  '我的组合有哪些档位缺口？该补什么候选？',
  'R2 理财里安全系数最高的有哪些？',
  '我持仓里的银行理财有哪些？近 1 年收益如何？'
];

function pct(v) {
  if (v === null || v === undefined || isNaN(Number(v))) return '—';
  const n = Number(v);
  return (n > 0 ? '+' : '') + n.toFixed(2) + '%';
}
function cls(v) {
  if (v === null || v === undefined || isNaN(Number(v))) return 'flat';
  const n = Number(v);
  return n > 0 ? 'up' : (n < 0 ? 'down' : 'flat');
}
function fmtMoney(n) {
  const rounded = Math.round(Number(n) || 0);
  const s = String(rounded).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return '¥' + s;
}
function numText(v, digits) {
  if (v === null || v === undefined || isNaN(Number(v))) return '—';
  return Number(v).toFixed(digits === undefined ? 1 : digits);
}
function prepItem(it) {
  const o = Object.assign({}, it);
  o.r1 = pct(it.ret_1m);
  o.r3 = pct(it.ret_3m);
  o.r6 = pct(it.ret_6m);
  o.r12 = pct(it.ret_12m);
  o.c1 = cls(it.ret_1m);
  o.c3 = cls(it.ret_3m);
  o.c6 = cls(it.ret_6m);
  o.c12 = cls(it.ret_12m);
  o.metaLine = it.product_code + ' · ' + it.kind + ' · ' + (it.category || '');
  o.whereLine = (it.where || '') + ' · ' + (it.purchase_status || '状态未知');
  o.sourceLine = '来源：' + (it.source || '—') + ' · 数据日期 ' + (it.as_of || '—');
  o.riskLine = it.risk_note ? (it.risk_note + (it.benchmark ? ' · 业绩基准 ' + it.benchmark : '')) : '';
  return o;
}
function actionClass(a) {
  if (a === 'switch_candidate') return 'warn';
  if (a === 'hold') return 'good';
  if (a === 'locked' || a === 'maturity_plan') return 'info';
  return 'muted';
}
function barList(list) {
  const arr = list || [];
  let max = 0;
  arr.forEach(function (x) { if (Number(x.weight) > max) max = Number(x.weight); });
  return arr.map(function (x) {
    return {
      name: x.name,
      weightText: Number(x.weight).toFixed(1) + '%',
      barWidth: max > 0 ? Math.max(4, Math.round(Number(x.weight) / max * 100)) : 0
    };
  });
}

Page({
  data: {
    tab: 'overview',
    metaLine: '',
    badgeText: '',
    isFixture: false,
    disclaimer: '',
    hero: [],
    targets: [],
    channels: [],
    types: [],
    buckets: [],
    weighted: [],
    gapCandidates: [],
    holdings: [],
    holdingsHint: '',
    notes: [],
    candidateNote: '',
    candidateBoards: [],
    lookNote: '',
    lookPeriodsText: '',
    companies: [],
    skippedText: '',
    sources: [],
    adviceHint: '',
    adviceEmpty: '',
    adviceItems: [],
    adviceSkipped: [],
    rankingHint: '',
    rankingChannelsText: '',
    rankingIssuers: [],
    rankingGroups: [],
    rankingDisclaimer: '',
    chatMessages: [],
    chatInput: '',
    chatSending: false,
    chatStatus: '',
    chatSessionId: '',
    chatSuggestions: [],
    chatScrollInto: '',
    chatServerStatus: '',
    chatServerOk: true,
    chatAttachments: [],
    chatOcrBusy: false,
    chatVoiceReady: true,
    chatRecording: false,
    chatAsrBusy: false,
    voiceHandsfree: false,
    voiceCancelArmed: false,
    voiceElapsedText: '00:00'
  },

  onLoad() {
    this.setData({ chatSessionId: chatUtil.newSessionId() });
    this.initVoiceRecorder();
    this.checkChatFeatures();
    this.buildView();
  },

  onHide() {
    if (this.data.chatRecording) this.cancelVoice();
  },

  onUnload() {
    if (this.data.chatRecording) this.cancelVoice();
  },

  switchTab(e) {
    const tab = e.currentTarget.dataset.tab;
    this.setData({ tab: tab });
    if (tab === 'chat') this.loadChatSuggestions();
  },

  openChat() {
    this.setData({ tab: 'chat' });
    this.loadChatSuggestions();
  },

  chatBase() {
    return String(chatConfig.chatApiBase || '').replace(/\/+$/, '');
  },

  chatOffline(status) {
    this.setData({
      chatSuggestions: DEFAULT_SUGGESTIONS,
      chatServerOk: false,
      chatServerStatus: '未连接本地对话服务（' + this.chatBase() + '）：请先在电脑端运行 invest-agent chat-server --data-dir local/live_demo' + (status ? '；' + status : '') + '。模拟器需勾选“不校验合法域名”，真机需同一 Wi-Fi 并在 config.js 配电脑局域网 IP。'
    });
  },

  loadChatSuggestions() {
    const self = this;
    if (this.data.chatSuggestions.length > 0) return;
    wx.request({
      url: this.chatBase() + '/api/suggestions',
      method: 'GET',
      timeout: 5000,
      success: function (res) {
        if (res.statusCode === 200 && res.data && res.data.suggestions && res.data.suggestions.length) {
          self.setData({
            chatSuggestions: res.data.suggestions,
            chatServerOk: true,
            chatServerStatus: '本地对话服务已连接 · ' + self.chatBase()
          });
        } else {
          self.chatOffline('状态码 ' + res.statusCode);
        }
      },
      fail: function () { self.chatOffline(''); }
    });
  },

  checkChatFeatures() {
    const self = this;
    wx.request({
      url: this.chatBase() + '/api/health',
      method: 'GET',
      timeout: 5000,
      success: function (res) {
        if (res.statusCode === 200 && res.data && res.data.features) {
          self.setData({ chatVoiceReady: !!res.data.features.voice_input });
        }
      },
      fail: function () {}
    });
  },

  // ---- 语音输入（按住说话 / 轻点免提；本机 faster-whisper 转文字） ----
  initVoiceRecorder() {
    if (this._recorder) return this._recorder;
    const self = this;
    const rec = wx.getRecorderManager();
    rec.onStart(function () {
      self._voiceStarting = false;
      self._voiceActive = true;
      self._voiceHandsfree = false;
      self.setData({
        chatRecording: true,
        voiceHandsfree: false,
        voiceCancelArmed: false,
        voiceElapsedText: '00:00'
      });
      self.stopVoiceTimer();
      self._voiceTimer = setInterval(function () {
        if (!self._voiceActive) return;
        const sec = Math.min(60, Math.floor((Date.now() - self._voiceStartAt) / 1000));
        const padded = sec < 10 ? ('0' + sec) : String(sec);
        if (self.data.voiceElapsedText !== '00:' + padded) self.setData({ voiceElapsedText: '00:' + padded });
      }, 250);
    });
    rec.onStop(function (res) {
      self.stopVoiceTimer();
      self._voiceStarting = false;
      self._voiceActive = false;
      if (self._voiceCancelled) {
        self._voiceCancelled = false;
        self._voiceHandsfree = false;
        self.setData({ chatRecording: false, voiceHandsfree: false, voiceCancelArmed: false, chatAsrBusy: false, chatStatus: '已取消语音输入' });
        return;
      }
      if (!res || !res.tempFilePath) {
        self._voiceHandsfree = false;
        self.setData({ chatRecording: false, voiceHandsfree: false, voiceCancelArmed: false, chatAsrBusy: false, chatStatus: '录音文件生成失败，请重试或改用文字输入' });
        return;
      }
      self._voiceHandsfree = false;
      self.setData({ chatRecording: false, voiceHandsfree: false, voiceCancelArmed: false, chatAsrBusy: true, chatStatus: '正在识别语音（本机 faster-whisper）…' });
      self.uploadVoice(res.tempFilePath);
    });
    rec.onError(function (err) {
      self.stopVoiceTimer();
      self._voiceStarting = false;
      self._voiceActive = false;
      self._voiceHandsfree = false;
      const msg = (err && err.errMsg) ? err.errMsg : '录音失败';
      self.setData({
        chatRecording: false,
        voiceHandsfree: false,
        voiceCancelArmed: false,
        chatAsrBusy: false,
        chatStatus: /auth|deny|permission/i.test(msg) ? '没有麦克风权限：请在「设置」里允许录音后重试' : ('录音失败：' + msg)
      });
    });
    this._recorder = rec;
    return rec;
  },

  stopVoiceTimer() {
    if (this._voiceTimer) clearInterval(this._voiceTimer);
    this._voiceTimer = null;
  },

  startVoice(e) {
    if (this.data.chatSending || this.data.chatAsrBusy) return;
    // 免提中再次点按：结束并识别
    if (this._voiceActive) {
      if (this._voiceHandsfree) this.stopVoiceRecording();
      return;
    }
    if (this._voiceStarting) return;
    if (!this.data.chatVoiceReady) {
      wx.showToast({ title: '本机语音识别未启用，请先安装 faster-whisper', icon: 'none' });
      this.setData({ chatStatus: '当前服务未启用本机语音识别：在电脑端执行 uv pip install faster-whisper 后重启 chat-server，或改用文字输入' });
      return;
    }
    const touch = (e && e.touches && e.touches[0]) || {};
    this._voiceStartY = touch.clientY || 0;
    this._voiceStartAt = Date.now();
    this._voiceCancelled = false;
    const self = this;
    const begin = function () {
      self._voiceStarting = true;
      self.setData({ chatStatus: '正在聆听…（松开发送，上滑取消）' });
      try {
        self.initVoiceRecorder().start({
          duration: 60000,
          sampleRate: 16000,
          numberOfChannels: 1,
          encodeBitRate: 48000,
          format: 'mp3'
        });
      } catch (err) {
        self._voiceStarting = false;
        self.setData({ chatStatus: '无法开始录音，请改用文字输入' });
      }
    };
    wx.authorize({
      scope: 'scope.record',
      success: begin,
      fail: function () {
        self.setData({ chatStatus: '需要麦克风权限才能语音输入' });
        wx.showModal({
          title: '需要麦克风权限',
          content: '语音输入需要使用麦克风；也可以在设置里允许后重试，或直接用文字输入。',
          confirmText: '去设置',
          cancelText: '取消',
          success: function (r) { if (r.confirm) wx.openSetting({}); }
        });
      }
    });
  },

  moveVoice(e) {
    if (!this._voiceActive && !this._voiceStarting) return;
    if (this._voiceHandsfree) return;
    const touch = (e && e.touches && e.touches[0]) || {};
    const armed = ((this._voiceStartY || 0) - (touch.clientY || 0)) > 50;
    if (armed !== this.data.voiceCancelArmed) this.setData({ voiceCancelArmed: armed });
  },

  endVoice() {
    if (!this._voiceActive) return;
    if (this.data.voiceCancelArmed) { this.cancelVoice(); return; }
    if (!this._voiceHandsfree && (Date.now() - (this._voiceStartAt || 0)) < 400) {
      this._voiceHandsfree = true;
      this.setData({ voiceHandsfree: true, chatStatus: '免提录音中，点「完成」结束并转文字' });
      return;
    }
    this.stopVoiceRecording();
  },

  finishVoiceTap() {
    this.stopVoiceRecording();
  },

  stopVoiceRecording() {
    if (!this._voiceActive) return;
    this._voiceActive = false;
    this.stopVoiceTimer();
    this.setData({ chatRecording: false, chatAsrBusy: true, chatStatus: '正在识别语音（本机 faster-whisper）…' });
    try { this._recorder.stop(); } catch (err) {}
  },

  cancelVoice() {
    this._voiceCancelled = true;
    this._voiceHandsfree = false;
    this._voiceActive = false;
    this.stopVoiceTimer();
    try { if (this._recorder) this._recorder.stop(); } catch (err) {}
    this.setData({ chatRecording: false, voiceHandsfree: false, voiceCancelArmed: false, chatAsrBusy: false, chatStatus: '已取消语音输入' });
  },

  uploadVoice(tempFilePath) {
    const self = this;
    const base = this.chatBase();
    const finishErr = function (message) {
      self.setData({ chatAsrBusy: false, chatRecording: false, chatStatus: message + '（可改用文字输入）' });
    };
    wx.getFileSystemManager().readFile({
      filePath: tempFilePath,
      encoding: 'base64',
      success: function (r) {
        wx.request({
          url: base + '/api/asr',
          method: 'POST',
          timeout: 140000,
          header: { 'content-type': 'application/json' },
          data: { audio_base64: r.data, format: 'mp3' },
          success: function (resp) {
            const d = resp.data || {};
            if (resp.statusCode === 200 && d.ok) {
              const text = String(d.text || '').trim();
              const merged = chatUtil.appendVoiceText(self.data.chatInput, text);
              self.setData({
                chatInput: merged,
                chatAsrBusy: false,
                chatStatus: text ? '已转为文字，可编辑后点「发送」' : '没有识别到语音内容，请再说一次'
              });
            } else {
              const err = d.error ? d.error : ('服务返回 ' + resp.statusCode);
              finishErr('语音识别失败：' + err);
            }
          },
          fail: function () {
            finishErr('语音识别请求失败：请确认已连接本地 chat-server（' + base + '）');
          }
        });
      },
      fail: function () { finishErr('读取录音文件失败'); }
    });
  },

  onChatInput(e) {
    this.setData({ chatInput: e.detail.value });
  },

  onSuggestionTap(e) {
    const q = e.currentTarget.dataset.q;
    if (q) this.sendChat(q);
  },

  clearChat() {
    if (this.data.chatSending) return;
    if (this.data.chatRecording) this.cancelVoice();
    const old = this.data.chatSessionId;
    this._lastAttempt = null;
    this.setData({
      chatMessages: [],
      chatInput: '',
      chatStatus: '',
      chatScrollInto: '',
      chatAttachments: [],
      chatSessionId: chatUtil.newSessionId()
    });
    if (old) {
      wx.request({ url: this.chatBase() + '/api/session/' + old, method: 'DELETE', fail: function () {} });
    }
    this.setData({ chatSuggestions: [] });
    this.loadChatSuggestions();
  },

  chooseScreenshot() {
    const self = this;
    if (this.data.chatSending || this.data.chatOcrBusy) return;
    const existing = this.data.chatAttachments || [];
    const room = chatUtil.MAX_ATTACHMENTS - existing.length;
    if (room <= 0) {
      wx.showToast({ title: '最多 ' + chatUtil.MAX_ATTACHMENTS + ' 张截图', icon: 'none' });
      return;
    }
    wx.chooseMedia({
      count: room,
      mediaType: ['image'],
      sourceType: ['album', 'camera'],
      sizeType: ['compressed'],
      success: function (res) {
        const files = (res.tempFiles || []).slice(0, room);
        if (files.length) self.ocrScreenshots(files);
      }
    });
  },

  ocrScreenshots(files) {
    const self = this;
    if (this.data.chatOcrBusy) return;
    let ok = 0;
    const errors = [];
    this.setData({ chatOcrBusy: true });
    let chain = Promise.resolve();
    files.forEach(function (f, i) {
      chain = chain.then(function () {
        self.setData({ chatStatus: '正在本地识别第 ' + (i + 1) + '/' + files.length + ' 张截图（macOS Vision，不上传云端）…' });
        return self.ocrOneFile(f).then(function (att) {
          ok += 1;
          const merged = chatUtil.appendAttachments(self.data.chatAttachments || [], [att], chatUtil.MAX_ATTACHMENTS);
          self.setData({ chatAttachments: merged.items });
        }).catch(function (msg) {
          errors.push('第 ' + (i + 1) + ' 张：' + (msg || '识别失败'));
        });
      });
    });
    chain.then(function () {
      let status = '';
      if (ok > 0) status = '已识别 ' + ok + ' 张截图';
      if (errors.length) status += (status ? '；' : '') + errors.join('；');
      if (status) status += '。可补充问题后发送（也可以直接发送）';
      self.setData({ chatOcrBusy: false, chatStatus: status || '没有可用的截图' });
    });
  },

  ocrOneFile(f) {
    const self = this;
    return new Promise(function (resolve, reject) {
      if (!f || !f.tempFilePath) { reject('读取图片失败'); return; }
      if (f.size && f.size > 4 * 1024 * 1024) { reject('单张不能超过 4MB'); return; }
      const m = /\.(png|jpe?g|bmp|heic|tiff?)$/i.exec(f.tempFilePath || '');
      const filename = m ? ('shot' + m[0].toLowerCase()) : 'shot.jpg';
      wx.getFileSystemManager().readFile({
        filePath: f.tempFilePath,
        encoding: 'base64',
        success: function (r) {
          wx.request({
            url: self.chatBase() + '/api/screenshot',
            method: 'POST',
            timeout: 100000,
            header: { 'content-type': 'application/json' },
            data: { image_base64: r.data, filename: filename },
            success: function (resp) {
              if (resp.statusCode === 200 && resp.data && resp.data.ok) {
                resolve({
                  id: 'att' + Date.now() + Math.random().toString(36).slice(2, 6),
                  preview: f.tempFilePath,
                  text: resp.data.text || '',
                  summary: chatUtil.screenshotSummary(resp.data)
                });
              } else {
                reject((resp.data && resp.data.error) ? resp.data.error : ('服务返回 ' + resp.statusCode));
              }
            },
            fail: function () {
              reject('上传失败：请确认已启动 chat-server（' + self.chatBase() + '）');
            }
          });
        },
        fail: function () { reject('读取图片失败'); }
      });
    });
  },

  removeChatAttach(e) {
    if (this.data.chatSending) return;
    const idx = Number(e && e.currentTarget && e.currentTarget.dataset ? e.currentTarget.dataset.idx : -1);
    const list = (this.data.chatAttachments || []).slice();
    if (idx >= 0 && idx < list.length) {
      list.splice(idx, 1);
      this.setData({ chatAttachments: list });
    }
  },

  applyChatEvent(idx, ev) {
    const res = chatUtil.applyChatEvent(this.data.chatMessages, idx, ev);
    const patch = { chatMessages: res.messages };
    if (res.status !== null && res.status !== undefined) patch.chatStatus = res.status;
    if (ev.type === 'done' || ev.type === 'error') {
      patch.chatSending = false;
      const msg = res.messages[idx] || {};
      patch.chatScrollInto = 'msg-' + msg.id;
    }
    this.setData(patch);
  },

  sendChat(textArg) {
    if (this.data.chatSending) return;
    if (this.data.chatRecording || this.data.chatAsrBusy) {
      wx.showToast({ title: this.data.chatRecording ? '请先结束语音录音' : '正在识别语音，请稍候', icon: 'none' });
      return;
    }
    const rawText = (typeof textArg === 'string' ? textArg : (this.data.chatInput || '')).trim();
    const atts = (this.data.chatAttachments || []).slice();
    if (!rawText && !atts.length) return;
    if (rawText.length > 500) {
      wx.showToast({ title: '最多 500 字', icon: 'none' });
      return;
    }
    // “重试/再试一次”单独发送时，重发上一轮问题（含截图），不要把「重试」两个字丢给模型
    if (!atts.length && chatUtil.isRetryText(rawText)) {
      if (this._lastAttempt) { this.retryLastChat(); return; }
      wx.showToast({ title: '没有可重试的上一次提问', icon: 'none' });
      return;
    }
    const text = rawText || (atts.length > 1
      ? '我发了 ' + atts.length + ' 张产品截图，请识别并对比它们的阶段收益。'
      : '我发了一张产品截图，请识别是什么产品，并帮我看看。');
    const sid = this.data.chatSessionId || chatUtil.newSessionId();
    const now = Date.now();
    const aid = 'a' + now;
    const userMsg = { id: 'u' + now, role: 'user', content: text, tools: [], pending: false, error: '' };
    if (atts.length) {
      userMsg.attachments = atts.map(function (a) { return { preview: a.preview, summary: a.summary }; });
    }
    const msgs = this.data.chatMessages.concat([
      userMsg,
      { id: aid, role: 'assistant', content: '', tools: [], tables: [], pending: true, error: '' }
    ]);
    const idx = msgs.length - 1;
    this.setData({
      chatMessages: msgs,
      chatInput: '',
      chatAttachments: [],
      chatSending: true,
      chatStatus: '正在连接本地 Agent…',
      chatSessionId: sid,
      chatScrollInto: 'msg-' + aid
    });
    const att = {
      idx: idx,
      sessionId: sid,
      rawText: rawText,
      atts: atts,
      payload: chatUtil.buildChatPayload(rawText, sid, atts.map(function (a) { return a.text; })),
      turnId: chatUtil.newTurnId(),
      lastSeq: 0
    };
    this._lastAttempt = att;
    this.startChatStream(att);
  },

  // 流式接收一条回答，断线自动续传：每次请求带 turn_id + since=<已收到的最大 seq>；
  // 服务端把这一轮与 HTTP 连接解耦并缓存事件，所以 iOS 的 request:fail interrupted
  // 只会触发重连补发缺失事件，不会重跑模型。
  startChatStream(att) {
    const self = this;
    const base = this.chatBase();
    const MAX_RECONNECTS = 3;
    const BACKOFF_MS = [500, 1500, 3000];
    let attempt = 0;
    let finished = false;

    function applyEvent(ev) {
      if (finished) return;
      if (typeof ev.seq === 'number' && ev.seq > att.lastSeq) att.lastSeq = ev.seq;
      if (ev.type === 'done' || ev.type === 'error') {
        finished = true;
        if (ev.type === 'error') {
          // 服务端错误（超时/工具 JSON 泄漏等）已结束本轮：手动重试应开启新一轮
          att.turnId = chatUtil.newTurnId();
          att.lastSeq = 0;
        }
      }
      self.applyChatEvent(att.idx, ev);
    }

    function showError(message, code) {
      applyEvent({ type: 'error', code: code || 'network', message: message });
    }

    function networkHint(err) {
      const detail = err && err.errMsg ? err.errMsg : '';
      if (/interrupt|timeout|timed out/i.test(detail)) {
        return '连接被中断（' + detail + '）。';
      }
      return '连接失败' + (detail ? '（' + detail + '）' : '') + '：请确认电脑端已运行 invest-agent chat-server（地址 ' + base + '），模拟器勾选“不校验合法域名”，真机需同一 Wi-Fi 且 config.js 为电脑局域网 IP。';
    }

    function reconnect(reason) {
      if (finished) return;
      if (attempt >= MAX_RECONNECTS) {
        showError(reason + '已自动重连 ' + MAX_RECONNECTS + ' 次仍未完成。本轮进度保存在本地服务端，点「重试」可接着取回结果，不会重新生成。', 'network');
        return;
      }
      const delay = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
      attempt += 1;
      self.setData({ chatStatus: '连接中断，正在自动重连（第 ' + attempt + '/' + MAX_RECONNECTS + ' 次，进度不会丢失）…' });
      setTimeout(connect, delay);
    }

    function connect() {
      if (finished) return;
      let buf = '';
      const decoder = chatUtil.createUtf8Decoder();
      function consume(txt) {
        const parsed = chatUtil.parseSseBuffer(buf, txt);
        buf = parsed.rest;
        parsed.events.forEach(applyEvent);
      }
      const body = Object.assign({}, att.payload, { turn_id: att.turnId, since: att.lastSeq });
      let task;
      try {
        task = wx.request({
          url: base + '/api/chat',
          method: 'POST',
          timeout: 200000,
          enableChunked: true,
          header: { 'content-type': 'application/json', 'Accept': 'text/event-stream' },
          data: body,
          success: function (res) {
            if (finished) return;
            if (res.statusCode !== 200) {
              let msg = '服务返回 ' + res.statusCode;
              if (res.data && res.data.error) msg = res.data.error;
              showError(msg, 'http_' + res.statusCode);
              return;
            }
            if (typeof res.data === 'string') consume(res.data);
            else if (res.data instanceof ArrayBuffer) consume(chatUtil.createUtf8Decoder().decode(res.data));
            if (finished) return;
            // 200 但没等到 done/error：多半是连接中途被掐断，继续续传
            reconnect('');
          },
          fail: function (err) { if (!finished) reconnect(networkHint(err)); }
        });
      } catch (err) {
        showError('无法发起请求：' + (err && err.message ? err.message : String(err)), 'network');
        return;
      }
      if (task && typeof task.onChunkReceived === 'function') {
        task.onChunkReceived(function (res) {
          if (!res || !res.data) return;
          const txt = decoder.decode(res.data);
          if (txt) consume(txt);
        });
      }
    }
    connect();
  },

  retryLastChat(e) {
    if (this.data.chatSending) return;
    const att = this._lastAttempt;
    if (!att) return;
    const ds = (e && e.currentTarget && e.currentTarget.dataset) || {};
    if (ds.idx !== undefined && ds.idx !== null && ds.idx !== '' && Number(ds.idx) !== att.idx) {
      wx.showToast({ title: '只能重试最近一次提问', icon: 'none' });
      return;
    }
    if (!att.turnId) {
      att.turnId = chatUtil.newTurnId();
      att.lastSeq = 0;
    }
    const msgs = this.data.chatMessages.slice();
    const old = msgs[att.idx];
    if (!old) return;
    msgs[att.idx] = Object.assign({}, old, {
      content: '', tools: [], tables: [], pending: true, error: '', errorCode: '', retryable: false
    });
    this.setData({
      chatMessages: msgs,
      chatSending: true,
      chatStatus: '正在重新连接上一轮…',
      chatScrollInto: 'msg-' + old.id
    });
    this.startChatStream(att);
  },

  buildView() {
    const s = snapshot || {};
    const m = s.meta || {};
    const p = s.portfolio || {};
    const c = s.candidates || { by_bucket: {} };
    const lk = s.lookthrough || {};
    const targets = p.targets || [];
    const holdings = p.holdings || [];

    let eligibleTotal = 0;
    Object.keys(c.by_bucket || {}).forEach(function (k) {
      eligibleTotal += Number(c.by_bucket[k].eligible_count || 0);
    });
    const lowTargets = targets.filter(function (t) { return t.status === '低配'; });
    lowTargets.sort(function (a, b) { return Number(b.gap) - Number(a.gap); });
    const mainGap = lowTargets.length
      ? (lowTargets[0].risk_bucket + ' 低配 ' + numText(lowTargets[0].gap) + 'pp')
      : '无低配缺口';
    const wr = p.weighted_returns || {};
    const cov12 = Number((wr.ret_12m || {}).coverage_pct || 0);
    const known = holdings.filter(function (h) { return h.data_status !== '缺数据'; });

    const targetRows = targets.map(function (t) {
      let statusClass = 'ok';
      if (t.status === '低配') statusClass = 'low';
      if (t.status === '超配') statusClass = 'high';
      return {
        risk_bucket: t.risk_bucket,
        status: t.status,
        statusClass: statusClass,
        currentText: numText(t.current) + '%',
        targetText: numText(t.target, 0) + '%',
        gapText: (Number(t.gap) > 0 ? '+' : '') + numText(t.gap),
        currentPct: Math.max(0, Math.min(100, Number(t.current))),
        targetPct: Math.max(0, Math.min(100, Number(t.target)))
      };
    });

    const weighted = [
      { label: '近1月', key: 'ret_1m' },
      { label: '近3月', key: 'ret_3m' },
      { label: '近6月', key: 'ret_6m' },
      { label: '近12月', key: 'ret_12m' }
    ].map(function (x) {
      const d = wr[x.key] || {};
      return {
        label: x.label,
        valueText: pct(d.value),
        cls: cls(d.value),
        coverageText: numText(d.coverage_pct, 0) + '%'
      };
    });

    const gapCandidates = (s.gap_candidates || []).map(function (g) {
      return {
        risk_bucket: g.risk_bucket,
        gapText: numText(g.gap),
        note: g.note || '',
        items: (g.items || []).map(prepItem)
      };
    });

    const holdingRows = holdings.map(function (h) {
      return {
        channel: h.channel,
        product_name: h.product_name,
        product_code: h.product_code,
        metaLine: h.product_code + ' · ' + h.product_type + ' · ' + h.risk_bucket,
        amountText: fmtMoney(h.amount_cny) + ' · ' + numText(h.weight) + '%',
        r1: pct(h.ret_1m), r3: pct(h.ret_3m), r6: pct(h.ret_6m), r12: pct(h.ret_12m),
        c1: cls(h.ret_1m), c3: cls(h.ret_3m), c6: cls(h.ret_6m), c12: cls(h.ret_12m),
        purchaseLabel: h.purchase_status || '—',
        dataStatusText: h.data_status || ''
      };
    });

    const bucketKeys = Object.keys(c.by_bucket || {});
    const candidateBoards = bucketKeys.map(function (b) {
      const d = c.by_bucket[b] || {};
      return {
        bucket: b,
        title: b + (b === 'R2' ? ' · 中低风险参考档' : (b === 'R3' ? ' · 中风险参考档' : '')),
        eligibleText: '符合规则 ' + Number(d.eligible_count || 0) + ' 只 · 按 ' + (d.rank_by || '') + ' 排序',
        items: (d.items || []).map(prepItem)
      };
    });

    const companiesRaw = lk.top_companies || [];
    let maxC = 0;
    companiesRaw.forEach(function (x) { if (Number(x.contribution_pct) > maxC) maxC = Number(x.contribution_pct); });
    const companies = companiesRaw.map(function (x, i) {
      return {
        rank: i + 1,
        name: x.stock_name + (x.stock_code ? ' · ' + x.stock_code : ''),
        valueText: Number(x.contribution_pct).toFixed(2) + '%',
        barWidth: maxC > 0 ? Math.max(4, Math.round(Number(x.contribution_pct) / maxC * 100)) : 0
      };
    });
    const skipped = lk.skipped || [];
    const skippedText = skipped.length
      ? '未取到披露持仓而跳过：' + skipped.map(function (x) { return x.product_name || x.product_code; }).join('、')
      : '';

    const adv = s.advice || { items: [], skipped: [], note: '' };
    const adviceHint = '动作只有：持有 / 观察 / 换仓候选 / 锁定期 / 到期再配置 / 数据不足。同风险 + 同期限档 + 同币种比较，按你的规则自动判断，不是买卖指令。' + (adv.note ? ' ' + adv.note : '');
    const adviceItems = (adv.items || []).map(function (it) {
      const pr = it.product || {};
      const ps = it.peer_stats || {};
      const h = it.holding || {};
      let peerLine = '';
      if (ps.percentile !== null && ps.percentile !== undefined) {
        peerLine = '同类同期限样本 ' + ps.peer_count + ' 只 · 近1年收益分位 ' + ps.percentile + '% · 中位数 ' + (ps.peer_median === null ? '—' : ps.peer_median + '%');
      } else if (ps.peer_count !== undefined) {
        peerLine = '同类同期限样本 ' + ps.peer_count + ' 只 · 分位数据不足';
      }
      const alternatives = (it.alternatives || []).map(function (a) {
        const fees = [];
        if (a.management_fee !== null && a.management_fee !== undefined) fees.push('管理' + a.management_fee + '%');
        if (a.sales_fee !== null && a.sales_fee !== undefined) fees.push('销售' + a.sales_fee + '%');
        if (a.redemption_fee !== null && a.redemption_fee !== undefined) fees.push('赎回' + a.redemption_fee + '%');
        return {
          code: a.product_code,
          name: (a.short_name || a.product_name) + '（' + a.product_code + '）',
          metaLine: a.risk_level + ' · ' + a.tenor_group + ' · ' + (a.purchase_status || ''),
          retText: '1M ' + pct(a.ret_1m) + ' / 3M ' + pct(a.ret_3m) + ' / 6M ' + pct(a.ret_6m) + ' / 12M ' + pct(a.ret_12m),
          feeText: fees.join(' · ')
        };
      });
      return {
        code: pr.product_code,
        name: pr.product_name,
        actionLabel: it.action_label,
        actionClass: actionClass(it.action),
        metaLine: '已持有 ' + it.held_days + ' 天 · ' + pr.risk_level + ' · ' + (pr.product_type || '类型未知') + ' · 期限 ' + (pr.term || '—') + (h.channel ? ' · ' + h.channel : (pr.channel ? ' · ' + pr.channel : '')) + (h.amount_cny ? ' · ' + fmtMoney(h.amount_cny) : ''),
        reasons: it.reasons || [],
        peerLine: peerLine,
        notes: it.notes || [],
        alternatives: alternatives,
        disclaimer: it.disclaimer || ''
      };
    });
    const adviceSkipped = (adv.skipped || []).map(function (x) {
      return '未生成建议：' + (x.product_name || x.product_code) + ' — ' + x.reason;
    });
    const adviceEmpty = adviceItems.length ? '' : (adv.note || '暂无换仓建议：在 holdings.csv 增加 held_days 列后重新 build。');

    const rk = s.ranking || null;
    let rankingHint = '';
    let rankingChannelsText = '';
    let rankingIssuers = [];
    let rankingGroups = [];
    let rankingDisclaimer = '';
    if (rk) {
      rankingChannelsText = Object.keys(rk.channels || {}).map(function (k) {
        const v = rk.channels[k];
        return k + ' 在售 ' + v.in_sale + '（R2 ' + v.R2 + ' / R3 ' + v.R3 + '）';
      }).join('；');
      rankingIssuers = (rk.issuers || []).slice(0, 10).map(function (x) {
        return { text: x.manager + ' [' + x.tier_key + '] ' + x.in_sale };
      });
      rankingHint = '安全系数 = 档位基础分 + 发行机构层级 + 产品类型 + 期限流动性（个人规则，非官方评级）；并列时近1年收益分位高者优先。' + ((rk.method || {}).note || '');
      rankingDisclaimer = rk.disclaimer || '';
      rankingGroups = (rk.sections || []).map(function (sec) {
        return {
          title: sec.risk_level + ' · ' + sec.tenor,
          note: sec.note || '',
          items: (sec.items || []).map(function (it) {
            let retLine = '';
            if (it.ret_12m !== null && it.ret_12m !== undefined) retLine = '近1年 ' + Number(it.ret_12m).toFixed(2) + '%';
            else if (it.rate_value !== null && it.rate_value !== undefined) retLine = '参考 ' + it.rate_value + '%（' + (it.rate_basis || '口径未标注') + '）';
            if (it.perf_pct !== null && it.perf_pct !== undefined) retLine += (retLine ? ' · ' : '') + '同类分位 ' + it.perf_pct + '%';
            return {
              code: it.product_code,
              name: it.product_name,
              subLine: it.manager + ' [' + it.tier_key + '] · ' + it.channel + ' · ' + it.tenor + (it.product_type ? ' · ' + it.product_type : ''),
              scoreText: '安全 ' + Number(it.safety).toFixed(0),
              retLine: retLine || '—'
            };
          })
        };
      });
    } else {
      rankingHint = '真实货架排名需 live 模式并先运行 refresh-wealth；当前快照没有货架数据。';
    }

    const sources = (s.data_sources || []).map(function (x) {
      return {
        name: x.name,
        line: '来源：' + (x.source || '—') + ' · 数据日期 ' + (x.as_of || '—') + (x.note ? ' · ' + x.note : '')
      };
    });

    this.setData({
      metaLine: '数据日期 ' + (m.as_of || '—') + ' · 币种 ' + (m.currency || 'CNY') + ' · 持仓 ' + (p.holding_count || 0) + ' 项',
      badgeText: m.mode === 'fixture' ? '合成样例 · 非真实数据' : '本地数据 · 仅本机',
      isFixture: m.mode === 'fixture',
      disclaimer: m.disclaimer || '',
      hero: [
        { k: '总持仓', v: fmtMoney(p.total_cny), s: '按当前金额口径（用户录入）' },
        { k: '主要缺口', v: mainGap, s: '目标档位 vs 当前档位' },
        { k: '收益数据覆盖', v: numText(cov12, 0) + '%', s: known.length + ' / ' + holdings.length + ' 项已匹配数据' },
        { k: 'R2/R3 候选池', v: eligibleTotal + ' 只', s: '按规则筛选，非投资建议' }
      ],
      targets: targetRows,
      channels: barList(p.by_channel),
      types: barList(p.by_product_type),
      buckets: barList(p.by_risk_bucket),
      weighted: weighted,
      gapCandidates: gapCandidates,
      holdings: holdingRows,
      holdingsHint: '阶段收益为公开数据（或合成样例）的区间收益 %；正红负绿；"—" = 缺数据。',
      notes: p.notes || [],
      candidateNote: (c.note || '') + ' ' + (c.disclaimer || ''),
      candidateBoards: candidateBoards,
      lookNote: lk.note || '',
      lookPeriodsText: lk.report_periods && lk.report_periods.length ? '报告期：' + lk.report_periods.join('、') : '',
      companies: companies,
      skippedText: skippedText,
      sources: sources,
      adviceHint: adviceHint,
      adviceEmpty: adviceEmpty,
      adviceItems: adviceItems,
      adviceSkipped: adviceSkipped,
      rankingHint: rankingHint,
      rankingChannelsText: rankingChannelsText,
      rankingIssuers: rankingIssuers,
      rankingGroups: rankingGroups,
      rankingDisclaimer: rankingDisclaimer
    });
  }
});
