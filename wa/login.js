// Log in to WhatsApp Web on the assistant's machine. Run by the OWNER in a terminal:
//   cd ~/assistant/wa && node login.js
// Shows a QR code: phone → WhatsApp → Settings → Linked devices → Link a device.
// After logging in it waits for the chats to sync and exits. The bot is not allowed to run this script.
'use strict';
const qrcode = require('qrcode-terminal');
const { makeClient, withLock } = require('./common');

withLock(async () => {
  const client = makeClient();
  let qrShown = 0;
  client.on('qr', (qr) => {
    qrShown += 1;
    if (qrShown > 5) { console.log('The QR was never scanned — run again.'); process.exit(1); }
    console.log(`\nScan with your phone (WhatsApp → Linked devices → Link a device)` +
      `${qrShown > 1 ? ' — the code was refreshed' : ''}:\n`);
    qrcode.generate(qr, { small: true });
  });
  client.on('loading_screen', (p) => process.stdout.write(`\rLoading chats: ${p}%   `));
  client.on('auth_failure', (m) => { console.log('\nLogin failed:', m); process.exit(1); });
  const ready = new Promise((r) => client.on('ready', r));
  await client.initialize();
  await ready;
  const name = client.info && client.info.pushname;
  console.log(`\nLogged in${name ? ' as ' + name : ''}. Waiting for messages to sync (1 min)…`);
  await new Promise((r) => setTimeout(r, 60000));
  const chats = await client.getChats();
  console.log(`Done: ${chats.length} chats visible. You can close the window.`);
  await client.destroy();
  process.exit(0);
}).catch((e) => { console.error('Error:', e.message); process.exit(1); });
