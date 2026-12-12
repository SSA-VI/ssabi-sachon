"""틀린 문제 학습: OCR이 읽은 글자와 실제(맞는) 글자가 왜 다른지 사례별로 저장·분석하고,
반복되는 오인식은 '자동 교정 규칙'으로 만들어 다음 인식부터 바로 고칩니다.

폴더 구조 (기본: 프로그램 폴더/틀린문제_학습)
  요약.txt          사람이 읽는 원인 요약 (자주 틀리는 글자, 원인별 횟수, 최근 사례)
  patterns.json     누적 통계 + 자동 교정 규칙의 근거
  cases/            사례마다 .json(읽은 글·맞는 글·원인) + .jpg(OCR이 실제로 본 이미지)
"""
import base64, difflib, json, os, re, threading, time, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIR = Path(os.getenv('SSABI_LEARN_DIR') or (ROOT / '틀린문제_학습'))
LOCK = threading.Lock()
TYPES = {
    'wrong': '보여준 답이 틀림',
    'db_miss': '족보에 있던 문제인데 OCR 글자가 달라 못 찾음',
    'user_fix': '문제 글자를 직접 고침',
    'choice_fix': '보기 글자를 직접 고침',
}
RULE_MIN = 2          # 같은 오인식이 이 횟수 이상 반복되면 자동 교정
HANGUL = re.compile('[가-힣]')
LATIN = re.compile('[A-Za-z]')
DIGIT = re.compile('[0-9]')


def _s(v, n=400):
    return unicodedata.normalize('NFC', str(v or ''))[:n]


def _squash(t):
    return re.sub(r'\s+', '', t)


def diff_pairs(ocr, truth):
    """OCR 글과 맞는 글을 글자 단위로 맞춰 다른 부분만 뽑음.
    한 글자만 다르면 앞(또는 뒤) 글자 하나를 붙여 2글자 이상으로 (짧은 규칙은 다른 단어를 망가뜨림)."""
    a, b = _squash(ocr), _squash(truth)
    out = []
    if not a or not b or a == b:
        return out
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == 'equal':
            continue
        o, t = a[i1:i2], b[j1:j2]
        if max(len(o), len(t)) == 1 or not o or not t:
            if i1 > 0 and j1 > 0 and a[i1 - 1] == b[j1 - 1]:
                o, t = a[i1 - 1] + o, b[j1 - 1] + t
            elif i2 < len(a) and j2 < len(b) and a[i2] == b[j2]:
                o, t = o + a[i2], t + b[j2]
        out.append({'op': op, 'ocr': o, 'truth': t})
    return out


def garbled(texts):
    """맞는 글을 몰라도 'OCR이 깨진 흔적'을 찾음.
    실제 사례: 'honest'→'10065(', 'M&A'→'11&&', 'A사가'→'^사가'/'ㅅ사가', '출시함'→'EAE', 'K팝스타'→'(팝스타'"""
    out = []
    for t in texts:
        t = t or ''
        for m in re.finditer(r"\S*(?:(?<![가-힣])[ㄱ-ㅎㅏ-ㅣ](?=[가-힣])|[\^|~`]|\d+[(\[&]|&&|'[^'\s]*\d[^'\s]*[(\[])\S*", t):
            out.append(m.group(0))
        if t.count('(') != t.count(')') or t.count('[') != t.count(']'):
            out.append(t[:20])
        if t.count("'") % 2:
            out.append(t[:20])
        # 한글 문장 속에 대문자 3글자 이상 덩어리가 '함/임' 같은 자리에 (예: 신제품을 EAE)
        for m in re.finditer(r'(?<=[가-힣] )[A-Z]{3,}(?=$|\s)', t):
            out.append(m.group(0))
    seen, res = set(), []
    for x in out:
        if x and x not in seen:
            seen.add(x); res.append(x)
    return res


def rebuild():
    """cases 폴더의 모든 사례를 지금 분석 기준으로 다시 분석해 patterns.json·요약.txt를 새로 만듦."""
    with LOCK:
        files = sorted((DIR / 'cases').glob('*.json')) if (DIR / 'cases').exists() else []
        pat = {'cases': 0, 'types': {}, 'reasons': {}, 'pairs': {}, 'recent': []}
        for f in files:
            try:
                case = json.loads(f.read_text(encoding='utf-8-sig'))
            except Exception:
                continue
            case['reasons'] = reasons_for(case, case.get('diffs') or [])
            f.write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding='utf-8')
            t = case.get('type', '')
            pat['cases'] += 1; pat['types'][t] = pat['types'].get(t, 0) + 1
            for x in case['reasons']:
                pat['reasons'][x] = pat['reasons'].get(x, 0) + 1
            for p in case.get('diffs') or []:
                if not p.get('ocr') or not p.get('truth') or len(p['ocr']) > 20:
                    continue
                e = pat['pairs'].setdefault(p['ocr'] + '→' + p['truth'], {'n': 0, 'trusted': 0})
                e['n'] += 1; e['trusted'] += t in ('user_fix', 'choice_fix', 'db_miss'); e['last'] = case.get('at')
            pat['recent'].append({'at': case.get('at'), 'type': t, 'file': f.stem, 'reasons': case['reasons'], 'garbled': case.get('garbled', [])})
        pat['recent'] = pat['recent'][-50:]
        DIR.mkdir(parents=True, exist_ok=True)
        (DIR / 'patterns.json').write_text(json.dumps(pat, ensure_ascii=False, indent=1), encoding='utf-8')
        _write_report(pat)
        return pat


def reasons_for(case, pairs):
    r = []
    low = [l for l in case['ocr'].get('lines', []) if isinstance(l, dict) and (l.get('c') or 0) < 70]
    if low:
        r.append(f"글자 흐림·작음 (OCR 신뢰도 70 미만 줄 {len(low)}개)")
    for p in pairs:
        o, t = p['ocr'], p['truth']
        if p['op'] == 'delete' or (not t):
            r.append('잡음 글자가 끼어듦 (캐릭터·배경·테두리를 글자로 읽음)')
        elif p['op'] == 'insert' or (not o):
            r.append('글자가 빠짐 (흐리거나 다른 색 글자)')
        elif LATIN.search(o) and HANGUL.search(t):
            r.append('한글을 영어로 잘못 읽음')
        elif DIGIT.search(o) != DIGIT.search(t):
            r.append('숫자와 글자를 혼동')
        elif HANGUL.search(o) and HANGUL.search(t):
            r.append('모양이 비슷한 한글을 혼동')
        else:
            r.append('기호·문장부호 차이')
    oq, tq = case['ocr'].get('question', ''), case['truth'].get('question', '')
    if oq and tq and oq != tq and _squash(oq) == _squash(tq):
        r.append('띄어쓰기만 다름 (영향 적음)')
    oc, tc = case['ocr'].get('choices') or [], case['truth'].get('choices') or []
    if tc and any(not x for x in oc[:4]):
        r.append('보기 줄 나누기 실패 (보기 일부를 못 읽음)')
    if case['type'] == 'wrong' and not pairs:
        src = case.get('shown', {}).get('from')
        bad = garbled([case['ocr'].get('question', '')] + list(case['ocr'].get('choices') or []))
        if bad:
            case['garbled'] = bad[:5]   # 사례 파일·요약의 최근 사례에 예시로 표시
            r.append('OCR이 영어·알파벳·기호를 깨뜨려 읽음 → ' + ('GPT가 깨진 문제를 보고 틀림' if src == 'gpt' else '깨진 글자로 족보를 잘못 찾음'))
        else:
            r.append('OCR은 정상으로 보임 · ' + ('GPT가 틀린 답을 고름' if src == 'gpt' else '족보에 저장된 답이 틀렸거나 다른 문제와 헷갈림'))
    if case['type'] == 'db_miss':
        r.append('족보 검색 실패: 저장된 문제와 OCR 글자가 달라 같은 문제로 못 알아봄')
    seen, out = set(), []
    for x in r:
        if x not in seen:
            seen.add(x); out.append(x)
    return out or ['원인 불명 (이미지를 확인하세요)']


def _load():
    try:
        pat = json.loads((DIR / 'patterns.json').read_text(encoding='utf-8'))
        if not isinstance(pat, dict):
            pat = {}
    except Exception:
        pat = {}
    pat.setdefault('cases', 0)
    for k in ('types', 'reasons', 'pairs'):
        if not isinstance(pat.get(k), dict):
            pat[k] = {}
    if not isinstance(pat.get('recent'), list):
        pat['recent'] = []
    return pat


def _rules(pat):
    out = []
    for k, v in pat.get('pairs', {}).items():
        o, t = k.split('→', 1)
        # 믿을 수 있는 출처(직접 고침·족보 원문)에서만, 2글자 이상, 반복된 것만
        if v.get('trusted', 0) >= RULE_MIN and len(o) >= 2 and t and o != t:
            out.append([o, t, v['trusted']])
    out.sort(key=lambda x: (-len(x[0]), -x[2]))
    return out[:300]


def rules():
    with LOCK:
        return _rules(_load())


def summary():
    with LOCK:
        pat = _load()
        return {'dir': str(DIR), 'cases': pat.get('cases', 0), 'rules': len(_rules(pat)), 'top': sorted(pat.get('reasons', {}).items(), key=lambda x: -x[1])[:5]}


def _write_report(pat):
    rs = _rules(pat)
    L = ['싸비삼촌 · 틀린 문제 학습 요약', f"갱신: {time.strftime('%Y-%m-%d %H:%M:%S')}", f"저장된 사례: {pat['cases']}건 (사례 폴더: cases)", '']
    L.append('[사례 종류]')
    for k, v in sorted(pat['types'].items(), key=lambda x: -x[1]):
        L.append(f"  {TYPES.get(k, k)}: {v}건")
    L += ['', '[틀린 원인 순위]']
    for k, v in sorted(pat['reasons'].items(), key=lambda x: -x[1])[:15]:
        L.append(f"  {v:>4}회  {k}")
    L += ['', '[자주 잘못 읽는 글자]  OCR이 읽은 글 → 실제 글 (횟수)']
    for k, v in sorted(pat['pairs'].items(), key=lambda x: -x[1]['n'])[:40]:
        L.append(f"  {k.replace(chr(0x2192), '  →  ')}   ({v['n']}회{' · 자동 교정 중' if any(r[0] + chr(0x2192) + r[1] == k for r in rs) else ''})")
    L += ['', f"[자동 교정 규칙 {len(rs)}개]  직접 고친 글·족보 원문에서 {RULE_MIN}번 이상 나온 오인식은 다음 인식부터 자동으로 고칩니다.",
          '  (규칙이 틀렸다면 patterns.json에서 해당 줄을 지우세요)', '', '[최근 사례]']
    for c in pat['recent'][-15:][::-1]:
        L.append(f"  {c['at']}  {TYPES.get(c['type'], c['type'])}  · {c['file']}")
        for x in c['reasons'][:3]:
            L.append(f"      - {x}")
        if c.get('garbled'):
            L.append('      - 깨진 글자 예: ' + ', '.join(f'「{g}」' for g in c['garbled'][:3]))
    (DIR / '요약.txt').write_text('\n'.join(L) + '\n', encoding='utf-8-sig')


def save_case(j):
    t = j.get('type')
    if t not in TYPES:
        raise ValueError('학습 사례 종류 오류')
    ocr, truth = j.get('ocr') or {}, j.get('truth') or {}
    case = {
        'type': t, 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'num': j.get('num') if isinstance(j.get('num'), int) else None,
        'ocr': {'question': _s(ocr.get('question')), 'choices': [_s(x, 120) for x in (ocr.get('choices') or [])[:4]],
                'lines': [{'t': _s(l.get('t'), 200), 'c': int(l.get('c') or 0)} for l in (ocr.get('lines') or [])[:30] if isinstance(l, dict)]},
        'truth': {'question': _s(truth.get('question')), 'choices': [_s(x, 120) for x in (truth.get('choices') or [])[:4]],
                  'answer': _s(truth.get('answer'), 120), 'answerN': truth.get('answerN') if truth.get('answerN') in (1, 2, 3, 4) else None},
        'shown': {'n': (j.get('shown') or {}).get('n') if (j.get('shown') or {}).get('n') in (1, 2, 3, 4) else None,
                  'from': (j.get('shown') or {}).get('from') if (j.get('shown') or {}).get('from') in ('db', 'gpt') else None},
    }
    pairs = []
    if case['truth']['question']:
        pairs += diff_pairs(case['ocr']['question'], case['truth']['question'])
    for i, tc in enumerate(case['truth']['choices']):
        oc = case['ocr']['choices'][i] if i < len(case['ocr']['choices']) else ''
        if tc and oc:
            pairs += diff_pairs(oc, tc)
    case['diffs'] = pairs[:40]
    case['reasons'] = reasons_for(case, case['diffs'])
    trusted = t in ('user_fix', 'choice_fix', 'db_miss')
    img = j.get('image') or ''
    with LOCK:
        (DIR / 'cases').mkdir(parents=True, exist_ok=True)
        stem = time.strftime('%Y%m%d_%H%M%S') + f"_{t}"
        n = 0
        while (DIR / 'cases' / f'{stem}.json').exists():
            n += 1; stem = time.strftime('%Y%m%d_%H%M%S') + f"_{t}_{n}"
        if isinstance(img, str) and img.startswith('data:image/jpeg;base64,'):
            raw = base64.b64decode(img.split(',', 1)[1], validate=True)
            if raw[:3] == b'\xff\xd8\xff' and len(raw) < 4_000_000:
                (DIR / 'cases' / f'{stem}.jpg').write_bytes(raw)
                case['image'] = f'{stem}.jpg'
        (DIR / 'cases' / f'{stem}.json').write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding='utf-8')
        pat = _load()
        pat['cases'] = pat.get('cases', 0) + 1
        pat['types'][t] = pat['types'].get(t, 0) + 1
        for x in case['reasons']:
            pat['reasons'][x] = pat['reasons'].get(x, 0) + 1
        for p in case['diffs']:
            if not p['ocr'] or not p['truth'] or len(p['ocr']) > 20:
                continue
            k = p['ocr'] + '→' + p['truth']
            e = pat['pairs'].setdefault(k, {'n': 0, 'trusted': 0})
            e['n'] += 1
            if trusted:
                e['trusted'] += 1
            e['last'] = case['at']
        pat['recent'] = (pat.get('recent', []) + [{'at': case['at'], 'type': t, 'file': stem, 'reasons': case['reasons'], 'garbled': case.get('garbled', [])}])[-50:]
        (DIR / 'patterns.json').write_text(json.dumps(pat, ensure_ascii=False, indent=1), encoding='utf-8')
        _write_report(pat)
        return {'ok': True, 'file': stem, 'reasons': case['reasons'], 'diffs': case['diffs'], 'rules': _rules(pat), 'cases': pat['cases']}


# ---------------------------------------------------------------
# 실제 게임 화면 캡처: 종료 팝업·나가기/바로시작 클릭 순간·실패 순간을 자동으로 모아서
# 프로그램이 스스로 점검(자가 점검)하고 위치를 고치는 데 씀.  폴더: 틀린문제_학습/화면캡처/<종류>/
SHOT_KINDS = {'ended': '종료 팝업', 'exit': '나가기 클릭', 'start': '바로시작 클릭', 'exit_fail': '나가기 실패', 'start_fail': '바로시작 못 찾음', 'question': '문제 화면'}
SHOT_KEEP = 40


def save_shot(j):
    k = j.get('kind')
    if k not in SHOT_KINDS:
        raise ValueError('캡처 종류 오류')
    img = j.get('image') or ''
    if not (isinstance(img, str) and img.startswith('data:image/jpeg;base64,')):
        raise ValueError('캡처 이미지 오류')
    raw = base64.b64decode(img.split(',', 1)[1], validate=True)
    if raw[:3] != b'\xff\xd8\xff' or len(raw) > 4_000_000:
        raise ValueError('캡처 이미지 오류')
    meta = j.get('meta') if isinstance(j.get('meta'), dict) else {}
    meta = json.loads(json.dumps(meta)[:4000]) if len(json.dumps(meta)) <= 4000 else {}
    with LOCK:
        d = DIR / '화면캡처' / k
        d.mkdir(parents=True, exist_ok=True)
        stem = time.strftime('%Y%m%d_%H%M%S')
        n = 0
        while (d / f'{stem}.jpg').exists():
            n += 1; stem = time.strftime('%Y%m%d_%H%M%S') + f'_{n}'
        (d / f'{stem}.jpg').write_bytes(raw)
        (d / f'{stem}.json').write_text(json.dumps({'kind': k, 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'meta': meta}, ensure_ascii=False, indent=1), encoding='utf-8')
        olds = sorted(d.glob('*.jpg'))[:-SHOT_KEEP]
        for o in olds:
            o.unlink(missing_ok=True); o.with_suffix('.json').unlink(missing_ok=True)
        return {'ok': True, 'file': f'{k}/{stem}'}


def list_shots(per=12):
    out = []
    base = DIR / '화면캡처'
    for k in SHOT_KINDS:
        for f in sorted((base / k).glob('*.json'))[-per:] if (base / k).exists() else []:
            try:
                m = json.loads(f.read_text(encoding='utf-8-sig'))
            except Exception:
                continue
            out.append({'kind': k, 'file': f'{k}/{f.stem}', 'at': m.get('at'), 'meta': m.get('meta', {})})
    return out


def shot_bytes(name):
    m = re.fullmatch(r'([a-z_]+)/(\d{8}_\d{6}(?:_\d+)?)', name or '')
    if not m or m.group(1) not in SHOT_KINDS:
        return None
    p = DIR / '화면캡처' / m.group(1) / f'{m.group(2)}.jpg'
    return p.read_bytes() if p.exists() else None


def save_selftest(lines):
    with LOCK:
        DIR.mkdir(parents=True, exist_ok=True)
        (DIR / '자가점검.txt').write_text('실제 캡처 자가 점검 결과 · ' + time.strftime('%Y-%m-%d %H:%M:%S') + '\n' + '\n'.join(str(x)[:300] for x in (lines or [])[:200]) + '\n', encoding='utf-8-sig')
    return {'ok': True}


def open_folder():
    DIR.mkdir(parents=True, exist_ok=True)
    if not (DIR / '요약.txt').exists():
        with LOCK:
            _write_report(_load())
    if hasattr(os, 'startfile'):
        os.startfile(str(DIR))
    return {'ok': True, 'dir': str(DIR)}
