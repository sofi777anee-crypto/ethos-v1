package ai.ethos.agent.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.LocalIndication
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.sp

fun resolveEthosDark(appearance: String, systemDark: Boolean): Boolean = when (appearance) {
    "dark" -> true
    "light" -> false
    else -> systemDark
}

fun resolveEthosBackground(appearance: String, systemDark: Boolean): Color =
    if (resolveEthosDark(appearance, systemDark)) EthosDarkColors.bg else EthosLightColors.bg

data class EthosColors(
    val bg: Color,
    val surface: Color,
    val border: Color,
    val text: Color,
    val muted: Color,
    val green: Color,
    val blue: Color,
    val danger: Color,
    val darkButton: Color,
    val darkButtonText: Color,
    val inputBg: Color,
    val authBg: Color,
    val softBorder: Color,
    val chipBg: Color,
    val avatar: Color,
)

val EthosLightColors = EthosColors(
    bg = Color(0xFFF5F5F5),
    surface = Color(0xFFFFFFFF),
    border = Color(0xFFE5E7EB),
    text = Color(0xFF18181B),
    muted = Color(0xFF71717A),
    green = Color(0xFF16A34A),
    blue = Color(0xFF2563EB),
    danger = Color(0xFFDC2626),
    darkButton = Color(0xFF18181B),
    darkButtonText = Color(0xFFFFFFFF),
    inputBg = Color(0xFFF4F4F5),
    authBg = Color(0xFFF6F6F7),
    softBorder = Color(0xFFECECEE),
    chipBg = Color(0xFFE9E9EC),
    avatar = Color(0xFF0D7C66),
)

val EthosDarkColors = EthosColors(
    bg = Color(0xFF111113),
    surface = Color(0xFF1C1C1F),
    border = Color(0xFF2C2C30),
    text = Color(0xFFF4F4F5),
    muted = Color(0xFFA1A1AA),
    green = Color(0xFF22C55E),
    blue = Color(0xFF3B82F6),
    danger = Color(0xFFEF4444),
    darkButton = Color(0xFFF4F4F5),
    darkButtonText = Color(0xFF18181B),
    inputBg = Color(0xFF23262F),
    authBg = Color(0xFF0F1115),
    softBorder = Color(0xFF2B2F3A),
    chipBg = Color(0xFF23262F),
    avatar = Color(0xFF0D7C66),
)

val LocalEthosColors = staticCompositionLocalOf { EthosLightColors }
val LocalEthosLanguage = staticCompositionLocalOf { "English" }

private val arabicUiStrings = mapOf(
    "Tap to change profile picture" to "غيّر لون الملف الشخصي من الزر أدناه",
    "Saved browser cookies" to "ملفات تعريف الارتباط المحفوظة",
    "Edit Name" to "تعديل الاسم",
    "Edit Email" to "تعديل البريد الإلكتروني",
    "Password" to "كلمة المرور",
    "New password (at least 6 characters)" to "كلمة مرور جديدة (6 أحرف على الأقل)",
    "Task name" to "اسم المهمة",
    "Time (HH:MM)" to "الوقت (ساعة:دقيقة)",
    "What should Ethos do?" to "ماذا تريد من Ethos أن يفعل؟",
    "Create" to "إنشاء",
    "Daily" to "يوميًا",
    "Weekly" to "أسبوعيًا",
    "Hourly" to "كل ساعة",
    "Project name" to "اسم المشروع",
    "Title" to "العنوان",
    "Knowledge content" to "محتوى المعرفة",
    "Edit Knowledge" to "تعديل المعرفة",
    "Search knowledge" to "البحث في المعرفة",
    "Search saved knowledge" to "ابحث في المعرفة المحفوظة",
    "Search" to "بحث",
    "No matching knowledge found" to "لم يتم العثور على معرفة مطابقة",
    "View result" to "عرض النتيجة",
    "Inbox" to "البريد الوارد",
    "Estimated Cost" to "التكلفة التقديرية",
    "Total Tokens" to "إجمالي الرموز",
    "LLM API Calls" to "طلبات النموذج",
    "Shared tasks" to "المهام المشتركة",
    "Archived tasks" to "المهام المؤرشفة",
    "Shared files" to "الملفات المشتركة",
    "Deployed websites" to "المواقع المنشورة",
    "Apps" to "التطبيقات",
    "Restore" to "استعادة",
    "Unshare" to "إلغاء المشاركة",
    "Budget limit" to "حد الميزانية",
    "Payment & Budget" to "الدفع والميزانية",
    "Not configured" to "غير مُعدّ",
    "Configured" to "مُعدّ",
    "Not set" to "غير محدد",
    "Connected" to "متصل",
    "Local devices" to "الأجهزة المحلية",
    "Cloud computers" to "أجهزة الحاسوب السحابية",
    "Device" to "الجهاز",
    "Status" to "الحالة",
    "Email service" to "خدمة البريد",
    "Address" to "العنوان",
    "This section is not available yet." to "هذا القسم غير متاح بعد.",
    "More languages can be added with the full translation pass." to "تتوفر الواجهة بالعربية والإنجليزية.",
    "You will not lose your data if you log out. You can still log in to this account." to "لن تفقد بياناتك عند تسجيل الخروج. يمكنك تسجيل الدخول إلى الحساب مجددًا.",
    "This will delete the account and its profile data. This action cannot be undone." to "سيُحذف الحساب وبيانات ملفه الشخصي. لا يمكن التراجع عن هذا الإجراء.",
    "Add to project" to "إضافة إلى مشروع",
    "All Tasks" to "كل المهام",
    "Appearance: " to "المظهر: ",
    "Archive" to "أرشفة",
    "Are you sure to log out?" to "هل تريد تسجيل الخروج؟",
    "Cancel" to "إلغاء",
    "Chat" to "محادثة",
    "Choose a model" to "اختر نموذجًا",
    "Clear" to "مسح",
    "Close" to "إغلاق",
    "Completed step" to "اكتملت الخطوة",
    "Continue in a new task" to "المتابعة في مهمة جديدة",
    "Create task" to "إنشاء مهمة",
    "Models" to "النماذج",
    "Computers" to "أجهزة الحاسوب",
    "Design Studio" to "استوديو التصميم",
    "Admin & Billing" to "الإدارة والفوترة",
    "Library" to "المكتبة",
    "Scheduled" to "المجدولة",
    "Workspace Hub" to "مساحة العمل",
    "Task Templates" to "قوالب المهام",
    "Delete this task?" to "هل تريد حذف هذه المهمة؟",
    "Ethos computer" to "حاسوب Ethos",
    "Execution details appear here while Ethos is working." to "ستظهر تفاصيل التنفيذ هنا أثناء عمل Ethos.",
    "Execution steps" to "خطوات التنفيذ",
    "Files created by Ethos appear here." to "ستظهر هنا الملفات التي ينشئها Ethos.",
    "Interrupt & steer" to "إيقاف وتوجيه",
    "No project" to "بلا مشروع",
    "No projects yet" to "لا توجد مشاريع بعد",
    "Queue after task" to "إرسال بعد انتهاء المهمة",
    "Queued" to "في قائمة الانتظار",
    "Rate this task" to "قيّم هذه المهمة",
    "Regenerate response" to "إعادة إنشاء الرد",
    "Search tasks or projects..." to "البحث عن المهام أو المشاريع...",
    "Share & Collaborate" to "المشاركة والتعاون",
    "Stopped" to "تم الإيقاف",
    "Task Options" to "خيارات المهمة",
    "The task will be removed from your history." to "ستُزال المهمة من السجل.",
    "What can I do for you?" to "ماذا يمكنني أن أفعل لك؟",
    "Listen to response" to "الاستماع إلى الرد",
    "Copy response" to "نسخ الرد",
    "Working..." to "جارٍ العمل...",
    "Waiting for the next execution update…" to "بانتظار تحديث التنفيذ التالي…",
    "Your voice dictionary is empty." to "قاموسك الصوتي فارغ.",
    "Account" to "الحساب",
    "Activity & Alerts" to "النشاط والتنبيهات",
    "Add connector" to "إضافة موصل",
    "Add Knowledge" to "إضافة معرفة",
    "Add now" to "إضافة الآن",
    "Add term" to "إضافة مصطلح",
    "Add workflow email" to "إضافة بريد لسير العمل",
    "Add allowed sender" to "إضافة مرسل مسموح",
    "Appearance" to "المظهر",
    "Approved senders" to "المرسلون المعتمدون",
    "Apply" to "تطبيق",
    "Apply relevant knowledge in your tasks." to "تطبيق المعرفة المناسبة على مهامك.",
    "Arabic" to "العربية",
    "Arguments" to "الوسائط",
    "Back" to "رجوع",
    "Back to profile" to "العودة إلى الملف الشخصي",
    "Change Password" to "تغيير كلمة المرور",
    "Change profile color" to "تغيير لون الملف الشخصي",
    "Clear all cookies" to "مسح جميع ملفات تعريف الارتباط",
    "Clear cache" to "مسح ذاكرة التخزين المؤقت",
    "Cached data helps speed things up. Clearing it may cause content to reload." to "تساعد البيانات المخزنة على تسريع العمل. قد يؤدي مسحها إلى إعادة تحميل المحتوى.",
    "Cloud Browser" to "المتصفح السحابي",
    "Completed" to "مكتمل",
    "Connectors" to "الموصلات",
    "Custom provider" to "مزود مخصص",
    "Create project" to "إنشاء مشروع",
    "Create Skill" to "إنشاء مهارة",
    "Dark mode" to "الوضع الداكن",
    "Data controls" to "عناصر التحكم بالبيانات",
    "Delete" to "حذف",
    "Enabled" to "مفعّلة",
    "Paused" to "متوقفة مؤقتًا",
    "Enable" to "تفعيل",
    "Pause" to "إيقاف مؤقت",
    "Edit" to "تعديل",
    "Next" to "التالي",
    "Daily" to "يوميًا",
    "Weekly" to "أسبوعيًا",
    "Hourly" to "كل ساعة",
    "Delete Account" to "حذف الحساب",
    "Done" to "تم",
    "Email" to "البريد الإلكتروني",
    "Email Ethos to create a task. CC others to collaborate." to "أرسل بريدًا إلى Ethos لإنشاء مهمة، وأضف الآخرين للمشاركة.",
    "English" to "الإنجليزية",
    "Evaluation & Training Data" to "بيانات التقييم والتدريب",
    "Failed" to "فشل",
    "Follow system" to "اتباع إعداد النظام",
    "Get help" to "المساعدة",
    "External messaging connections require service credentials." to "تتطلب اتصالات المراسلة الخارجية بيانات اعتماد الخدمة.",
    "Ethos Agent Help" to "مساعدة وكيل Ethos",
    "The Android client connects to your local or remote Ethos server. Use the server address configured during setup." to "يتصل تطبيق Android بخادم Ethos المحلي أو البعيد. استخدم عنوان الخادم الذي أعددته عند التهيئة.",
    "Integrations" to "التكاملات",
    "No emails received yet" to "لم تصل رسائل بريد بعد",
    "No evaluation data available" to "لا تتوفر بيانات تقييم",
    "No workflow aliases" to "لا توجد عناوين بديلة لسير العمل",
    "Knowledge" to "المعرفة",
    "Language" to "اللغة",
    "Light mode" to "الوضع الفاتح",
    "Live Telemetry Usage" to "استخدام القياس المباشر",
    "Log out" to "تسجيل الخروج",
    "Mail Ethos" to "بريد Ethos",
    "My computer" to "جهازي",
    "Name" to "الاسم",
    "No files yet" to "لا توجد ملفات بعد",
    "No items" to "لا توجد عناصر",
    "No knowledge yet" to "لا توجد معرفة محفوظة بعد",
    "No scheduled tasks yet" to "لا توجد مهام مجدولة بعد",
    "Open" to "فتح",
    "Open website" to "فتح الموقع",
    "Personal" to "شخصي",
    "Phone" to "الهاتف",
    "Persist login" to "الاحتفاظ بتسجيل الدخول",
    "Preview stopped" to "تم إيقاف المعاينة",
    "Profile color" to "لون الملف الشخصي",
    "Projects" to "المشاريع",
    "Rate this app" to "قيّم التطبيق",
    "Repeat" to "التكرار",
    "Result" to "النتيجة",
    "Save" to "حفظ",
    "Saved browser cookies: " to "ملفات تعريف الارتباط المحفوظة: ",
    "Scheduled tasks" to "المهام المجدولة",
    "Search tasks" to "البحث عن المهام",
    "Selected" to "محدد",
    "Send a message to Ethos..." to "أرسل رسالة إلى Ethos...",
    "Settings" to "الإعدادات",
    "Sign-in & security" to "تسجيل الدخول والأمان",
    "Skills" to "المهارات",
    "Stop preview" to "إيقاف المعاينة",
    "Switch Model" to "تغيير النموذج",
    "Task options" to "خيارات المهمة",
    "Tokens Used" to "الرموز المستخدمة",
    "Usage & Cost" to "الاستخدام والتكلفة",
    "User ID" to "معرّف المستخدم",
    "Version" to "الإصدار",
    "New scheduled task" to "مهمة مجدولة جديدة",
    "Ethos's email" to "بريد Ethos الإلكتروني",
    "Workflow email" to "بريد سير العمل",
    "Ready-to-use skills for workflows" to "مهارات جاهزة لسير العمل",
    "Names or terms often misheard" to "أسماء أو مصطلحات يُساء التعرّف عليها غالبًا",
    "No skills available" to "لا توجد مهارات متاحة",
    "Connect to your workspace" to "الاتصال بمساحة العمل",
    "Choose how Ethos Agent reaches the agent server." to "اختر طريقة اتصال وكيل Ethos بالخادم.",
    "Remote server" to "خادم بعيد",
    "Connect to a running Ethos server via HTTPS" to "الاتصال بخادم Ethos يعمل عبر HTTPS",
    "Local on this device" to "محلي على هذا الجهاز",
    "Sign in to your workspace" to "تسجيل الدخول إلى مساحة العمل",
    "Create Account" to "إنشاء حساب",
    "Sign In" to "تسجيل الدخول",
    "First setup downloads Ubuntu and Python, then uses about 160 MB of storage. Internet is needed." to "ينزّل الإعداد الأول Ubuntu وPython ويستخدم نحو 160 ميغابايت من التخزين. يلزم اتصال بالإنترنت.",
    "Local server is running. Connecting to it…" to "الخادم المحلي يعمل. جارٍ الاتصال به…",
    "Message Ethos..." to "أرسل رسالة إلى Ethos...",
    "Profile & Settings" to "الملف الشخصي والإعدادات",
    "There are no projects yet." to "لا توجد مشاريع بعد.",
    "Open live execution preview  ↗" to "فتح معاينة التنفيذ المباشر  ↗",
    "Preview  ↗" to "معاينة  ↗",
    "Use knowledge" to "استخدام المعرفة",
    "Select a model" to "اختر نموذجًا",
    "Website preview" to "معاينة الموقع",
    "Voice input dictionary" to "قاموس الإدخال الصوتي",
    "Wallet" to "المحفظة",
    "Working" to "جارٍ العمل",
    "Thinking" to "جارٍ التفكير",
    "English · Arabic" to "الإنجليزية · العربية",
    "Add knowledge" to "إضافة معرفة",
    "Add facts, preferences or instructions so Ethos can use them in every task." to "أضف حقائق أو تفضيلات أو تعليمات ليستخدمها Ethos في كل مهمة.",
    "Allow external actions without asking first." to "السماح بتنفيذ الإجراءات الخارجية دون طلب التأكيد أولًا.",
    "Apply relevant knowledge in your tasks. When this is off, Ethos will not read or use any knowledge." to "طبّق المعرفة ذات الصلة في مهامك. عند الإيقاف لن يقرأ Ethos أو يستخدم أي معرفة.",
    "Create a task to let Ethos work for you automatically." to "أنشئ مهمة ليعمل Ethos نيابةً عنك تلقائيًا.",
    "Day" to "اليوم",
    "Error" to "خطأ",
    "Ethos runs the prompt automatically. Each result opens as a conversation." to "يشغّل Ethos التوجيه تلقائيًا، وتُفتح كل نتيجة كمحادثة مستقلة.",
    "Every" to "كل",
    "hour" to "ساعة",
    "hours" to "ساعات",
    "minutes" to "دقيقة",
    "Knowledge entries" to "عناصر المعرفة",
    "entry" to "عنصر",
    "entries" to "عناصر",
    "Last run" to "آخر تشغيل",
    "Never ends" to "بلا نهاية",
    "Pause automatically after the first successful run when off." to "يتوقف تلقائيًا بعد أول تشغيل ناجح عند الإيقاف.",
    "Pending" to "قيد الانتظار",
    "Phone control uses the configured server bridge." to "يعتمد التحكم بالهاتف على جسر الخادم المُعدّ.",
    "Running" to "قيد التشغيل",
    "Skip confirmations" to "تخطي التأكيدات",
    "Success" to "نجاح",
    "enabled" to "مفعّلة",
    "task" to "مهمة",
    "tasks" to "مهام",
    "Could not delete task" to "تعذر حذف المهمة",
    "Could not run task" to "تعذر تشغيل المهمة",
    "Could not schedule task" to "تعذر جدولة المهمة",
    "Could not search knowledge" to "تعذر البحث في المعرفة",
    "Could not update task" to "تعذر تحديث المهمة",
    "Knowledge added" to "تمت إضافة المعرفة",
    "Knowledge deleted" to "تم حذف المعرفة",
    "Knowledge updated" to "تم تحديث المعرفة",
    "Please enter a prompt" to "يرجى إدخال وصف للمهمة",
    "Scheduled task deleted" to "تم حذف المهمة المجدولة",
    "Scheduled task enabled" to "تم تفعيل المهمة المجدولة",
    "Scheduled task paused" to "تم إيقاف المهمة المجدولة مؤقتًا",
    "Scheduled task saved" to "تم حفظ المهمة المجدولة",
    "Scheduled task started" to "تم بدء تشغيل المهمة المجدولة",
    "Scheduled task updated" to "تم تحديث المهمة المجدولة",
    "Edit scheduled task" to "تعديل مهمة مجدولة",
    "Run now" to "تشغيل الآن",
    "Refresh" to "تحديث",
    "Scheduled task" to "مهمة مجدولة",
    "Invalid time (use HH:MM)" to "وقت غير صالح (استخدم HH:MM)",
    "Delete scheduled task?" to "حذف المهمة المجدولة؟",
    "This scheduled task will be removed permanently." to "ستُحذف هذه المهمة المجدولة نهائيًا.",
    "Delete knowledge?" to "حذف المعرفة؟",
    "This knowledge entry will no longer be used in your tasks." to "لن يُستخدم عنصر المعرفة هذا في مهامك بعد الآن.",
    "Send Test Email Task" to "إرسال مهمة بريد تجريبية",
    "Monday" to "الاثنين",
    "Tuesday" to "الثلاثاء",
    "Wednesday" to "الأربعاء",
    "Thursday" to "الخميس",
    "Friday" to "الجمعة",
    "Saturday" to "السبت",
    "Sunday" to "الأحد",
    "Mon" to "إثن",
    "Tue" to "ثلا",
    "Wed" to "أرب",
    "Thu" to "خمي",
    "Fri" to "جمع",
    "Sat" to "سبت",
    "Sun" to "أحد",
    "Try again" to "إعادة المحاولة",
    "Settings saved on this device" to "تم حفظ الإعدادات على هذا الجهاز",
)

@androidx.compose.runtime.Composable
fun ethosUiText(value: String): String {
    val language = LocalEthosLanguage.current
    val arabic = language == "العربية" || language == "Arabic" || language == "ar"
    if (!arabic) return value
    return value.split('\n').joinToString("\n") { line ->
        if (line.startsWith("+ ")) "+ " + (arabicUiStrings[line.drop(2)] ?: line.drop(2))
        else arabicUiStrings[line] ?: line
    }
}

@Composable
fun EthosTheme(
    appearance: String,
    language: String,
    content: @Composable () -> Unit,
) {
    val systemDark = isSystemInDarkTheme()
    val dark = resolveEthosDark(appearance, systemDark)
    val colors = if (dark) EthosDarkColors else EthosLightColors
    val rtl = language == "العربية" || language == "Arabic" || language == "ar"

    val materialColors = if (dark) {
        darkColorScheme(
            primary = colors.darkButton,
            onPrimary = colors.darkButtonText,
            background = colors.bg,
            onBackground = colors.text,
            surface = colors.surface,
            onSurface = colors.text,
            outline = colors.border,
            error = colors.danger,
        )
    } else {
        lightColorScheme(
            primary = colors.darkButton,
            onPrimary = colors.darkButtonText,
            background = colors.bg,
            onBackground = colors.text,
            surface = colors.surface,
            onSurface = colors.text,
            outline = colors.border,
            error = colors.danger,
        )
    }

    val typography = Typography(
        bodyLarge = TextStyle(
            fontFamily = FontFamily.Default,
            fontWeight = FontWeight.Normal,
            fontSize = 15.sp,
            lineHeight = 24.sp,
        ),
        bodyMedium = TextStyle(
            fontFamily = FontFamily.Default,
            fontWeight = FontWeight.Normal,
            fontSize = 14.sp,
            lineHeight = 21.sp,
        ),
        titleLarge = TextStyle(
            fontFamily = FontFamily.Default,
            fontWeight = FontWeight.Bold,
            fontSize = 20.sp,
            lineHeight = 26.sp,
        ),
    )

    val direction = if (rtl) LayoutDirection.Rtl else LayoutDirection.Ltr
    // Custom ripple color avoids bright Material default ripples flashing over
    // dark surfaces and keeps pressed states subtle in both appearances.
    val indication = ripple(
        color = if (dark) colors.text.copy(alpha = 0.10f) else colors.darkButton.copy(alpha = 0.10f),
    )
    CompositionLocalProvider(
        LocalEthosColors provides colors,
        LocalEthosLanguage provides language,
        LocalLayoutDirection provides direction,
    ) {
        MaterialTheme(
            colorScheme = materialColors,
            typography = typography,
        ) {
            CompositionLocalProvider(LocalIndication provides indication) {
                content()
            }
        }
    }
}
