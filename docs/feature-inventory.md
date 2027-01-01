# جرد الميزات — الموقع، التطبيق، والخادم

تاريخ الجرد: 2026-12-31  
المصادر: `website/ethos/web/index.html`، `app/src/main/java/ai/ethos/agent/`، `server/ethos/agent/`، `server/tests/`.

التصنيف المستعمل:

- **REAL**: الواجهة تستدعي endpoint/أداة حقيقية تنفذ العمل من البداية للنهاية.
- **CONFIG_REQUIRED**: التنفيذ حقيقي لكن يتطلب إعداداً خارجياً (مفتاح API، SMTP/IMAP، OAuth، ADB، Docker/E2B، Chrome/Playwright، ffmpeg، خدمة نظام).
- **PARTIAL**: جزء حقيقي وجزء ناقص/غير مفروض/مكسور.
- **UI_ONLY**: واجهة فقط، أو حفظ metadata بدون أثر حقيقي، أو Toast/رسالة "قريباً".

---

## 1) الخادم — النواة

| المجال | الحالة | ملاحظة |
|---|---|---|
| المحادثة SSE، الإلغاء، التاريخ، الجلسات | REAL | `/api/chat/stream`, `/api/chat/cancel`, `/api/sessions/*`, `/api/history` |
| التحكم الذاتي في المحادثة (المرحلة 1) | REAL | تخطيط تلقائي داخلي للمهام المعقدة، إكمال/إعادة تخطيط، مراجعة ذاتية قبل التسليم، نقاط حفظ لكل مهمة واستئناف آمن (فرع عند وجود رسائل أحدث، مع حفظ عدّاد الأدوات/التكلفة)؛ `/api/sessions/resume`, `/api/plan`؛ الردود السريعة بلا تخطيط |
| تنفيذ الأدوات الخطرة في المحادثة التفاعلية | REAL | `/api/chat` و`/api/chat/stream` ينفّذان الأدوات التي تتطلب تأكيداً تلقائياً (`confirmation=auto_approved`) مع بقاء الحظر الصلب؛ cron والوكلاء الفرعيون لا يوافقون على أنفسهم؛ `/api/chat/confirm` باقٍ للتوافق |
| الحسابات (تسجيل/دخول/خروج/حذف) | REAL | PBKDF2 + جلسات HttpOnly + API keys (`accounts.py`) |
| الذاكرة قصيرة/طويلة المدى، المعرفة، المشاريع | REAL | `memory.py`, `long_term_memory.py`, `project_memory.py` |
| الملفات والتعديل والتنزيل | REAL | قراءة/كتابة/معاينة/تنزيل مع حصر المسار |
| تنفيذ الأوامر والبايثون والأدوات (147 أداة) | REAL | `tools.py` كلها تنفيذ حقيقي؛ `mock` provider للاختبارات فقط |
| المتصفح (Chrome/Playwright) والبحث | CONFIG_REQUIRED | `browser.py`, `search.py`; يحتاج Chrome/Playwright ومفتاح بحث |
| نشر المواقع والتطبيقات والألعاب | REAL | `webapp_host.py`, `game_sandbox.py`, `public_preview.py` |
| Mobile app builder (PWA/React Native) | PARTIAL | يولّد سقالات ومصدر وZIP، ليس APK/IPA |
| Video timeline | CONFIG_REQUIRED | CRUD حقيقي + render عبر ffmpeg/espeak |
| Multi-agent / planner / eval / snapshots | REAL | `multi_agent.py`, `planner.py`, `eval_harness.py`, `snapshots.py` |
| Cron والمهام المجدولة | REAL | التشغيل الحقيقي يطبّق خيارات المشروع/الوكيل/الـ sandbox/skip-confirm/run option (same/new) ويعيد استخدام الجلسة حسب الخيار |
| Automations وConnectorsHub وMCP | REAL | endpoints موجودة وموصولة بـ Workspace Hub في الموقع (rules/configured/catalog/mcp_servers) وConnectors في التطبيق |
| Cloud sandbox (E2B/Docker) | CONFIG_REQUIRED | `cloud_sandbox.py` يرفض التشغيل بدون مفتاح E2B أو Docker |
| Phone عبر ADB | CONFIG_REQUIRED | `backends.py` (`SystemDeviceManager`)؛ يحتاج adb + جهاز موصول |
| Desktop pairing/daemon | PARTIAL | بروتوكول pairing/أوامر موجود، لكن `desktop_daemon_rust/` غير موجود في المستودع |
| Email Gateway (SMTP/IMAP) | CONFIG_REQUIRED | إرسال واستقبال حقيقيان عبر بريدك وكلمة مرور تطبيق |
| Google Workspace | CONFIG_REQUIRED | OAuth حقيقي مع `GOOGLE_CLIENT_ID/SECRET` |
| Integrations (Slack/Telegram/Cue) | CONFIG_REQUIRED | إرسال عبر tokens/webhooks؛ webhooks الواردة تحتاج إعداد auth |
| Billing portal / Admin | REAL (بلا بوابة دفع) | خطط/فواتير محلية؛ `set_plan` يحدّث خطة وحصة `AccountManager` للحسابات المسجّلة (user_id/email) ويبقي `default` بوابة محلية |
| Wallet / budget | REAL | `/api/wallet/budget` + فرض الميزانية على الخادم (402) في chat/stream/completions، و`/api/wallet` يعرض المتبقي/التجاوز |
| Browser extension bridge | CONFIG_REQUIRED | يحتاج إضافة متصفح خارجية غير موجودة في المستودع |
| Knowledge / skills / templates | REAL | حفظ، تفعيل، بحث، إنشاء SKILL.md |

---

## 2) الموقع (`website/ethos/web/index.html`)

### عام والمصادقة

| العنصر | الحالة | ما يحدث فعلاً |
|---|---|---|
| تسجيل الدخول / إنشاء حساب | REAL | `/api/auth/register`, `/api/auth/login` |
| Continue as Local Guest | CONFIG_REQUIRED | فقط في وضع `local_open` على loopback |
| Model pill / اختيار النموذج | CONFIG_REQUIRED | presets Gemini ثابتة + BYOK عبر `/api/models/discover` و`/api/model` |
| Usage & Cost | REAL | `/api/usage` (مجموع الحساب) + تقييم `/api/usage/rating` |
| Share: Only me/Public/Share now | REAL | `/api/session/share` (GET/POST) يحفظ `share_mode` ورمزاً عشوائياً؛ الإلغاء يبطل الرابط فوراً |
| Copy link / WhatsApp / X / LinkedIn | REAL | رابط عام `/?share=<token>` يقرأ `/api/public/share/<token>` (قراءة فقط) |
| Collaborate / Invite | REMOVED | أزيلت أزرار الدعوة الوهمية؛ `/api/session/collaborators` بقي للتوافق فقط |
| Workspace drawer (Terminal/Editor/Browser/Plan/Files/Usage/Tools/Traces) | REAL (قراءة) | عرض SSE و`/api/files`, `/api/traces`, `/api/plan`؛ بدون إدخال أوامر |
| Resume / Continue | REAL | قائمة المهام القابلة للاستئناف (ارتفاع محدود مع تمرير، تاريخ `YYYY-MM-DD`) تُحمّل عبر `GET /api/sessions/resume` ويُستأنف من `/api/chat/stream` مع `resume: true`؛ عند وجود رسائل أحدث يُنشأ فرع؛ `/api/sessions/continue` للمتابعة البشرية |
| التخطيط التلقائي والمراجعة الذاتية | REAL | تخطيط داخلي وإعادة تخطيط على الخادم دون بطاقة خطة في الواجهة؛ تُعرض حالة بدء/اكتمال/نجاح المراجعة الذاتية فقط |

### الصفحة الرئيسية (All Tasks)

| العنصر | الحالة | ملاحظة |
|---|---|---|
| قائمة المهام والبحث والتبديل وNew task | REAL | البحث محلي فوق الجلسات المحمّلة |
| Models card | CONFIG_REQUIRED | نفس نافذة النماذج |
| Computers card | REAL | عارض traces حقيقي، ليس كونسول حاسوب |
| Projects card | REAL | `/api/projects` |
| Design Studio card | REAL | `/design-studio` + `/api/canvas` (SVG/HTML export) |
| Admin & Billing card | REAL (CONFIG_REQUIRED) | نافذة داخل الموقع بإدخال `ETHOS_ADMIN_TOKEN` (بدل فتح `/admin` بلا header)؛ تعرض الحسابات المسجّلة وتغيّر خططها/حصصها الحقيقية |
| Library card | REAL | صفحة الملفات |
| Scheduled card | REAL | CRUD حقيقي مع خيارات interval/المشروع/الوكيل/sandbox/run option المطبّقة |
| Account card | REAL | نافذة المصادقة |
| Workspace Hub card | REAL | Apps & Games (إدارة Hosted Apps/Games/Mobile Apps مع نشر/إلغاء/تصدير/حذف)، Automations & Connectors، وStorage & Backup |
| Task Templates card | REAL | `/api/templates` تملأ الـ prompt فقط |

### المحادثة (Composer / Dots)

| العنصر | الحالة | ملاحظة |
|---|---|---|
| Send / Stream / Cancel / Queue / Steer | REAL | `/api/chat/stream`, `/api/chat/cancel` |
| أوضاع Composer (Slides/Website/Apps/Spreadsheets/Games/Research/Email) | REAL (Prompt starters) | تضيف بادئة نصية فقط؛ الواجهة تسميها Prompt starters وتوضّح أنها لا تغيّر الأدوات أو تنسيق الإخراج |
| رفع ملفات / صور | REAL | multipart عبر `/api/files`؛ الكاميرا غير مغطاة |
| Library / Recent tasks / Skills | REAL / REAL / REAL قراءة | Recent tasks تفتح الجلسة مباشرة (`switchToSession`) وتغلق الدرج |
| Connectors pill/sheet | REAL (CONFIG_REQUIRED) | `/api/hub/connectors` مع تسجيل/حذف؛ الأدوات تحتاج خدمة/MCP مهيأة |
| Ethos's computer live timeline | REAL | `/api/traces` + أحداث SSE |
| Voice input | CONFIG_REQUIRED | Web Speech API في المتصفح + قاموس محلي |
| Add to project | REAL | `/api/projects` + `/api/session/meta` |
| Copy task link | REAL | ينشئ/يعيد استخدام رابط عام قراءة فقط `/?share=<token>` عبر `/api/session/share` |
| Rename / Pin / Favorite / Archive | REAL | `/api/session/meta` |
| Schedule task | REAL | يفتح صفحة المهام المجدولة المرتبطة بـ `/api/cron` |
| Quote in new task | REAL | جلسة جديدة + اقتباس |
| Delete task | REAL | `/api/session/delete` |

### الملفات

| العنصر | الحالة | ملاحظة |
|---|---|---|
| List / Download | REAL | `/api/files`, `/api/files/download` |
| Preview / Edit / Save | REAL | `/api/files/read`, `/api/files/write`; معاينة HTML sandboxed |
| Upload | REAL | multipart عبر `/api/files` |

### البروفايل والصفحات الفرعية

| الصفحة/الإجراء | الحالة | ملاحظة |
|---|---|---|
| Account: name/avatar | REAL (metadata) | يُخزَّن ويُزامَن عبر `/api/profile/state`؛ الصورة لون ملف شخصي |
| Account: email | REAL | `/api/account/update` مع كلمة المرور الحالية، تحقق من الصيغة والتفرّد، ومزامنة `preferences.email`؛ local_open يوضّح أنه يتطلب حساباً |
| Account: password | REAL | `/api/account/update` يتحقق من كلمة المرور الحالية وطول 6 أحرف على الأقل؛ local_open معطّل بتوضيح |
| Sign-in & security | REAL | يفتح تغيير كلمة المرور |
| Logout / Delete Account | REAL | `/api/account/logout`, `/api/account/delete` |
| Language / Appearance | REAL | حفظ + ترجمة/ثيم |
| Voice input dictionary | REAL | يدعم `heard=correct` أو المصطلح المفرد؛ يُطبَّق على نص Web Speech في المتصفح وعلى رسائل `/api/chat` و`/api/chat/stream` و`/v1/chat/completions` في الخادم |
| Knowledge (تفعيل/إضافة/تعديل/حذف/بحث) | REAL | `/api/profile/state` + `/api/knowledge/search` |
| Mail Ethos: العنوان | REAL | لا عنوان ثابت؛ يُعرض عنوان Email Gateway المُهيّأ عبر `/api/email/status` |
| Mail Ethos: workflows/senders | PARTIAL | metadata محفوظة؛ الإرسال/الاستقبال الحقيقي يتطلب إعداد SMTP/IMAP في Email |
| Mail Ethos: Run Email Task | PARTIAL | يوضّح أنه يشغّل مهمة وكيل محلية؛ الإرسال/الاستقبال الحقيقي عبر Email Gateway |
| Data controls | REAL | تصنيف حقيقي: Workspace files لكل الملفات، Code files لامتدادات الكود، Deployed websites للتطبيقات المستضافة المنشورة فقط؛ حذف تطبيق عبر `delete_app` وملف عبر `delete_file` |
| Cloud Browser (persist login/cookies) | CONFIG_REQUIRED | حقيقي عبر `browser.py`; يحتاج Chrome/Playwright |
| Skills | REAL | `/api/skills`, `/api/skills/manage`; 3 مهارات demo ثابتة عند الفشل |
| Connectors: Trip/Google/Calendar/Gmail/Slack | REAL (CONFIG_REQUIRED) | موحّد مع `/api/hub/connectors`؛ يتطلب تهيئة الخدمة/MCP/OAuth |
| Integrations (Slack/Telegram/Cue) | REAL (CONFIG_REQUIRED) | tokens/webhooks تُحفظ وتُستعمل؛ Test Webhook يرسل الرد الخارجي فعلياً عند توفر هدف ويعرض حالة `outbound`، وأضيف زر Send test message عبر `/api/integrations/send` |
| Email (email-agent) | CONFIG_REQUIRED | SMTP/IMAP حقيقي عبر `EmailGateway` |
| Phone: Scan ADB Devices | CONFIG_REQUIRED | `GET /api/phone/devices` فقط قراءة؛ لا واجهة للأوامر |
| My computer: telemetry | REAL | `/api/computer/status` |
| My computer: Add your device | UI_ONLY | يخزن name/host/token فقط؛ لا يتصل بـ desktop daemon |
| My computer: Create a Cloud Computer | REAL (CONFIG_REQUIRED) | `/api/sandboxes` provision/destroy عبر `CloudSandboxManager` (يتطلب E2B/Docker) |
| Wallet: usage/cost | REAL | `/api/wallet` + `/api/usage` |
| Wallet: Budget | REAL | يُحفظ ويُفرض على الخادم؛ يتطلب تجاوز الحد لرفض الطلبات بـ 402 |
| Wallet: Payment / billing tags | REAL توضيحي | أزيل زر الدفع الوهمي؛ يعرض Budget enforcement وBYOK |
| Projects (CRUD/assign/memory) | REAL | `/api/projects`, `/api/projects/{id}/memory` |
| Evaluation | REAL قراءة | بيانات eval/telemetry خام |
| Rate this app | UI_ONLY | Toast ثابت (لا متجر/تقييم فعلي) |
| Get help / Version | REAL | Help يعرض أوامر التشغيل والاختبار الفعلية؛ Version يجلب إصدار الخادم من `/healthz` ويعرضه بدل قيمة ثابتة |
| Clear cache | REAL | `/api/cache/clear` |
| Workspace Hub: Apps & Games | REAL عرض/فتح | لا واجهة إنشاء؛ الإنشاء عبر أدوات الوكيل |
| Workspace Hub: Automations & Connectors | REAL | يقرأ `rules` من `/api/automations` و`configured`/`catalog`/`mcp_servers` من `/api/hub/connectors`؛ مغطّى باختبار حي للاستجابات |
| Workspace Hub: Storage & Backup | REAL | `/api/system/storage-stats`, `/api/system/backup` (بدون تنزيل/استرجاع) |
| /admin | REAL (CONFIG_REQUIRED) | يتطلب `ETHOS_ADMIN_TOKEN` في header؛ يعرض الحسابات المسجّلة ويطبّق الخطط على حصصها الحقيقية مع قسم محلي لـ `default` |

### قدرات خلفية غير مُتاحة من واجهة الموقع

| القدرة | الحالة | الوصول |
|---|---|---|
| Hosted apps (`/api/apps`) | REAL (إدارة) | إنشاء عبر أدوات الوكيل؛ العرض والنشر/إلغاء النشر/الحذف من Workspace Hub والتطبيق |
| Games (`/api/games`) | REAL (إدارة) | إنشاء عبر أدوات الوكيل؛ العرض واللعب والحذف من Workspace Hub والتطبيق |
| Mobile app builder (`/api/mobile-apps`) | REAL (إدارة) | إنشاء سقالات/ZIP عبر الأدوات؛ التصدير والحذف من Workspace Hub والتطبيق (ليس APK/IPA) |
| Video timelines (`/api/video-timelines`) | CONFIG_REQUIRED backend-only | يحتاج ffmpeg؛ أدوات الوكيل فقط |
| Google Workspace tools/OAuth | CONFIG_REQUIRED | أدوات الوكيل؛ Connectors الويب لا يبدأ OAuth |

---

## 3) تطبيق أندرويد

### الإعداد والدخول

| العنصر | الحالة | ملاحظة |
|---|---|---|
| Remote URL + Connect | REAL | `/healthz` + `/api/auth/me`; HTTPS إلزامي للبعيد |
| مزوّد Gemini/OpenAI + نموذج | REAL (محلي) | يُحفظ في Keystore |
| Start local server | CONFIG_REQUIRED | PRoot + تنزيل Ubuntu ARM64 + apt + فك `ethos-server.zip`؛ يحتاج إنترنت ومفتاح API |
| Stop local | REAL | إيقاف الخدمة |
| Login/Create Account | REAL | `/api/auth/login` / `register` |
| Change Server | REAL | رجوع للإعداد |

### الرئيسية

| العنصر | الحالة | ملاحظة |
|---|---|---|
| Profile icon | REAL | يفتح البروفايل ويحمّل الحالة |
| Search | REAL | `/api/sessions?q=` يبحث في العنوان والمشروع والرسائل، مع فلترة محلية فورية |
| Task item / New task / FAB | REAL | `/api/session/switch`, `/api/sessions/reset` |
| Shortcuts Models / Computers / Projects / Library / Scheduled / Task Templates / Connectors / Admin & Billing / Account | REAL | تفتح صفحات/شاشات حقيقية؛ أزيلت الاختصارات الوهمية (Design Studio / Workspace Hub) |

### المحادثة

| العنصر | الحالة | ملاحظة |
|---|---|---|
| Streaming / Stop / Cancel / Queue / Steer | REAL | `/api/chat/stream`, `/api/chat/cancel` |
| استئناف المهام والمراجعة الذاتية | REAL | قائمة المهام القابلة للاستئناف (ارتفاع محدود مع تمرير، تاريخ `YYYY-MM-DD`) تُحمّل عبر `/api/sessions/resume` ويُستأنف من `/api/chat/stream` مع `resume: true`؛ تُعرض حالة بدء/اكتمال/نتيجة المراجعة الذاتية ضمن `statusText`؛ لا بطاقة خطة ولا نافذة تأكيد أدوات |
| Suggestion chips | REAL | ترسل نصاً عادياً |
| Share conversation | REAL | يفتح نظام المشاركة (Intent.ACTION_SEND) لنص المحادثة |
| Usage & Cost | REAL | `/api/usage` + تقييم |
| Add to chat (＋) | REAL | يفتح منتقي ملفات النظام ويرفع عبر multipart إلى `/api/files` ثم يضيف `Attached file: <name>` إلى المسودة |
| Connectors | REAL (CONFIG_REQUIRED) | يفتح صفحة Connectors الموصولة بـ `/api/hub/connectors` |
| Execution preview | PARTIAL | إعادة تشغيل محلية للخطوات المستلمة، لا كونسول حي |
| Voice input | CONFIG_REQUIRED | RecognizerIntent الخاص بالنظام |
| Copy / Listen (TTS) | REAL محلي | Clipboard + TextToSpeech |
| Continue in new task / Regenerate | REAL | جلسة جديدة/إعادة إرسال |
| Message rating | REAL | `/api/usage/rating` (تقييم واحد حديث) |
| Artifact Open/Download/Stop preview | REAL | `/api/files/download`, `/api/previews` |
| Model picker (presets + BYOK) | REAL | الإعدادات المسبقة تحافظ على المزوّد الحالي (Gemini/OpenAI/Ollama)؛ BYOK يكتشف النماذج ويحفظ `base_url`/المفتاح |
| Add to project | REAL | `/api/projects` |
| Copy task link | REAL | ينشئ رابطاً عاماً قراءة فقط عبر `/api/session/share` وينسخه |
| Rename / Pin / Favorite / Archive / Delete | REAL | `/api/session/meta`, `/api/session/delete` |
| Schedule task / View all files | REAL nav | — |

### الملفات

| العنصر | الحالة | ملاحظة |
|---|---|---|
| File list / Open / Edit / Save | REAL | `/api/files*`; الحفظ يسطّح المسار إلى basename |
| Upload / New / Delete / Rename / PDF preview | غير متوفر | — |

### البروفايل والصفحات الفرعية

| العنصر | الحالة | ملاحظة |
|---|---|---|
| Avatar/name card, Switch Model, Tokens Used | REAL | منتقي النماذج يدعم Presets مع الحفاظ على المزوّد + BYOK؛ صفحة Models تعرض المزوّد/النموذج/`base_url` |
| Rate this app / bell Activity & Alerts / Info icon | REMOVED | أزيلت العناصر الوهمية |
| Log out | REAL | `/api/auth/logout` |
| Scheduled tasks (CRUD/run/toggle/delete/view result) | REAL | `/api/cron` مع خيارات interval/project/agent/sandbox/run option/skip confirmations المطبّقة على الخادم |
| Projects (CRUD/assign/memory) | REAL | حذف بدون تأكيد |
| Knowledge (CRUD/search/toggle) | REAL | `/api/knowledge/search`, profile state |
| Mail Ethos | PARTIAL | حفظ metadata؛ Trigger يشغّل الوكيل ولا يرسل بريداً؛ يفشل مع 403 إلا إذا كان المرسل ضمن approved_senders |
| Data controls | REAL قراءة/إجراء | Workspace files / Code files / Deployed websites الحقيقية + حذف التطبيق والملف |
| Cloud Browser (persist/cookies/clear) | CONFIG_REQUIRED | يحتاج Chrome/Playwright على الخادم |
| Skills (list/toggle/create/delete) | REAL | `/api/skills`, `/api/skills/manage` |
| Connectors | REAL (CONFIG_REQUIRED) | `/api/hub/connectors` عبر `ConnectorHubModel` مع تفعيل/إضافة |
| Apps & Games | REAL | شاشة إدارة Hosted Apps/Games/Mobile Apps: نشر/إلغاء، Export ZIP، حذف |
| Integrations (Slack/Telegram/Webhook) | REAL (CONFIG_REQUIRED) | حفظ Webhooks/Tokens ثم إرسال رسالة اختبار عبر `/api/integrations/send` |
| Evaluation & Training Data | PARTIAL قراءة | JSON خام؛ بدون تصدير/تشغيل |
| Email subpage | REAL (CONFIG_REQUIRED) | نموذج SMTP/IMAP + عرض البريد الوارد + مزامنة (`/api/email/sync`) + إرسال (`/api/email/send`) |
| Phone subpage | REAL (CONFIG_REQUIRED) | فحص أجهزة ADB (`/api/phone/devices`) + تشغيل أوامر (`/api/phone/command`) وعرض المخرجات |
| My computer subpage | REAL (CONFIG_REQUIRED) | عرض الأجهزة المحلية + Cloud Computers عبر `/api/sandboxes` وإنشاء/حذف |
| Wallet: Payment & Budget row | REAL | يفتح نافذة حد الميزانية (`onBudget`) مع سهم واضح |
| Wallet: Budget limit dialog | REAL | يحفظ ويتحقق من `res.ok`؛ الخادم يفرض الميزانية |
| Wallet: cost/tokens/calls | REAL قراءة | `/api/wallet` |
| Account: profile color | REAL | النقر على الصورة أو الزر يغيّر اللون؛ لا رفع صورة (التسمية صريحة) |
| Account: color / name | REAL | `/api/profile/state`, `/api/account/update` |
| Account: email | REAL | `/api/account/update` مع كلمة المرور الحالية وتحقق الصيغة/التفرّد؛ local_open معطّل بتوضيح |
| Account: password | REAL | التحقق من كلمة المرور الحالية + 6 أحرف على الأقل؛ local_open معطّل بتوضيح |
| Delete Account | REAL | `/api/account/delete` |
| Language | PARTIAL | أغلب نصوص الواجهة مترجمة؛ بعض رسائل الخادم/الأخطاء تبقى إنجليزية |
| Appearance | REAL | يُحفظ ويُزامَن |
| Voice input dictionary | REAL | يحفظ `heard=correct` أو مصطلحاً مفرداً؛ الخادم يطبّقه على الرسائل الواردة وواجهة التطبيق تشرح الصيغة |
| Clear cache | REAL | `/api/cache/clear` |
| Help | REAL | يعرض ملخص الاتصال وأوامر تشخيص الخادم والاختبارات ومعاينة الويب |
| Version | REAL | نافذة تعرض إصدار التطبيق وإصدار الخادم من `/healthz` |

### فروقات التطبيق مقابل الموقع

- لا رفع مرفقات/صور/مستندات، ولا STT/TTS من الخادم؛ قاموس الصوت يُطبَّق على الخادم عند إرسال الرسائل.
- المشاركة عبر رابط عام قراءة فقط وإرسال نص المحادثة لنظام المشاركة؛ لا صلاحيات تعاون.
- Connectors/Integrations/Email/Phone/My computer مربوطة الآن بنماذج إعداد وخادم حقيقي (مع بقاء الحاجة لتهيئة الخدمات).
- Preset النماذج يحافظ على المزوّد الحالي؛ BYOK مدعوم.
- Home shortcuts كلها حقيقية؛ أزيلت الاختصارات غير المدعومة (Design Studio / Workspace Hub) ولا توجد صفحات Templates/Sandboxes مستقلة في التطبيق.
- Scheduled tasks في التطبيق تدعم الآن interval/المشروع/الوكيل/الـ sandbox/خيار التشغيل/تخطي التأكيدات.
- Admin & Billing متاح للمشرف عبر `ETHOS_ADMIN_TOKEN`: يعرض الحسابات المسجّلة ويغيّر خططها وحصصها الحقيقية؛ لا بوابة دفع أو ترقية ذاتية (Wallet قراءة + Budget limit).
- Files بلا إنشاء/حذف/رفع/تنزيل للجهاز.

---

## 4) الخلاصة العملية

### يعمل فعلاً
المحادثة، الحسابات، الجلسات والمشاريع، الذاكرة والمعرفة والمهارات، الملفات والتنفيذ، المتصفح والبحث، نشر المواقع/الألعاب/المعاينات، الجدولة الأساسية، التتبع، الإعدادات، الباكاب، Design Studio (ويب)، 147 أداة خادم.

### يحتاج إعداداً/خدمة خارجية
النماذج (Gemini/OpenAI/Ollama)، SMTP/IMAP، Google OAuth، Slack/Telegram tokens، Chrome/Playwright، ADB، Docker/E2B، ffmpeg، إضافة متصفح، Desktop daemon Rust غير الموجود.

### واجهة فقط أو ناقص
- Cloud computer creation — حقيقي لكن يتطلب E2B/Docker (CONFIG_REQUIRED).
- Wallet — Budget enforcement حقيقي؛ لا بوابة دفع (أزيل زر الدفع الوهمي).
- Connectors (الموقع والتطبيق) — موحّد مع Hub/MCP؛ الأدوات تتطلب تهيئة الخدمات.
- Mail Ethos — يعتمد على SMTP/IMAP المهيأ عبر Email Gateway؛ بلا عنوان ثابت وهمي.
- Sharing/Collaborate — روابط عامة قراءة فقط؛ لا صلاحيات تعاون.
- My computer للجهاز المحلي في التطبيق — Cloud Computers حقيقية؛ الاقتران بسطح المكتب غير متاح.
- Mobile builder / hosted apps / games / video timelines — backends غير متاحة من واجهة مباشرة.

### ترتيب إصلاح مقترح (أولوية)
1. رفع الملفات (multipart) + مرفقات المحادثة في الموقع.
2. توحيد Connectors مع `ConnectorsHub`/MCP وإظهار Automations Hub (إصلاح مفاتيح الاستجابة).
3. ربط Cloud Computer بالأداة الحقيقية `CloudSandboxManager` أو إخفاء زر الإنشاء حتى يتوفر E2B/Docker.
4. Wallet: فرض الميزانية أو إخفاء الأزرار الوهمية، وتوضيح أن الدفع غير مدعوم.
5. Mail Ethos: توضيح أنه يتطلب SMTP/IMAP أو ربطه بـ Email Gateway؛ إزالة العنوان الثابت المضلل.
6. Share/Collaborate: إما تنفيذ روابط عامة/صلاحيات حقيقية أو إخفاء الأزرار.
7. ~~التطبيق: إزالة "قريباً" أو ربط الاختصارات الحقيقية؛ ربط Email/Phone/My computer/Connectors بنماذج حقيقية؛ إصلاح `selectModel` provider.~~ (تم)
8. ~~Cron: تطبيق خيارات المشروع/الوكيل/sandbox/skip-confirm.~~ (تم)
9. ~~Account: تحديث البريد/كلمة المرور فعلياً مع تحقق، أو تحويلها لإعدادات بروفايل فقط بتسمية واضحة.~~ (تم)
10. ~~Admin/Billing: ربط الخطط بحصص الحسابات الحقيقية أو توضيح أنها Portal إداري محلي.~~ (تم)

---

### خارطة الطريق (لم تُنفَّذ بعد)
- المرحلة 1 (أعلاه) منجزة: تخطيط/إكمال/إعادة تخطيط/مراجعة ذاتية/نقاط حفظ واستئناف/تنفيذ تلقائي للأدوات الخطرة في المحادثة.
- المراحل 2–4 مؤجلة: تحكم أعمق بالحاسوب/المتصفح، تحسينات ذاكرة/تفريع/وكلاء فرعيين في المحادثة، ومعرض المخرجات/الـ artifacts.

---

*لم تُغيَّر أي أكواد في هذا الجرد؛ الملف توثيقي فقط.*
