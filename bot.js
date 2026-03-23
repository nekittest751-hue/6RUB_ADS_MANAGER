const express = require('express');
const TelegramBot = require('node-telegram-bot-api');
const fs = require('fs');
const path = require('path');

const TOKEN = process.env.TOKEN;
const ADMIN_IDS = (process.env.ADMIN_IDS || '')
  .split(',')
  .map((s) => s.trim())
  .filter(Boolean);
const RENDER_EXTERNAL_URL = process.env.RENDER_EXTERNAL_URL;
const PORT = process.env.PORT || 3000;
const STAR_PRICE = parseInt(process.env.STAR_PRICE || '15', 10);
const CARD_PRICE_RUB = parseInt(process.env.CARD_PRICE_RUB || '199', 10);
const PAYMENT_PROVIDER_TOKEN = process.env.PAYMENT_PROVIDER_TOKEN || '';
const CRYPTO_TEXT = process.env.CRYPTO_TEXT || 'USDT TRC20: YOUR_ADDRESS_HERE';

if (!TOKEN) {
  console.error('TOKEN is missing');
  process.exit(1);
}

if (!RENDER_EXTERNAL_URL) {
  console.error('RENDER_EXTERNAL_URL is missing');
  process.exit(1);
}

const app = express();
app.use(express.json());

const bot = new TelegramBot(TOKEN, { polling: false });
const DATA_FILE = path.join(__dirname, 'data.json');

const SERVICES = {
  youtube: {
    title: 'YouTube реклама',
    desc: 'Интеграции, упоминания, Shorts и нативные размещения.'
  },
  tiktok: {
    title: 'TikTok реклама',
    desc: 'Нативные ролики, упоминания и быстрые тесты креативов.'
  },
  shorts: {
    title: 'Shorts / Reels',
    desc: 'Короткие форматы для быстрого охвата и прогрева.'
  }
};

const FAQ_TEXT = `
❓ Частые вопросы

1) Есть ли первая заявка бесплатно?
Да, первая завершённая заявка для Telegram ID бесплатная.

2) Сколько занимает обработка?
Обычно от 10 минут до 24 часов.

3) Какие платформы вы берёте?
YouTube, TikTok, Shorts / Reels.

4) Как проходит оплата?
После первой бесплатной заявки доступны Telegram Stars, карта и крипта.
`;

const PRICES_TEXT = `
💼 Прайс 6RUB ADS MANAGER

🎁 Первая заявка — бесплатно

💫 После этого:
— Telegram Stars: ${STAR_PRICE} ⭐
— Карта: ${CARD_PRICE_RUB} ₽
— Крипта: вручную по инструкции

📺 YouTube / 🎵 TikTok / ⚡ Shorts доступны в любом формате.
`;

const sessions = new Map();
let db = loadDB();

function defaultDB() {
  return {
    leads: [],
    users: {},
    counters: { lead: 1000 }
  };
}

function loadDB() {
  try {
    if (!fs.existsSync(DATA_FILE)) {
      const fresh = defaultDB();
      fs.writeFileSync(DATA_FILE, JSON.stringify(fresh, null, 2));
      return fresh;
    }
    const raw = fs.readFileSync(DATA_FILE, 'utf-8');
    const parsed = JSON.parse(raw);
    return {
      leads: Array.isArray(parsed.leads) ? parsed.leads : [],
      users: parsed.users && typeof parsed.users === 'object' ? parsed.users : {},
      counters: parsed.counters && typeof parsed.counters.lead === 'number' ? parsed.counters : { lead: 1000 }
    };
  } catch (err) {
    console.error('Failed to load DB:', err.message);
    return defaultDB();
  }
}

function saveDB() {
  fs.writeFileSync(DATA_FILE, JSON.stringify(db, null, 2));
}

function getUser(userId) {
  if (!db.users[String(userId)]) {
    db.users[String(userId)] = { freeUsed: false };
    saveDB();
  }
  return db.users[String(userId)];
}

function nextLeadId() {
  db.counters.lead += 1;
  saveDB();
  return `L${db.counters.lead}`;
}

function humanDate() {
  return new Date().toLocaleString('ru-RU', { timeZone: 'Europe/Warsaw' });
}

function isAdmin(userId) {
  return ADMIN_IDS.includes(String(userId));
}

function getLeadById(id) {
  return db.leads.find((lead) => lead.id === id);
}

function upsertLead(lead) {
  const index = db.leads.findIndex((item) => item.id === lead.id);
  if (index >= 0) db.leads[index] = lead;
  else db.leads.unshift(lead);
  saveDB();
}

function formatLead(lead) {
  return [
    `🧾 Заявка ${lead.id}`,
    `Статус: ${lead.status}`,
    `Оплата: ${lead.paymentMethod || '—'}`,
    `Бесплатная: ${lead.isFree ? 'да' : 'нет'}`,
    `Платформа: ${lead.platformTitle}`,
    `Имя: ${lead.name || '—'}`,
    `Контакт: ${lead.contact || '—'}`,
    `Бюджет: ${lead.budget || '—'}`,
    `Ссылка: ${lead.link || '—'}`,
    `Задача: ${lead.goal || '—'}`,
    `Комментарий: ${lead.comment || '—'}`,
    `User ID: ${lead.userId}`,
    `Username: ${lead.username || '—'}`,
    `Дата: ${lead.createdAt}`
  ].join('\n');
}

function userMenu() {
  return {
    reply_markup: {
      keyboard: [
        ['🚀 Оставить заявку', '💼 Прайс'],
        ['❓ FAQ', '📞 Контакты']
      ],
      resize_keyboard: true,
      one_time_keyboard: false
    }
  };
}

function platformMenu() {
  return {
    reply_markup: {
      inline_keyboard: [
        [
          { text: '📺 YouTube', callback_data: 'platform:youtube' },
          { text: '🎵 TikTok', callback_data: 'platform:tiktok' }
        ],
        [{ text: '⚡ Shorts / Reels', callback_data: 'platform:shorts' }]
      ]
    }
  };
}

function paymentMenu(leadId, allowCard) {
  const rows = [
    [{ text: `💫 Оплатить Stars (${STAR_PRICE}⭐)`, callback_data: `pay:stars:${leadId}` }],
    [{ text: '🪙 Оплатить криптой', callback_data: `pay:crypto:${leadId}` }]
  ];
  if (allowCard) {
    rows.splice(1, 0, [{ text: `💳 Оплатить картой (${CARD_PRICE_RUB} ₽)`, callback_data: `pay:card:${leadId}` }]);
  }
  return { reply_markup: { inline_keyboard: rows } };
}

function adminLeadButtons(leadId) {
  return {
    reply_markup: {
      inline_keyboard: [
        [
          { text: '🟡 В работу', callback_data: `lead:working:${leadId}` },
          { text: '🟢 Закрыть', callback_data: `lead:done:${leadId}` }
        ],
        [{ text: '🔴 Отклонить', callback_data: `lead:rejected:${leadId}` }]
      ]
    }
  };
}

async function notifyAdmins(text, extra = {}) {
  for (const adminId of ADMIN_IDS) {
    try {
      await bot.sendMessage(adminId, text, extra);
    } catch (err) {
      console.error(`Failed to send to admin ${adminId}:`, err.message);
    }
  }
}

async function notifyLeadStatus(lead) {
  let text = '';
  if (lead.status === 'working') text = `🟡 По заявке ${lead.id} уже работаем.`;
  if (lead.status === 'done') text = `🟢 Заявка ${lead.id} закрыта. Спасибо!`;
  if (lead.status === 'rejected') text = `🔴 Заявка ${lead.id} отклонена.`;
  if (!text) return;

  try {
    await bot.sendMessage(lead.userId, text, userMenu());
  } catch (err) {
    console.error('notifyLeadStatus failed:', err.message);
  }
}

function startSession(chatId) {
  const user = getUser(chatId);
  const lead = {
    id: nextLeadId(),
    status: 'draft',
    createdAt: humanDate(),
    userId: chatId,
    username: '',
    isFree: !user.freeUsed,
    paymentMethod: '',
    paymentStatus: 'none'
  };
  sessions.set(chatId, { step: 'choose_platform', lead });
}

function finalizeLeadForPaymentOrFree(chatId) {
  const session = sessions.get(chatId);
  if (!session) return null;
  const lead = session.lead;
  lead.updatedAt = humanDate();

  const user = getUser(chatId);
  if (lead.isFree) {
    lead.status = 'new';
    lead.paymentMethod = 'free';
    lead.paymentStatus = 'free';
    user.freeUsed = true;
    db.users[String(chatId)] = user;
    upsertLead(lead);
    sessions.delete(chatId);
    return { lead, paidNow: true };
  }

  lead.status = 'awaiting_payment';
  upsertLead(lead);
  sessions.delete(chatId);
  return { lead, paidNow: false };
}

function leadPaymentCaption(lead) {
  return [
    `🧾 Заявка ${lead.id}`,
    `Платформа: ${lead.platformTitle}`,
    `Сумма: ${lead.paymentMethod === 'stars' ? `${STAR_PRICE} Stars` : `${CARD_PRICE_RUB} ₽`}`,
    `Статус: ожидание оплаты`
  ].join('\n');
}

async function sendStarsInvoice(chatId, lead) {
  const payload = `lead:${lead.id}:stars`;
  await bot.sendInvoice(
    chatId,
    `6RUB ADS MANAGER — ${lead.platformTitle}`,
    `Оплата заявки ${lead.id}. После оплаты мы сразу берём в работу.`,
    payload,
    '',
    'XTR',
    [{ label: 'Stars payment', amount: STAR_PRICE }]
  );
}

async function sendCardInvoice(chatId, lead) {
  if (!PAYMENT_PROVIDER_TOKEN) {
    await bot.sendMessage(chatId, 'Оплата картой сейчас не подключена. Выберите Stars или крипту.', userMenu());
    return;
  }

  const payload = `lead:${lead.id}:card`;
  await bot.sendInvoice(
    chatId,
    `6RUB ADS MANAGER — ${lead.platformTitle}`,
    `Оплата заявки ${lead.id}. После оплаты мы сразу берём в работу.`,
    payload,
    PAYMENT_PROVIDER_TOKEN,
    'RUB',
    [{ label: 'Card payment', amount: CARD_PRICE_RUB * 100 }]
  );
}

async function sendCryptoInstructions(chatId, lead) {
  lead.paymentMethod = 'crypto';
  lead.paymentStatus = 'manual_pending';
  lead.status = 'awaiting_manual_payment';
  lead.updatedAt = humanDate();
  upsertLead(lead);

  await bot.sendMessage(
    chatId,
    `🪙 Крипта для заявки ${lead.id}\n\n${CRYPTO_TEXT}\n\nПосле оплаты напишите: ✅ оплатил`,
    userMenu()
  );

  await notifyAdmins(`🪙 Крипта ожидается по заявке ${lead.id}\n\n${formatLead(lead)}`, adminLeadButtons(lead.id));
}

app.get('/', (_req, res) => {
  res.status(200).send('6RUB ADS MANAGER is running');
});

bot.setWebHook(`${RENDER_EXTERNAL_URL}/bot${TOKEN}`);

app.post(`/bot${TOKEN}`, (req, res) => {
  bot.processUpdate(req.body);
  res.sendStatus(200);
});

bot.onText(/\/start/, async (msg) => {
  sessions.delete(msg.chat.id);
  await bot.sendMessage(
    msg.chat.id,
    '👋 Привет! Это 6RUB ADS MANAGER.\n\nОставьте заявку на рекламу в YouTube, TikTok или Shorts. Первая заявка для каждого Telegram ID — бесплатно.',
    userMenu()
  );
});

bot.onText(/\/admin/, async (msg) => {
  if (!isAdmin(msg.from.id)) return;
  await bot.sendMessage(
    msg.chat.id,
    '🛠 Админ-команды:\n\n/leads 10 — последние заявки\n/lead L1001 — открыть заявку\n/stats — статистика\n/price — прайс\n/broadcast текст — рассылка\n'
  );
});

bot.onText(/\/stats/, async (msg) => {
  if (!isAdmin(msg.from.id)) return;
  const total = db.leads.length;
  const free = db.leads.filter((l) => l.paymentMethod === 'free').length;
  const awaiting = db.leads.filter((l) => l.status === 'awaiting_payment' || l.status === 'awaiting_manual_payment').length;
  const paid = db.leads.filter((l) => l.status === 'working' || l.status === 'done').length;

  await bot.sendMessage(
    msg.chat.id,
    `📊 Статистика\n\nВсего: ${total}\nБесплатных: ${free}\nОжидают оплату: ${awaiting}\nВ работе/закрыто: ${paid}`
  );
});

bot.onText(/\/price/, async (msg) => {
  if (!isAdmin(msg.from.id)) return;
  await bot.sendMessage(msg.chat.id, PRICES_TEXT);
});

bot.onText(/\/leads(?:\s+(\d+))?/, async (msg, match) => {
  if (!isAdmin(msg.from.id)) return;
  const count = Math.max(1, Math.min(parseInt(match[1] || '5', 10), 20));
  const items = db.leads.slice(0, count);
  if (!items.length) return bot.sendMessage(msg.chat.id, 'Пока заявок нет.');

  const text = ['📋 Последние заявки:'];
  for (const lead of items) {
    text.push(`${lead.id} — ${lead.status} — ${lead.platformTitle}`);
  }
  await bot.sendMessage(msg.chat.id, text.join('\n'));
});

bot.onText(/\/lead\s+(L\d+)/, async (msg, match) => {
  if (!isAdmin(msg.from.id)) return;
  const lead = getLeadById(match[1]);
  if (!lead) return bot.sendMessage(msg.chat.id, 'Заявка не найдена.');
  await bot.sendMessage(msg.chat.id, formatLead(lead), adminLeadButtons(lead.id));
});

bot.onText(/\/broadcast\s+([\s\S]+)/, async (msg, match) => {
  if (!isAdmin(msg.from.id)) return;
  const message = match[1].trim();
  if (!message) return bot.sendMessage(msg.chat.id, 'Пустое сообщение.');

  const users = [...new Set(Object.keys(db.users))];
  let ok = 0;
  let fail = 0;

  for (const userId of users) {
    try {
      await bot.sendMessage(userId, `📣 Сообщение от менеджера\n\n${message}`, userMenu());
      ok += 1;
    } catch {
      fail += 1;
    }
  }

  await bot.sendMessage(msg.chat.id, `Рассылка завершена. Успешно: ${ok}, ошибок: ${fail}`);
});

bot.on('callback_query', async (query) => {
  const data = query.data || '';
  const fromId = query.from.id;
  const chatId = query.message.chat.id;

  try {
    if (data.startsWith('platform:')) {
      const platform = data.split(':')[1];
      const service = SERVICES[platform];
      if (!service) return;

      const session = sessions.get(chatId) || {};
      session.step = 'name';
      session.lead = session.lead || {
        id: nextLeadId(),
        status: 'draft',
        createdAt: humanDate(),
        userId: chatId,
        username: '',
        isFree: !getUser(chatId).freeUsed,
        paymentMethod: '',
        paymentStatus: 'none'
      };
      session.lead.platform = platform;
      session.lead.platformTitle = service.title;
      sessions.set(chatId, session);

      await bot.answerCallbackQuery(query.id);
      await bot.sendMessage(chatId, `Выбрано: ${service.title}\n${service.desc}\n\nНапишите ваше имя:`);
      return;
    }

    if (data.startsWith('pay:')) {
      const [, method, leadId] = data.split(':');
      const lead = getLeadById(leadId);
      if (!lead) {
        await bot.answerCallbackQuery(query.id, { text: 'Заявка не найдена' });
        return;
      }
      if (lead.userId !== chatId && !isAdmin(fromId)) {
        await bot.answerCallbackQuery(query.id, { text: 'Нет доступа' });
        return;
      }

      lead.paymentMethod = method;
      lead.updatedAt = humanDate();
      upsertLead(lead);

      await bot.answerCallbackQuery(query.id);
      if (method === 'stars') {
        await sendStarsInvoice(chatId, lead);
      } else if (method === 'card') {
        await sendCardInvoice(chatId, lead);
      } else if (method === 'crypto') {
        await sendCryptoInstructions(chatId, lead);
      }
      return;
    }

    if (data.startsWith('lead:') && isAdmin(fromId)) {
      const [, newStatus, leadId] = data.split(':');
      const lead = getLeadById(leadId);
      if (!lead) {
        await bot.answerCallbackQuery(query.id, { text: 'Заявка не найдена' });
        return;
      }
      lead.status = newStatus;
      lead.updatedAt = humanDate();
      upsertLead(lead);

      await bot.answerCallbackQuery(query.id, { text: 'Статус обновлён' });
      await bot.editMessageReplyMarkup(adminLeadButtons(lead.id).reply_markup, {
        chat_id: chatId,
        message_id: query.message.message_id
      }).catch(() => {});
      await notifyLeadStatus(lead);
      return;
    }

    await bot.answerCallbackQuery(query.id);
  } catch (err) {
    console.error('callback error:', err.message);
    try { await bot.answerCallbackQuery(query.id); } catch {}
  }
});

bot.on('pre_checkout_query', async (query) => {
  try {
    await bot.answerPreCheckoutQuery(query.id, true);
  } catch (err) {
    console.error('pre_checkout_query error:', err.message);
  }
});

async function handleSuccessfulPayment(msg) {
  const chatId = msg.chat.id;
  const payload = msg.successful_payment?.invoice_payload || '';
  const parts = payload.split(':');
  const leadId = parts[1];
  const method = parts[2] || 'paid';
  const lead = getLeadById(leadId);

  if (!lead) {
    await bot.sendMessage(chatId, '✅ Оплата прошла, но заявка не найдена. Напишите админу.');
    return;
  }

  lead.status = 'paid';
  lead.paymentMethod = method;
  lead.paymentStatus = 'paid';
  lead.updatedAt = humanDate();
  upsertLead(lead);

  await bot.sendMessage(chatId, `✅ Оплата прошла! Заявка ${lead.id} принята в работу.`, userMenu());
  await notifyAdmins(`💰 Оплата получена по заявке ${lead.id}

${formatLead(lead)}`, adminLeadButtons(lead.id));
}

bot.on('successful_payment', async (msg) => {
  await handleSuccessfulPayment(msg);
});

bot.on('message', async (msg) => {
  const chatId = msg.chat.id;
  const text = (msg.text || '').trim();

  if (!text || text.startsWith('/')) {
    if (msg.successful_payment) {
      await handleSuccessfulPayment(msg);
    }
    return;
  }

  if (text === '🚀 Оставить заявку') {
    startSession(chatId);
    return bot.sendMessage(chatId, 'Выберите платформу:', platformMenu());
  }

  if (text === '💼 Прайс') {
    return bot.sendMessage(chatId, PRICES_TEXT, userMenu());
  }

  if (text === '❓ FAQ') {
    return bot.sendMessage(chatId, FAQ_TEXT, userMenu());
  }

  if (text === '📞 Контакты') {
    return bot.sendMessage(chatId, '📞 Свяжитесь через заявку в боте. После отправки менеджер ответит вам.', userMenu());
  }

  const session = sessions.get(chatId);
  if (!session) {
    const lower = text.toLowerCase();
    if (lower.includes('оплатил') || lower.includes('paid')) {
      return bot.sendMessage(chatId, 'Если вы оплатили криптой, напишите администратору и укажите номер заявки.', userMenu());
    }
    return;
  }

  const lead = session.lead;

  if (session.step === 'name') {
    lead.name = text;
    session.step = 'contact';
    sessions.set(chatId, session);
    return bot.sendMessage(chatId, 'Напишите контакт для связи: @username, Telegram, WhatsApp или другой способ.');
  }

  if (session.step === 'contact') {
    lead.contact = text;
    session.step = 'budget';
    sessions.set(chatId, session);
    return bot.sendMessage(chatId, 'Укажите бюджет на рекламу:');
  }

  if (session.step === 'budget') {
    lead.budget = text;
    session.step = 'link';
    sessions.set(chatId, session);
    return bot.sendMessage(chatId, 'Отправьте ссылку на канал, аккаунт или сайт:');
  }

  if (session.step === 'link') {
    lead.link = text;
    session.step = 'goal';
    sessions.set(chatId, session);
    return bot.sendMessage(chatId, 'Коротко опишите задачу: что рекламируем, кого хотите привлечь и какие сроки.');
  }

  if (session.step === 'goal') {
    lead.goal = text;
    session.step = 'comment';
    sessions.set(chatId, session);
    return bot.sendMessage(chatId, 'Есть ли дополнительные комментарии? Если нет — напишите «нет».');
  }

  if (session.step === 'comment') {
    lead.comment = text;
    lead.username = msg.from.username ? `@${msg.from.username}` : '—';
    const result = finalizeLeadForPaymentOrFree(chatId);
    if (!result) return;

    const { lead: savedLead, paidNow } = result;

    if (paidNow) {
      await bot.sendMessage(chatId, `✅ Ваша первая заявка бесплатна!\n\nНомер заявки: ${savedLead.id}\nСтатус: новая`, userMenu());
      await notifyAdmins(`🎁 Бесплатная заявка\n\n${formatLead(savedLead)}`, adminLeadButtons(savedLead.id));
      return;
    }

    const allowCard = Boolean(PAYMENT_PROVIDER_TOKEN);
    await bot.sendMessage(
      chatId,
      `✅ Заявка ${savedLead.id} создана. Теперь выберите способ оплаты:`,
      paymentMenu(savedLead.id, allowCard)
    );

    await notifyAdmins(`📥 Новая заявка ожидает оплату\n\n${formatLead(savedLead)}`, adminLeadButtons(savedLead.id));
    return;
  }
});

app.listen(PORT, () => {
  console.log(`Server running on port ${PORT}`);
  console.log(`Webhook: ${RENDER_EXTERNAL_URL}/bot${TOKEN}`);
});
