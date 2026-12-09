// Вход в WhatsApp Web на ноуте. Запускает ВЛАДЕЛЕЦ в терминале:
//   cd ~/assistant/wa && node login.js
// Покажет QR-код: телефон → WhatsApp → Настройки → Связанные устройства → Привязать устройство.
// После входа ждёт синхронизацию чатов и выходит сам. Боту этот скрипт не разрешён.
'use strict';
const qrcode = require('qrcode-terminal');
const { makeClient, withLock } = require('./common');

withLock(async () => {
  const client = makeClient();
  let qrShown = 0;
  client.on('qr', (qr) => {
    qrShown += 1;
    if (qrShown > 5) { console.log('QR так и не отсканирован — запусти заново.'); process.exit(1); }
    console.log(`\nОтсканируй телефоном (WhatsApp → Связанные устройства → Привязать устройство)` +
      `${qrShown > 1 ? ' — код обновился' : ''}:\n`);
    qrcode.generate(qr, { small: true });
  });
  client.on('loading_screen', (p) => process.stdout.write(`\rЗагрузка чатов: ${p}%   `));
  client.on('auth_failure', (m) => { console.log('\nВход не удался:', m); process.exit(1); });
  const ready = new Promise((r) => client.on('ready', r));
  await client.initialize();
  await ready;
  const name = client.info && client.info.pushname;
  console.log(`\nВошёл${name ? ' как ' + name : ''}. Жду синхронизацию сообщений (1 мин)…`);
  await new Promise((r) => setTimeout(r, 60000));
  const chats = await client.getChats();
  console.log(`Готово: чатов видно ${chats.length}. Окно можно закрыть.`);
  await client.destroy();
  process.exit(0);
}).catch((e) => { console.error('Ошибка:', e.message); process.exit(1); });
