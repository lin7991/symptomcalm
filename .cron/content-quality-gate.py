#!/usr/bin/env python3
"""Release gate for SymptomCalm pages. Exits non-zero on blocking quality/SEO defects."""
import re, sys
import urllib.parse
from pathlib import Path
from html import unescape

ROOT = Path(__file__).resolve().parents[1]
BANNED = re.compile(r'\b(?:cure|heals?|healing|treats?|treatment for|prevents?|prevent)\b', re.I)
# Standard medical English about the body's own repair process is not a claim
# about TCM, so strip these before scanning (they caused false positives on
# acne-scars / shoulder-pain / herbal-remedies pages).
SAFE_PHRASES = re.compile(
    r'wound[- ]healing|slow(?:er|ly)? healing|heals? slowly|slow to heal|'
    r'healing (?:process|time|phases?|capacity|studies)|normally heal|'
    r'not a cure|would normally heal|slows? (?:wound )?repair|skin that heals',
    re.I)


def strip_safe(text):
    return SAFE_PHRASES.sub(' ', text)
REQUIRED_EN = ('Disclaimer', 'When to See a Doctor', 'Research', 'Practical Takeaways')
FIXES = {
    'broken internal href': '修正 href 指向现有最终页面；若页面已废弃，移除链接或改到 canonical 目标。',
    'missing canonical': '在模板 head 增加当前页面的 canonical。',
    'missing og:title': '让 og:title 与 title 完全一致。',
    'missing og:description': '补齐 og:description，并与 meta description 一致。',
    'missing og:image': '添加自有或明确授权的 og:image，并写清 alt。',
    'missing x-default': '补齐 en、zh、x-default 三组 hreflang。',
    'missing Organization': '运行 ensure-release-metadata.py 补齐 Organization。',
    'missing MedicalWebPage': '运行 ensure-release-metadata.py 补齐 MedicalWebPage。',
    'missing dateModified': '运行 ensure-release-metadata.py 补齐 dateModified。',
    'missing Chinese disclaimer': '在中文页加入统一免责声明，不得发布为医疗建议。',
}

def suggestion(message):
    for key, value in FIXES.items():
        if key in message: return value
    if 'only ' in message and 'English words' in message: return '扩充到至少 600 个英文词，或合并到更完整的同主题页面。'
    if 'missing ' in message and 'section' in message: return '补充对应安全、研究或 Practical Takeaways 段落。'
    if 'medical claim wording' in message: return '逐句改为 may support / traditionally used for，并保留就医提示。'
    return '检查该页面模板和内容后修复；不要直接绕过质量门禁。'

def strip_html(s): return re.sub(r'<script.*?</script>|<style.*?</style>|<[^>]+>', ' ', s, flags=re.I|re.S)

def main():
    errors=[]; warnings=[]; pages=0; articles=0
    files=sorted(ROOT.rglob('index.html'))
    for f in files:
        if any(x in f.parts for x in ('.git','node_modules','.cron')): continue
        text=f.read_text(encoding='utf-8',errors='replace')
        rel=f.relative_to(ROOT).as_posix()
        if re.search(r'<meta\s+http-equiv="refresh"',text,re.I): continue
        pages += 1
        # Fail on dead same-site links: they create crawl paths that surface as GSC 404s.
        for href in re.findall(r'\bhref=["\']([^"\']+)["\']', text, re.I):
            parsed=urllib.parse.urlsplit(href)
            if parsed.scheme or (parsed.netloc and parsed.netloc.lower() not in ('symptomcalm.com','www.symptomcalm.com')) or href.startswith('#'):
                continue
            path=parsed.path
            if not path: continue
            target=(ROOT / path.lstrip('/')) if path.startswith('/') else (f.parent / path)
            candidates=[target]
            if not target.suffix: candidates=[target/'index.html', Path(str(target)+'.html')]
            elif target.is_dir(): candidates=[target/'index.html']
            if not any(x.exists() and x.is_file() for x in candidates):
                errors.append(f'{rel}: broken internal href {href}')
        for marker,label in [(r'<link[^>]+rel="canonical"', 'canonical'),(r'property="og:title"','og:title'),(r'property="og:description"','og:description'),(r'property="og:image"','og:image'),(r'hreflang="x-default"','x-default'),(r'"@type": "Organization"','Organization'),(r'"@type": "MedicalWebPage"','MedicalWebPage'),(r'dateModified','dateModified')]:
            if not re.search(marker,text,re.I): errors.append(f'{rel}: missing {label}')
        # Catch malformed replacement-string escapes or orphaned metadata fragments.
        if re.search(r'\bP\d{2}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', text):
            errors.append(f'{rel}: malformed date metadata fragment (PYY-MM-DD...)')
        if re.search(r'(?m)^\s*P\d{2}-\d{2}-\d{2}T', text):
            errors.append(f'{rel}: orphaned date text outside an HTML tag')
        is_en_article = (not rel.startswith('zh/') and rel.startswith(('symptoms/','treatments/','tcm-basics/')) and len(f.relative_to(ROOT).parts) >= 4)
        if is_en_article:
            articles += 1
            body=strip_html(text)
            words=re.findall(r"\b[A-Za-z][A-Za-z'-]*\b",body)
            if len(words)<600: warnings.append(f'{rel}: only {len(words)} English words')
            section_variants = {
                'doctor': (r'when to see (a )?doctor', r'seek medical attention', r'when to seek help', r'safety'),
                'research': (r'\bresearch\b', r'evidence', r'what studies say', r'what science says'),
                'takeaways': (r'practical takeaways', r'key takeaways', r'what to remember', r'next steps', r'practical steps'),
            }
            for label, variants in section_variants.items():
                if not any(re.search(v, body, re.I) for v in variants): warnings.append(f'{rel}: missing {label} section')
            claims=[x.group(0) for x in BANNED.finditer(strip_safe(body)) if 'not' not in body[max(0,x.start()-35):x.start()].lower()]
            if len(claims)>8: warnings.append(f'{rel}: review medical claim wording ({len(claims)} hits)')
        if rel.startswith('zh/') and '/symptoms/' in rel:
            if '免责声明' not in text: errors.append(f'{rel}: missing Chinese disclaimer')
    print(f'PAGES={pages} EN_ARTICLES={articles} ERRORS={len(errors)} WARNINGS={len(warnings)}')
    for x in errors[:80]: print('ERROR',x)
    for x in warnings[:30]: print('WARN',x)
    if errors or warnings:
        print('RECOMMENDED_FIXES')
        seen=set()
        for x in errors + warnings:
            s=suggestion(x)
            if s not in seen:
                print('FIX',s); seen.add(s)
    return 1 if errors else 0

if __name__=='__main__': sys.exit(main())
