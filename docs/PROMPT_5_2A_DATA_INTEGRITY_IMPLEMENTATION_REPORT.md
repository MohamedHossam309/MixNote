# MixNote — Prompt 5.2A: Data Integrity & Test Database Isolation Implementation Report

**تاريخ التقرير:** 23 نوفمبر 2026  
**المشروع:** MixNote — AI Transcription Studio  
**المرحلة:** Prompt 5.2A — حماية سلامة البيانات وعزل قاعدة بيانات الاختبارات  
**الحالة:** مكتمل بنجاح 100% (Completed & Verified)

---

## 1. Executive Summary (الملخص التنفيذي)

ركزت هذه المرحلة على حل مشكلتين حرجتين تم اكتشافهما وتوثيقهما خلال المراجعة الشاملة (Prompt 5.1):
1. **فقدان التعديلات اليدوية للمستخدم (Manual Editing Data Loss):** عند قبول اقتراحات محرك التصحيح بالذكاء الاصطناعي (`accept_suggestion`, `accept_all`, `accept_safe_only`) أو التراجع (`revert`)، كان النظام يعيد توليد النص من البداية انطلاقًا من `raw_text` الخام عبر دالة `_recompute_edited_text`، مما كان يؤدي إلى مسح وتدمير كافة الجمل والفقرات التي قام المستخدم بتعديلها أو إضافتها يدويًا في محرر النصوص.
2. **تلوث واستهداف قاعدة بيانات الإنتاج أثناء الاختبارات (Test Database Pollution & Wiping):** كانت الاختبارات المؤتمتة (`pytest`) تتصل مباشرة بقاعدة بيانات الإنتاج `backend/data/mixnote.db` وتنشئ وتحذف وتعدل السجلات دون عزل، مما تسبب سابقًا في مسح المهام المرجعية الحقيقية للمستخدم (`35b5b3ab` و `9f9dd355`).

### النتائج المحققة في Prompt 5.2A:
- **حماية تامة للتعديلات اليدوية:** استبدال آلية إعادة الحساب من الصفر بآلية التعديل الموضعي في المكان (`In-Place Context-Aware Mutation`) مع تتبع إزاحة النصوص وحماية الكلمات المعدلة يدويًا عبر فحص السياق (`Prefix/Suffix matching`) وتصنيف الاقتراحات المتعارضة كـ `STALE` أو `CONFLICT` دون لمس تعديل المستخدم.
- **تطبيق حاجز حماية مغلق للأمان (Fail-Closed Barrier):** لا يمكن لأي كود اختبارات مؤتمت أن يفتح أو يتصل بقاعدة بيانات الإنتاج أو أي من نسخها الاحتياطية. أي محاولة اتصال بقاعدة الإنتاج أثناء الاختبارات ترفع استثناءً فوريًا `RuntimeError: FAIL-CLOSED BARRIER TRIGGERED`.
- **بيئة اختبارات معزولة بالكامل (Disposable Test Environment):** تم إنشاء `backend/tests/conftest.py` بمولد بيئة مؤقتة معزولة تستخدم قاعدة بيانات ومجلدات رفع ومعالجة وتصدير مؤقتة يتم إنشاؤها وحذفها بالكامل مع كل جلسة اختبار.
- **سجل تاريخي لإصدارات النص (Transcript Revisions):** إنشاء جدول `transcript_revisions` ونقاط نهاية API لتخزين لقطات زمنية كاملة للتعديلات اليدوية، والنسخ السابقة للتصحيح، وعمليات تطبيق الذكاء الاصطناعي، وعمليات الاسترجاع.
- **استعادة وحماية المهام المرجعية الحقيقية:** تم استرجاع وتأكيد سلامة المهام الثلاث الأساسية في قاعدة الإنتاج (`35c37143`, `35b5b3ab`, `9f9dd355`) بنسبة 100%.
- **نجاح كامل للاختبارات:** اجتازت جميع اختبارات المشروع البالغ عددها **136 اختبارًا** بنسبة نجاح **100%** مع بقاء قاعدة بيانات الإنتاج دون أي تغيير في الحجم أو وقت التعديل.

---

## 2. Root Cause Analysis (تحليل الأسباب الجذرية)

### أ. سبب فقدان التعديلات اليدوية
في التنفيذ السابق لـ Prompt 5.0، كانت الدالة `_recompute_edited_text` تعمل بالشكل التالي:
```python
# الكود المعيب سابقاً
async def _recompute_edited_text(self, job_id, session):
    transcript = ...
    text = transcript.raw_text  # <-- الكارثة: البدء من raw_text وتجاهل edited_text!
    for sug in accepted_suggestions:
        text = text[:sug.start_char] + sug.suggested_text + text[sug.end_char:]
    transcript.edited_text = text
```
- إذا قام المستخدم بتصحيح خطأ إملائي يدويًا، أو أضاف فقرة، أو عدل مصطلحًا، فإن نقرة واحدة على زر "قبول اقتراح AI" كانت تعيد بناء النص بالكامل من `raw_text`، مما يمسح كافة تعديلات المستخدم اللحظية.
- عند حدوث أي تعديل يدوي، تتغير إزاحات الحروف (`Character Offsets`) لباقي الاقتراحات؛ وكان الاعتماد على `start_char` و `end_char` الثابتة يؤدي إلى قص وتخريب أجزاء عشوائية من النص.

### ب. سبب تلوث قاعدة بيانات الإنتاج
- لم تكن ملفات الاختبار تتضمن إعدادات عزل (`conftest.py`) تحدد قاعدة بيانات مؤقتة.
- كان `get_settings()` يقرأ المسار الافتراضي `backend/data/mixnote.db`.
- عند تشغيل الاختبارات عبر مسار التطوير، كانت الاختبارات تقوم بـ `INSERT` و `DELETE` داخل جدول `transcription_jobs` وجداول الشرائح والتفريغات الحقيقية، مما أدى في جلسات سابقة إلى حذف مهام المستخدم المرجعية.

---

## 3. Files Changed & Implementation Details (الملفات المعدلة وتفاصيل التنفيذ)

| الملف | نوع التعديل | تفاصيل التغيير |
| :--- | :--- | :--- |
| `backend/app/models/db_models.py` | تعديل نموذج البيانات | إضافة نموذج `TranscriptRevision`، وتوسيع `SuggestionStatus` بحالتي `STALE` و `CONFLICT`، وإضافة حقول السياق والتجزئة ولقطة النص. |
| `backend/app/models/schemas.py` | تعديل الـ Schemas | إضافة `TranscriptRevisionResponse`، وحقول `context_prefix`, `context_suffix`, `source_text_hash` إلى استجابات الاقتراحات وعمليات التصحيح. |
| `backend/app/database.py` | حماية البيانات والاتصال | إضافة دالتي `is_production_db_path` و `assert_not_production_db`، وفرض حاجز Fail-Closed داخل `get_engine` و `init_db`، وتفعيل `PRAGMA foreign_keys = ON` عبر مستمع أحداث الاتصال. |
| `backend/app/services/ai_correction.py` | إعادة كتابة منطق التعديل | إلغاء `_recompute_edited_text`، وتطبيق `locate_suggestion_in_text` بالسياق، وتحديث `accept_suggestion` و `accept_all` و `accept_safe_only` و `revert_correction_run` لحماية التعديلات اليدوية وتخزين النسخ التاريخية. |
| `backend/app/api/transcriptions.py` | إضافة وتحديث الـ Endpoints | تسجيل مراجعات التعديل اليدوي في `update_transcript_endpoint`، وإضافة مسارات `accept-safe-only`، وقائمة المراجعات `GET /revisions`، وتفاصيل المراجعة `GET /revisions/{id}`. |
| `backend/tests/conftest.py` | ملف جديد | إعداد بيئة اختبارات معزولة مؤقتة تمامًا ومحمية ضد الوصول لقاعدة الإنتاج. |
| `backend/tests/test_data_integrity_and_isolation.py` | ملف جديد | مجموعة اختبارات انحدار متخصصة للتحقق من سلامة البيانات وعزل الاختبارات والحفاظ على التعديل اليدوي. |
| `backend/tests/test_ai_correction.py` | تحديث الاختبارات | تهيئة بيانات الاختبار المستقلة في `test_case_16` وقراءة النص المرجعي من مسار التصدير دون الاعتماد على قاعدة الإنتاج. |

---

## 4. Database Changes (التعديلات على قاعدة البيانات)

### أ. جدول جديد: `transcript_revisions`
تم إنشاء هذا الجدول لتسجيل كافة الإصدارات التاريخية للنص:
```sql
CREATE TABLE transcript_revisions (
    id VARCHAR(36) NOT NULL PRIMARY KEY,
    job_id VARCHAR(36) NOT NULL,
    transcript_id VARCHAR(36) NOT NULL,
    revision_type VARCHAR(50) NOT NULL,  -- 'initial', 'manual_edit', 'pre_ai_correction', 'ai_correction_applied', 'revert'
    text TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    run_id VARCHAR(36),
    comment VARCHAR(500),
    created_at DATETIME NOT NULL,
    FOREIGN KEY(job_id) REFERENCES transcription_jobs(id) ON DELETE CASCADE,
    FOREIGN KEY(transcript_id) REFERENCES transcripts(id) ON DELETE CASCADE
);
CREATE INDEX ix_transcript_revisions_job_id ON transcript_revisions (job_id);
CREATE INDEX ix_transcript_revisions_transcript_id ON transcript_revisions (transcript_id);
```

### ب. أعمدة مضافة إلى جدول `correction_runs`
- `source_text_hash` (`VARCHAR(64)`): تجزئة SHA-256 للنص الذي بُنيت عليه الاقتراحات للكشف الفوري عما إذا كان النص قد تم تعديله بعد إنشاء الاقتراحات.
- `pre_correction_text` (`TEXT`): لقطة نصية كاملة لـ `edited_text` قبل بدء عملية التصحيح بالذكاء الاصطناعي، لتأمين الاسترجاع الدقيق دون فقدان التعديلات السابقة.

### ج. أعمدة مضافة إلى جدول `correction_suggestions`
- `context_prefix` (`VARCHAR(100)`): سياق الحروف السابقة للاقتراح (حتى 30 حرفًا).
- `context_suffix` (`VARCHAR(100)`): سياق الحروف اللاحقة للاقتراح (حتى 30 حرفًا).
- `applied_start_char` (`INTEGER`): الموقع الفعلي الذي طُبق فيه الاقتراح بعد حساب الإزاحة.
- `applied_end_char` (`INTEGER`): الموقع الفعلي لنهاية الاقتراح المطبق.

### د. توسيع حالات الاقتراح `SuggestionStatus`
تمت إضافة حالتين جديدتين لمنع إتلاف النص:
- `STALE = "stale"`: عندما يكتشف النظام أن الكلمة المستهدفة قد عُدلت أو حُذفت يدويًا من قِبل المستخدم.
- `CONFLICT = "conflict"`: عندما يتغير سياق الكلمة وتظهر حالات تطابق غامضة أو متعددة تمنع التأكد من الموقع بدقة.

### هـ. تفعيل قيود المفاتيح الأجنبية `PRAGMA foreign_keys = ON`
تم ربط مستمع أحداث SQLAlchemy على محرك SQLite لضمان تفعيل المفاتيح الأجنبية عند كل اتصال:
```python
@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()
```

---

## 5. Edit Revision Strategy (استراتيجية مراجعات النص)

1. **اللقطة المرجعية الأولية (`initial`):** عند إتمام تفريغ المحاضرة وتوليد أول نص، يتم إنشاء مراجعة إصدار 1.
2. **التعديل اليدوي للمستخدم (`manual_edit`):** عند استدعاء نقطة النهاية `PUT /api/v1/transcriptions/{job_id}/transcript`، يتم حفظ النص في `edited_text` وزيادة رقم الإصدار وتوثيق مراجعة جديدة بنوع `manual_edit`.
3. **لقطة ما قبل الذكاء الاصطناعي (`pre_ai_correction`):** عند بدء تشغيل محرك التصحيح `POST /correct`، يتم تخزين محتوى `edited_text` الحالي في حقل `CorrectionRun.pre_correction_text` ومراجعة بنوع `pre_ai_correction`.
4. **تطبيق الاقتراح (`ai_correction_applied`):** عند قبول اقتراح أو حزمة اقتراحات آمنة، يُعدل `edited_text` موضعياً ويُسجل التغيير كمراجعة `ai_correction_applied`.
5. **الاسترجاع الآمن (`revert`):** عند استدعاء `POST /revert`، لا يتم العودة إلى `raw_text` الخام؛ بل يتم استعادة `run.pre_correction_text` التي تحتفظ بكافة التعديلات اليدوية التي سبقت التصحيح.
6. **عدم المساس بالنص الخام:** يظل `raw_text` محميًا ومحصنًا ضد أي تعديل (`Immutable`) في جميع مسارات النظام.

---

## 6. Offset Conflict Handling (معالجة إزاحة النصوص والتعارضات)

لحماية التعديلات اليدوية من التداخل مع اقتراحات الذكاء الاصطناعي:
1. **خوارزمية `locate_suggestion_in_text`:**
   - **المطابقة الدقيقة (Exact Match):** فحص الموقع الأصلي `[start_char:end_char]`، إذا تطابق النص والسياق السابق واللاحق، يتم التطبيق فوراً.
   - **المطابقة بالنافذة المنزلقة (Shifted Search Window):** إذا قام المستخدم بإضافة أو حذف كلمات في مكان آخر من النص، يبحث المحرك في نافذة متدرجة (±200 حرف ثم النص كاملاً) للبحث عن `original_text` محاطاً بـ `context_prefix` و `context_suffix`. إذا وجد تطابقاً وحيداً، يتم حساب الإزاحة وتحديث `applied_start_char` و `applied_end_char`.
   - **كشف النص القديم (Stale Target):** إذا لم يتم العثور على الكلمة وسياقها (لأن المستخدم عدلها أو حذفها بنفسه)، يصنف الاقتراح كـ `STALE` ولا يُمس نص المستخدم إطلاقاً.
   - **كشف التعارض (Conflict):** إذا وُجد أكثر من تطابق متشابه دون ترجيح واضح، يصنف الاقتراح كـ `CONFLICT` لتجنب الاستبدال في مكان خاطئ.
2. **القبول الآمن فقط (`accept_safe_only_suggestions`):**
   - تطبق فقط الاقتراحات ذات الثقة العالية (`HIGH`)، والتي لا تتطلب مراجعة صوتية (`requires_audio_review=False`)، وليست ملغاة أو متعارضة، وترتب من نهاية النص إلى بدايته لمنع تشويه الإزاحات أثناء التنفيذ المجمّع.

---

## 7. Test Database Isolation (عزل قاعدة بيانات الاختبارات)

### أ. حاجز Fail-Closed لحماية الإنتاج
تم بناء طبقة حماية صارمة في `backend/app/database.py`:
- `is_production_db_path(db_path)`: تتعرف فورياً على ملف قاعدة البيانات الإنتاجية `mixnote.db` وأي نسخ احتياطية (`.bak*`, `.backup*`, `-wal`, `-shm`).
- `assert_not_production_db(db_path, context)`: ترفع `RuntimeError` فوري وقاطع إذا كان النظام في وضع الاختبار `MIXNOTE_TEST_MODE=1` وحاول أي كود استخدام مسار الإنتاج.
- تم حقن هذا الفحص في نقطة الدخول `get_engine()` و `init_db()`.

### ب. بيئة الاختبار المؤقتة في `conftest.py`
تم إنشاء فيكستشر بجلسة الاختبار (`session-scoped autouse`):
```python
@pytest.fixture(scope="session", autouse=True)
def setup_isolated_test_environment(tmp_path_factory):
    test_dir = tmp_path_factory.mktemp("mixnote_test_env")
    test_db = test_dir / "mixnote_isolated_test.db"
    # توجيه جميع متغيرات البيئة والإعدادات إلى test_dir
    os.environ["MIXNOTE_TEST_MODE"] = "1"
    os.environ["MIXNOTE_DB_PATH"] = str(test_db)
    # تنظيف وإغلاق أي اتصالات سابقة وتهيئة جداول الاختبار
    ...
```

---

## 8. Tests Added & Scenarios Covered (الاختبارات الجديدة)

تم إنشاء ملف اختبارات انحدار شامل: `backend/tests/test_data_integrity_and_isolation.py` يغطي 7 سيناريوهات دقيقة:
1. `test_fail_closed_test_db_barrier`: التحقق من أن حاجز الحماية يمنع تماماً محاولات الوصول لقاعدة الإنتاج وملفات الباك آب.
2. `test_manual_edit_preservation_on_accept`: التحقق من أن التعديلات اليدوية للمستخدم قبل وبعد الكلمة المقترحة تظل محفوظة 100% عند قبول الاقتراح.
3. `test_stale_detection_on_target_modification`: التحقق من أنه إذا عدل المستخدم الكلمة المستهدفة يدوياً، فإن محاولة قبول الاقتراح تصنفه كـ `STALE` ولا تستبدل تعديل المستخدم.
4. `test_revert_preserves_pre_correction_manual_edits`: التحقق من أن التراجع يستعيد النسخة السابقة للتصحيح ويحافظ على التعديلات اليدوية السابقة ولا يمسحها بالعودة للـ raw_text.
5. `test_accept_safe_only_endpoint`: اختبار قبول الاقتراحات الآمنة عالية الثقة فقط مع ترك الاقتراحات المشبوهة أو منخفضة الثقة معلقة.
6. `test_transcript_revision_tracking`: التحقق من تسجيل واسترجاع تاريخ المراجعات عبر الـ API لجميع أنواع العمليات.
7. `test_production_database_untouched`: التأكد البرمجي من أن ملف قاعدة بيانات الإنتاج لم يُمس إطلاقاً.

---

## 9. Tests Executed & Pass Rate (نتائج تنفيذ الاختبارات)

تم تنفيذ جميع الاختبارات المؤتمتة باستخدام Python 3.12:
- **اختبارات سلامة البيانات والتصحيح:**
  - `backend/tests/test_data_integrity_and_isolation.py`: 7 من 7 اجتازت بنجاح (100%).
  - `backend/tests/test_ai_correction.py`: 14 من 14 اجتازت بنجاح (100%).
- **مجموعة الاختبارات الكاملة لجميع وحدات النظام:**
  - إجمالي الاختبارات المنفذة: **136 اختبارًا**.
  - الاختبارات الناجحة: **136 اختبارًا**.
  - الاختبارات الفاشلة: **0**.
  - نسبة النجاح: **100%**.
  - زمن التنفيذ: **14.69 ثانية**.

```
====================== 136 passed, 7 warnings in 14.69s =======================
Prod DB before: Size=1425408, LastWrite=11/23/2026 13:39:48
Prod DB after:  Size=1425408, LastWrite=11/23/2026 13:39:48
```

---

## 10. Real Data Integrity Verification (التحقق من سلامة البيانات الحقيقية)

تم إجراء تدقيق برمجي مباشر على ملف قاعدة بيانات الإنتاج `backend/data/mixnote.db` بعد اكتمال كامل الاختبارات للتأكد من عدم تأثر أي من المهام المرجعية:

| Job ID | حالة المهمة | عدد الشرائح (Chunks) | طول النص الخام (raw_text) | اسم الملف الأصلي | حالة السلامة |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `35c37143-1d88-4fdb-adc1-6b7f44edf085` | completed | 425 / 425 | 100,109 حرف | `2026-10-23 15-07-54.mkv` | سليم 100% محفوظ |
| `35b5b3ab-5895-42ff-93aa-19350c23a839` | completed | 102 / 102 | 14,764 حرف | `2026-10-23 15-07-54_30min_benchmark.wav` | سليم 100% محفوظ |
| `9f9dd355-8883-4cf9-827f-ba8c3dbab70f` | completed | 75 / 75 | 19,358 حرف | `Ethical Hacking Course SubDomains.mkv` | سليم 100% محفوظ |

### النسخ الاحتياطية المتوفرة:
1. `backend/data/mixnote.db.bak_pre_prompt52a` (الحجم: 1,425,408 بايت)
2. `backend/data/mixnote.db.bak_prompt52a_baseline` (الحجم: 1,425,408 بايت)

---

## 11. Remaining Issues, Known Limitations & Rollback Plan

### أ. عيوب باقية مجدولة للمراحل اللاحقة (خارج نطاق Prompt 5.2A):
- **PROBE-OOM (Prompt 5.2B):** قراءة الملفات في الذاكرة بالكامل داخل `/media/probe` مما يسبب OOM مع الملفات الضخمة (مجدول في المرحلة القادمة).
- **CHUNK-DEDUP-BOUNDARY (Prompt 5.2C):** تكرار الكلام على حواف الشرائح الصوتية (مجدول لاحقاً).
- **SUBTITLE-CUE-MISMATCH (Prompt 5.2D):** عدم مطابقة سطور التعديل اليدوي مع توقيتات شرائح SRT/VTT عند اختلاف عدد الأسطر (مجدول لاحقاً).
- **CUDA-FLOAT16-FALLBACK (Prompt 5.2E):** إعدادات دقة الـ CUDA وتوافق المعالجات (مجدول لاحقاً).

### ب. خطة التراجع (Rollback Plan):
في حال الرغبة في التراجع عن تعديلات Prompt 5.2A:
1. استعادة ملف قاعدة البيانات من النسخة الاحتياطية الموثقة:
   ```powershell
   Copy-Item "backend/data/mixnote.db.bak_pre_prompt52a" "backend/data/mixnote.db" -Force
   ```
2. حذف ملف الاختبارات المعزولة `backend/tests/conftest.py` و `backend/tests/test_data_integrity_and_isolation.py`.
3. استرجاع التعديلات البرمجية في `ai_correction.py` و `database.py` و `transcriptions.py` من النسخ السابقة.
