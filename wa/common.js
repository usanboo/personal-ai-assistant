// Shared WhatsApp Web code (whatsapp-web.js): a READ-ONLY client.
// The login is stored in ../wa_session (700) — it is access to the owner's WhatsApp: don't copy, don't commit.
// To disconnect: phone → WhatsApp → Linked devices → «Assistant» → Log out.
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const wweb = require('whatsapp-web.js');

const BOT_DIR = path.resolve(__dirname, '..');
const SESSION_DIR = path.join(BOT_DIR, 'wa_session');
const LOCK_DIR = path.join(BOT_DIR, '.wa.lock');

function findChrome() {
  if (process.env.WA_CHROME) return process.env.WA_CHROME;
  const base = path.join(os.homedir(), '.cache', 'ms-playwright');
  const dirs = fs.readdirSync(base).filter((d) => /^chromium-\d+$/.test(d)).sort();
  for (const d of dirs.reverse()) {
    const p = path.join(base, d, 'chrome-linux64', 'chrome');
    if (fs.existsSync(p)) return p;
  }
  throw new Error('Playwright Chromium not found');
}

// Everything that writes, sends, changes something or reveals «read» / «online» is forbidden.
const DENY_CLIENT = ['sendMessage', 'sendSeen', 'markChatUnread', 'archiveChat', 'unarchiveChat',
  'pinChat', 'unpinChat', 'muteChat', 'unmuteChat', 'setStatus', 'setDisplayName',
  'setProfilePicture', 'deleteProfilePicture', 'createGroup', 'acceptInvite', 'acceptGroupV4Invite',
  'sendPresenceAvailable', 'sendPresenceUnavailable', 'sendChannelAdminInvite', 'createChannel',
  'subscribeToChannel', 'unsubscribeFromChannel', 'deleteChannel', 'addOrEditCustomerNote',
  'syncHistory', 'setAutoDownloadAudio', 'setAutoDownloadDocuments', 'setAutoDownloadPhotos',
  'setAutoDownloadVideos', 'setBackgroundSync', 'logout'];
const DENY_CHAT = ['sendMessage', 'sendSeen', 'clearMessages', 'delete', 'archive', 'unarchive',
  'pin', 'unpin', 'mute', 'unmute', 'markUnread', 'sendStateTyping', 'sendStateRecording',
  'clearState', 'changeLabels', 'addParticipants', 'removeParticipants', 'promoteParticipants',
  'demoteParticipants', 'setSubject', 'setDescription', 'leave', 'revokeInvite', 'setMessagesAdminsOnly',
  'setInfoAdminsOnly', 'approveGroupMembershipRequests', 'rejectGroupMembershipRequests'];
const DENY_MSG = ['reply', 'forward', 'delete', 'react', 'star', 'unstar', 'edit', 'pin', 'unpin',
  'acceptGroupV4Invite', 'getInfo'];

function deny(name) {
  return () => { throw new Error(`WhatsApp is read-only: ${name} is forbidden`); };
}

function lockdown(client) {
  for (const n of DENY_CLIENT) client[n] = deny(n);
  for (const cls of ['Chat', 'PrivateChat', 'GroupChat', 'Channel']) {
    const C = wweb[cls];
    if (C && C.prototype) for (const n of DENY_CHAT) if (n in C.prototype) C.prototype[n] = deny(n);
  }
  if (wweb.Message) for (const n of DENY_MSG) wweb.Message.prototype[n] = deny(n);
}

function makeClient({ headless = true } = {}) {
  fs.mkdirSync(SESSION_DIR, { recursive: true, mode: 0o700 });
  fs.chmodSync(SESSION_DIR, 0o700);
  const client = new wweb.Client({
    authStrategy: new wweb.LocalAuth({ dataPath: SESSION_DIR, clientId: 'owner' }),
    deviceName: 'Assistant',
    markOnlineAvailable: false,
    puppeteer: {
      headless,
      executablePath: findChrome(),
      args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--no-first-run'],
    },
  });
  lockdown(client);
  return client;
}

// One process at a time (the Chromium profile can't be shared).
async function withLock(fn, waitMs = 15 * 60 * 1000) {
  const t0 = Date.now();
  for (;;) {
    try { fs.mkdirSync(LOCK_DIR); break; } catch (e) {
      if (e.code !== 'EEXIST') throw e;
      const age = Date.now() - fs.statSync(LOCK_DIR).mtimeMs;
      if (age > 30 * 60 * 1000) { fs.rmSync(LOCK_DIR, { recursive: true, force: true }); continue; }
      if (Date.now() - t0 > waitMs) throw new Error('WhatsApp is busy with another run');
      await new Promise((r) => setTimeout(r, 3000));
    }
  }
  try { return await fn(); } finally { fs.rmSync(LOCK_DIR, { recursive: true, force: true }); }
}

module.exports = { makeClient, withLock, BOT_DIR, SESSION_DIR };
