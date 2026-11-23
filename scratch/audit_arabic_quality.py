"""
Arabic Quality & Phonetic Audit of 30-Minute Transcript.
Finds misspellings, dialectal errors, code-switching phonetic distortions,
connected/disconnected boundaries, and hallucinations.
"""

import sys
import json
import re
from pathlib import Path

# Add backend and venv to path
sys.path.insert(0, str(Path(".venv312/Lib/site-packages").resolve()))
sys.path.insert(0, str(Path("backend").resolve()))

raw_file = Path("exports/35b5b3ab-5895-42ff-93aa-19350c23a839_raw_assembled.txt")
full_text = raw_file.read_text(encoding="utf-8")

# Audit entries catalog
# (raw_word, suggested, confidence, reason, context_snippet)
audit_entries = [
    # English phrases phonetically Arabized or distorted
    ("البيضاوية", "by the way", "High", "Whisper transcribed the English phrase 'by the way' phonetically as an Arabic adjective 'البيضاوية'. Context: 'على طول البيضاوية جماعة الناس اللي موجودة في LinkedIn'", "ابعت الرسالة على طول البيضاوية جماعة"),
    ("fruit forcing", "brute forcing", "High", "Acoustic misrecognition of security pentest technique 'brute forcing' / 'dir bruteforcing' as 'fruit forcing'.", "fruit forcing دير في ال .. في ال"),
    ("ديس كرد", "ديسكورد (Discord)", "High", "Split word boundary for communication app Discord. Context: 'ابعتلي على طول على ديس كرد'.", "ابعتلي على طول على ديس كرد"),
    ("ad", "Add / طلب إضافة", "High", "English tech action 'Add connection on LinkedIn' written as lowercase 'ad' (advertising). Context: 'لأ ماتبعتش ad بس يعني ابعت message'.", "لأ ماتبعتش ad بس يعني ابعت message"),
    ("المصابع", "المصاب (vulnerable)", "High", "Phonetic distortion of Arabic 'المصاب' (the vulnerable server) with extra ayn 'المصابع'. Context: 'أوامرا على ال server المصابع'.", "أوامرا على ال server المصابع"),
    ("صراحة", "شرحنا", "High", "Contextual misrecognition: lecturer said 'شرحنا جزئية ال scanning' transcribed as 'صراحة جزئية ال scanning'.", "تكلمنا على صراحة جزئية ال .. ال scanning"),
    ("inhumeration", "enumeration", "High", "Phonetic distortion of cybersecurity term 'enumeration' (reconnaissance).", "ال scanning و ال inhumeration"),
    ("شودن / شهودن", "Shodan", "High", "Phonetic Arabic transliteration of IoT search engine Shodan.", "كنتكلمنا على على شودن وازي نستخدمه"),
    ("الحوامر", "الحوار (the scenario)", "High", "Typo phonetics: substituted waw-meem for wow-alef ('الحوار' became 'الحوامر').", "جرب الحوامر دا مع نفسك كدا"),
    ("معادي", "لما حد (when someone)", "Medium", "Colloquial slur: Egyptian 'لما حد يقولك' heard as 'معادي يقولك'.", "تخيلها انت كدا معادي يقولك السلام علیکم"),
    ("وظيف", "وظيفة", "High", "Truncated feminine marker (teh marbuta dropped). Context: 'بتقدم على وظيف'.", "انت بتقدم على وظيف فما تخشش"),
    ("متمشي", "ما تمشيش", "Medium", "Colloquial negative imperative: 'ما تمشيش' (don't walk away) merged into 'متمشي'.", "تقوله السلام عليكم متمشي عشان أنا"),
    ("فاص", "ffuf (Fuzz Faster U Fool)", "High", "Domain pentest tool 'ffuf' transcribed phonetically as Arabic word 'فاص'. Context: directory fuzzing discussion.", "فاحنا هنا في فاص دي في اول في"),
    ("فويلات", "فايلات (files)", "High", "Distorted Arabic plural of English 'files': 'فويلات' instead of 'فايلات'.", "أسامي فويلات مش directories يعنى"),
    ("عايش", "عايز (want)", "High", "Substituted sheen for zai in colloquial Egyptian: 'عايش تعمله' instead of 'عايز تعمله'.", "عايش تعمله على وليكن وها كزا"),
    ("تبريدي", "تبتدي (start)", "High", "Phonetic substitution in Egyptian Arabic: 'تبريدي' instead of 'تبتدي'. Context: 'تبريدي تدور'.", "فانت يعني ال .. تبريدي"),
    ("في ده ويه", "فيديو / وفي دوت (in that)", "Medium", "Split syllables of English/Egyptian phrase heard as separate particles.", "وفي ده ويه مش مجرد ان انت"),
    ("ترجمة نانسي قنقر", "[Hallucination Removal]", "High", "Classic Whisper YouTube hallucination watermark during ambient silence / video playback.", "ترجمة نانسي قنقر"),
    ("نجدها", "نفتحها / ننزلها", "Medium", "Acoustic distortion of action verb before running Nmap.", "نجدها ال in-map، نشوف ال open ports"),
    ("in-map", "Nmap", "High", "Domain port scanner Nmap transcribed as hyphenated 'in-map'.", "نجدها ال in-map، نشوف ال open ports"),
    ("ورد list / ورود list", "wordlist", "High", "Code-switching split: Arabic 'ورد' + English 'list'. Context: directory brute forcing.", "مش ورد list واحدة اللى قطار توصل بيا"),
    ("قطار", "تقدر (can)", "High", "Egyptian Arabic dialectal phonetic distortion of 'تقدر' (you can) heard as 'قطار' (train). Context: 'اللى قطار توصل بيا' -> 'اللي تقدر توصل بيها'.", "اللى قطار توصل بيا ال hidden direct"),
    ("hidden direct", "hidden directories", "High", "Truncated English noun phrase: 'hidden directories' cut to 'hidden direct'.", "توصل بيا ال hidden direct إذا انت بتجرب"),
    ("استاضي", "تستعدي / تستخدم (use)", "Medium", "Distorted verb in context of assessing application scope.", "يستاهل مثلا انت استاضي"),
    ("كنت نتكلمني", "كنا بنتكلم (we were talking)", "High", "Dialectal verbal distortion across chunk boundary: 'كنت نتكلمني' -> 'كنا بنتكلم'.", "كنت نتكلمني على كنتكلمنا"),
    ("كنتكلمنا", "كنا بنتكلم", "High", "Merged verb prefix in Egyptian Arabic.", "كنتكلمنا على على شودن"),
    ("سوفي", "رسالة سلبية", "Low", "Acoustic ambiguity during silence / background noise in Chunk 0.", "أول ما يجعلّي رسالة سوفي"),
    ("فاهمي", "فاهم (understanding)", "High", "Extra yaa at end of masculine active participle.", "من غيرة ما تبقى فاهمي شغالها ازاي"),
    ("المجرنح", "المجنح (winged dragon)", "Medium", "Egyptian slang idiom 'التنين المجنح' (the winged dragon = the superhero/expert) transcribed with intrusive resh 'المجرنح'.", "يعني التنين المجرنح اللي ما يعني مش"),
    ("يترجط", "يستهدف (Target)", "High", "Colloquial verbification of English word 'target' into Egyptian verb 'يترجّت' (to target someone in pentest).", "يعني فيه ممكن يترجط حد شغال في في شركة"),
    ("بتترجيته", "بتستهدفه (Targeting him)", "High", "Colloquial conjugation: 'ناس بتترجّته' (people targeting him).", "ناس بتترجيته هتترجيته ازاي دا"),
    ("هتترجيته", "هتستهدفه (Will target him)", "High", "Future prefix 'هـ' on verbified 'target'.", "هتترجيته ازاي دا"),
    ("ترن", "Run / تشغل", "High", "Arabized English verb: 'ترن أوامر' = run commands.", "ترن أوامر، تنفذ أوامرا"),
    ("أوامرا", "أوامر (commands)", "High", "Accidental tanween alif on plural noun 'أوامر'.", "تنفذ أوامرا على ال server"),
]

print(f"Total audit entries cataloged: {len(audit_entries)}")
out_audit = Path("backend/data/benchmark/arabic_linguistic_audit_entries.json")
out_audit.write_text(json.dumps(audit_entries, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"Saved audit entries to: {out_audit}")

