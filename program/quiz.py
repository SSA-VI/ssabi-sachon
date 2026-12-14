"""문제 나누기 · 족보(JSON 파일) 검색/저장. 게임에 아무 입력도 하지 않음."""
import json, re, threading, time
from pathlib import Path


def sq(t):
    return re.sub(r'\s+', '', t or '')


def norm(t):
    return re.sub(r'[\W_]+', '', (t or '').lower())


# ---------------- 문제 나누기 ----------------
CHOICE = re.compile(r'^\s*([1-4])\s*[.,·)]\s*(.+)$')
SPLIT = re.compile(r'\s+([1-4])\s*[.,·)]\s*(?=\S)')
HEADER = re.compile(r'^\s*[\[(<]?\s*문\s*제\s*([0-9]{1,2}|[^\s\]>)]{0,1})\s*[\]>)]?\s*(.*)$')
REVEAL = re.compile(r'정\s*답\s*은\s*(?:[:：]\s*)?(?:([1-4])\s*[.,·)]?\s*)?(.*)$')


def sort_lines(L):
    return sorted(L, key=lambda l: (round(l['y'] / max(8, l['h'] * 0.7)), l['x']))


def parse_quiz(lines):
    """OCR 줄 목록(이미 문제 칸만) → {'num','question','choices':[4],'reveal':(n,text) or None,'lines'}"""
    L = sort_lines(lines)
    out = {'num': None, 'question': '', 'choices': ['', '', '', ''], 'reveal': None, 'lines': [l['text'] for l in L]}
    for l in L:
        m = REVEAL.search(l['text'])
        if m:
            out['reveal'] = (int(m.group(1)) if m.group(1) else None, (m.group(2) or '').strip(' .'))
            return out
    start = 0; rest = None
    for i, l in enumerate(L[:3]):
        m = HEADER.match(l['text'])
        if m:
            out['num'] = int(m.group(1)) if m.group(1).isdigit() else None
            start = i + 1; rest = m.group(2).strip() or None; break
    q = [rest] if rest else []
    first = None
    for i, l in enumerate(L[start:], start):
        t = l['text'].strip()
        m = CHOICE.match(t)
        if m:
            if first is None: first = i
            parts = [(int(m.group(1)), m.group(2))]
            body = parts[0][1]; sp = SPLIT.search(body)
            if sp and int(sp.group(1)) == parts[0][0] + 1:
                parts = [(parts[0][0], body[:sp.start()]), (int(sp.group(1)), body[sp.end():])]
            for n, c in parts:
                if not out['choices'][n - 1]:
                    out['choices'][n - 1] = c.strip(' _|')
        elif first is None:
            q.append(t)
    qt = re.sub(r'\s+', ' ', ' '.join(q)).strip()
    out['question'] = re.sub(r'^-?\s*매크로\s*방지\s*문제\s*-?\s*', '', qt)
    return out


def complete(qz):
    return bool(qz and qz['question'] and len(norm(qz['question'])) >= 4 and all(qz['choices']))


def find_region(lines, W, H):
    """창 전체 OCR에서 「[문제 N]」 머리글 ~ 4번 보기까지를 감싸는 칸(비율)을 찾음. 못 찾으면 None."""
    L = sort_lines(lines)
    for i, l in enumerate(L):
        # 「[문제 7]」이 「[문제 기」처럼 읽히기도 함 → 괄호+문제 또는 문제+숫자
        if not (HEADER.match(l['text']) and re.search(r'^\s*[\[(<]\s*문\s*제|문\s*제\s*\d', l['text'])): continue
        lh = max(10.0, l['h'])
        box = [l['x'], l['y'], l['x'] + l['w'], l['y'] + l['h']]
        got = set()
        for m in L[i + 1:]:
            if m['y'] > l['y'] + 14 * lh: break
            if abs((m['x']) - l['x']) > 30 * lh: continue
            box = [min(box[0], m['x']), box[1], max(box[2], m['x'] + m['w']), max(box[3], m['y'] + m['h'])]
            c = CHOICE.match(m['text'].strip())
            if c: got.add(int(c.group(1)))
            if 4 in got: break
        if len(got) < 3: continue
        pad = lh * 1.2
        x0, y0 = max(0, box[0] - pad * 2), max(0, box[1] - pad)
        x1, y1 = min(W, box[2] + pad * 6), min(H, box[3] + pad * 2.5)
        return {'x': x0 / W, 'y': y0 / H, 'w': (x1 - x0) / W, 'h': (y1 - y0) / H}
    return None


# ---------------- 족보 ----------------
def bigrams(s):
    m = {}
    for i in range(len(s) - 1):
        b = s[i:i + 2]; m[b] = m.get(b, 0) + 1
    return m


def similar(a, b):
    a, b = norm(a), norm(b)
    if not a or not b: return 0.0
    if a == b: return 1.0
    if len(a) < 2 or len(b) < 2: return 0.0
    A, B = bigrams(a), bigrams(b)
    hit = sum(min(v, B.get(k, 0)) for k, v in A.items())
    return 2 * hit / (len(a) - 1 + len(b) - 1)


def polarity(t):
    return bool(re.search('아닌|않은|틀린|옳지|없는|잘못|거짓', norm(t)))


def key_bits(s):
    return ' '.join(x.lower() for x in re.findall(r'[A-Za-z0-9]+|[+−–\-×÷=<>≤≥%]', s or ''))


def same_choices(c1, c2):
    if not c1 or not c2: return 0
    return len({norm(x) for x in c1 if x} & {norm(x) for x in c2 if x})


def match_choice(choices, ans):
    best, bs, second = None, 0.0, 0.0
    for i, c in enumerate(choices):
        if not c: continue
        s = 1.0 if norm(c) == norm(ans) else (similar(c, ans) if key_bits(c) == key_bits(ans) and polarity(c) == polarity(ans) else 0.0)
        if s > bs: second, bs, best = bs, s, i + 1
        else: second = max(second, s)
    return best if bs >= 0.92 and bs - second >= 0.12 else None


class JokBo:
    def __init__(self, path: Path):
        self.path = path; self.lock = threading.Lock(); self.items = []
        try:
            data = json.loads(path.read_text('utf-8'))
            self.items = [e for e in data if isinstance(e, dict) and isinstance(e.get('q'), str) and isinstance(e.get('a'), str)]
        except Exception:
            self.items = []

    def count(self):
        return len(self.items)

    def _write(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.items, ensure_ascii=False), 'utf-8'); tmp.replace(self.path)

    def lookup(self, q, choices):
        best, bs, conflict = None, 0.0, False
        with self.lock: entries = list(self.items)
        for e in entries:
            if polarity(e['q']) != polarity(q): continue
            s = similar(e['q'], q)
            if s < (0.8 if same_choices(e.get('c'), choices) >= 4 else 0.97): continue
            if not any(c and norm(c) == norm(e['a']) for c in choices): continue
            if e.get('c') and same_choices(e['c'], choices) < 4: continue
            if key_bits(e['q']) != key_bits(q): continue
            if best and norm(best['a']) != norm(e['a']): conflict = True
            if s > bs: bs, best = s, e
        if conflict or not best: return None
        n = match_choice(choices, best['a'])
        return {'n': n, 'a': best['a']} if n else None

    def save(self, q, a, c):
        with self.lock:
            old = next((e for e in self.items if norm(e['q']) == norm(q) and same_choices(e.get('c'), c) >= 4), None)
            if old: old.update(a=a, c=c, t=int(time.time() * 1000))
            else: self.items.append({'q': q, 'a': a, 'c': c, 't': int(time.time() * 1000), 'src': 'game'})
            self._write()

    def import_file(self, p):
        data = json.loads(Path(p).read_text('utf-8'))
        if isinstance(data, dict): data = data.get('jb_db') or data.get('db') or []
        n = 0
        for e in data:
            if not (isinstance(e, dict) and isinstance(e.get('q'), str) and isinstance(e.get('a'), str)): continue
            c = e.get('c') if isinstance(e.get('c'), list) else []
            with self.lock:
                if any(norm(x['q']) == norm(e['q']) and norm(x['a']) == norm(e['a']) for x in self.items): continue
                self.items.append({'q': e['q'], 'a': e['a'], 'c': c, 't': e.get('t') or int(time.time() * 1000), 'src': 'import'}); n += 1
        with self.lock: self._write()
        return n
