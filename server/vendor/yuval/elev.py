"""שרטוט 2 (מבוסס שרטוט 1) – ניסוי: מפת חזיתות + צילום -> שרטוט חזיתות ישר (elevation) לכל קיר.
גאומטריה בלבד (numpy/OpenCV). בלי מודלים, בלי API.
"""
import numpy as np, cv2, json, math

# ---------- גאומטריה בסיסית ----------
def isect(l1, l2):
    (x1, y1), (x2, y2) = l1; (x3, y3), (x4, y4) = l2
    d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(d) < 1e-9: return None
    a = x1 * y2 - y1 * x2; b = x3 * y4 - y3 * x4
    return np.array([(a * (x3 - x4) - (x1 - x2) * b) / d, (a * (y3 - y4) - (y1 - y2) * b) / d])

def front_quads(m):
    """פינות כל חזית: TL, TR, BR, BL (sides = top, right, bottom, left)."""
    L = m['lines']; out = {}
    for f in m['fronts']:
        s = f.get('sides', [])
        if len(s) < 4 or any(x not in L for x in s[:4]): continue
        t, r, b, l = s[:4]
        c = [isect(L[t], L[l]), isect(L[t], L[r]), isect(L[b], L[r]), isect(L[b], L[l])]
        if any(x is None for x in c): continue
        out[f['id']] = np.array(c)
    return out

def H(p): return np.array([p[0], p[1], 1.0])

def line_h(p, q):
    l = np.cross(H(p), H(q)); return l / np.linalg.norm(l[:2])

def vp_from_lines(lines, w=None):
    A = np.array(lines)
    if w is not None: A = A * np.asarray(w)[:, None]
    _, _, Vt = np.linalg.svd(A); v = Vt[-1]
    return v / np.linalg.norm(v)

def ang_err(p, q, v):
    """זווית (מעלות) בין הקטע pq לבין הכיוון מאמצעו לנקודת המגוז v."""
    m = (p + q) / 2; d = q - p
    if abs(v[2]) < 1e-12: e = v[:2]
    else: e = v[:2] / v[2] - m
    a = math.degrees(math.atan2(d[1], d[0]) - math.atan2(e[1], e[0])) % 180
    return min(a, 180 - a)

# ---------- חלוקה לקירות (לפי נקודות מגוז אופקיות) ----------
def cut_sides(m, W, Hh, eps=4):
    """צלעות של חזית שנחתכות בשולי הצילום (החזית ממשיכה מחוץ לתמונה)."""
    L = m['lines']; out = {}
    def on_border(l):
        (x1, y1), (x2, y2) = l
        return (x1 <= eps and x2 <= eps) or (x1 >= W - 1 - eps and x2 >= W - 1 - eps) or \
               (y1 <= eps and y2 <= eps) or (y1 >= Hh - 1 - eps and y2 >= Hh - 1 - eps)
    for f in m['fronts']:
        s = f.get('sides', [])[:4]
        cs = {i for i, n in enumerate(s) if n in L and (on_border(L[n]) or n.lower().endswith('cut'))}
        if cs: out[f['id']] = cs
    return out

def split_walls(quads, W, Hh, tol=1.6, max_walls=3, cut=None):
    cut = cut or {}
    s = max(W, Hh); c = np.array([W / 2, Hh / 2])
    nq = {k: (q - c) / s for k, q in quads.items()}
    edges = []  # (front, p, q)
    for k, q in nq.items():
        if 0 not in cut.get(k, ()): edges.append((k, q[0], q[1]))
        if 2 not in cut.get(k, ()): edges.append((k, q[3], q[2]))
    remaining = set(nq); walls = []
    rng = np.random.default_rng(0)
    while remaining and len(walls) < max_walls:
        E = [e for e in edges if e[0] in remaining]
        if len(E) < 2: break
        best = None
        L = [line_h(e[1], e[2]) for e in E]
        lens = [np.linalg.norm(e[2] - e[1]) for e in E]
        for _ in range(400):
            i, j = rng.choice(len(E), 2, replace=False)
            if E[i][0] == E[j][0] and len(remaining) > 1 and rng.random() < 0.5: continue
            v = np.cross(L[i], L[j]); nv = np.linalg.norm(v)
            if nv < 1e-12: continue
            v = v / nv
            inl = {}
            for e in E:
                if ang_err(e[1], e[2], v) < tol: inl[e[0]] = inl.get(e[0], 0) + 1
            need = lambda k: 2 - len({0, 2} & cut.get(k, set()))
            score = sum(1 for k, n in inl.items() if n >= need(k)) * 10 + sum(inl.values())
            if best is None or score > best[0]: best = (score, v, inl)
        if best is None: break
        members = {k for k, n in best[2].items() if n >= 2 - len({0, 2} & cut.get(k, set())) and n > 0}
        if len(members) < 2: break
        idx = [i for i, e in enumerate(E) if e[0] in members]
        v = vp_from_lines([L[i] for i in idx], [lens[i] for i in idx])
        walls.append({'fronts': members, 'vp_n': v}); remaining -= members
    def fit_err(k, v):
        q = nq[k]; e = []; 
        if 0 not in cut.get(k, ()): e.append(ang_err(q[0], q[1], v))
        if 2 not in cut.get(k, ()): e.append(ang_err(q[3], q[2], v))
        return max(e) if e else 0.0
    # שרטוט 2: קירות קטנים (פחות מ־3 חזיתות) – קודם מתאחדים זה עם זה אם הכיוון דומה,
    # ומתפרקים לקיר גדול רק אם החזיתות באמת מתאימות לו (אחרת נשארים קיר נפרד)
    if len(walls) > 1:
        small = [w for w in walls if len(w['fronts']) < 3]
        for i, a in enumerate(small):
            for b in small[i + 1:]:
                if not a['fronts'] or not b['fronts']: continue
                if all(fit_err(k, a['vp_n']) < 4 * tol for k in b['fronts']) or all(fit_err(k, b['vp_n']) < 4 * tol for k in a['fronts']):
                    a['fronts'] |= b['fronts']; b['fronts'] = set()
                    idx = [i2 for i2, e in enumerate(edges) if e[0] in a['fronts']]
                    a['vp_n'] = vp_from_lines([line_h(edges[i2][1], edges[i2][2]) for i2 in idx], [np.linalg.norm(edges[i2][2] - edges[i2][1]) for i2 in idx])
        walls = [w for w in walls if w['fronts']]
        big = [w for w in walls if len(w['fronts']) >= 3]
        if big:
            keep = []
            for w in walls:
                if len(w['fronts']) >= 3: keep.append(w); continue
                fits = all(min(fit_err(k, b['vp_n']) for b in big) < 2.5 * tol for k in w['fronts'])
                if fits: remaining |= w['fronts']
                else: keep.append(w)
            walls = keep
    # שרטוט 2ב: שני קירות שבאמת באותו מישור (החזיתות של אחד מתאימות לכיוון של השני) – מתאחדים
    merged = True
    while merged and len(walls) > 1:
        merged = False
        walls.sort(key=lambda w: -len(w['fronts']))
        for i in range(len(walls)):
            for j in range(len(walls)):
                if i == j or not walls[i]['fronts'] or not walls[j]['fronts']: continue
                a, b = walls[i], walls[j]
                if len(b['fronts']) <= len(a['fronts']) and np.median([fit_err(k, a['vp_n']) for k in b['fronts']]) < 1.5 * tol \
                        and np.median([fit_err(k, b['vp_n']) for k in a['fronts']]) < 3 * tol:
                    a['fronts'] |= b['fronts']; b['fronts'] = set(); merged = True
        walls = [w for w in walls if w['fronts']]
    # שיוך שאריות לקיר עם השגיאה הקטנה ביותר
    for k in list(remaining):
        errs = [fit_err(k, w['vp_n']) for w in walls]
        if errs: walls[int(np.argmin(errs))]['fronts'].add(k)
    # חזרה לקואורדינטות פיקסל
    T = np.array([[1 / s, 0, -c[0] / s], [0, 1 / s, -c[1] / s], [0, 0, 1]])
    for w in walls:
        v = np.linalg.inv(T) @ w['vp_n']; w['vp'] = v / np.linalg.norm(v)
        # עדכון VP מכל החזיתות של הקיר
        good = {k for k in w['fronts'] if fit_err(k, w['vp_n']) < 2.5 * tol} or w['fronts']
        idx = [i for i, e in enumerate(edges) if e[0] in good]
        Ls = [line_h(edges[i][1], edges[i][2]) for i in idx]
        lens = [np.linalg.norm(edges[i][2] - edges[i][1]) for i in idx]
        vn = vp_from_lines(Ls, lens); v = np.linalg.inv(T) @ vn; w['vp'] = v / np.linalg.norm(v)
    # סדר קירות משמאל לימין
    walls.sort(key=lambda w: np.mean([quads[k][:, 0].mean() for k in w['fronts']]))
    return walls

def vertical_vp(quads, W, Hh):
    s = max(W, Hh); c = np.array([W / 2, Hh / 2])
    Ls, lens = [], []
    for q in quads.values():
        q = (q - c) / s
        for p, r in ((q[0], q[3]), (q[1], q[2])):
            Ls.append(line_h(p, r)); lens.append(np.linalg.norm(r - p))
    vn = vp_from_lines(Ls, lens)
    T = np.array([[1 / s, 0, -c[0] / s], [0, 1 / s, -c[1] / s], [0, 0, 1]])
    v = np.linalg.inv(T) @ vn; return v / np.linalg.norm(v)

# ---------- מוקד ----------
def estimate_focal(walls, vv, W, Hh):
    c = np.array([W / 2, Hh / 2]); est = []
    fin = lambda v: abs(v[2]) > 1e-9 and np.linalg.norm(v[:2] / v[2] - c) < 40 * max(W, Hh)
    if len(walls) >= 2 and fin(walls[0]['vp']) and fin(walls[1]['vp']):
        a = walls[0]['vp'][:2] / walls[0]['vp'][2] - c; b = walls[1]['vp'][:2] / walls[1]['vp'][2] - c
        f2 = -a @ b
        if f2 > 0: est.append(('two-walls', math.sqrt(f2)))
    if fin(vv):
        bv = vv[:2] / vv[2] - c
        for w in walls:
            if fin(w['vp']):
                f2 = -(w['vp'][:2] / w['vp'][2] - c) @ bv
                if f2 > 0: est.append(('wall+vertical', math.sqrt(f2)))
    ok = [f for _, f in est if 0.35 * max(W, Hh) < f < 2.0 * max(W, Hh)]
    if ok:
        return float(np.median(ok)), est
    return 0.75 * max(W, Hh), est  # ברירת מחדל: מצלמה ראשית של טלפון (~26 מ״מ)

# ---------- יישור קיר ----------
def rectify_wall(quads, wall, vv, f, W, Hh):
    K = np.array([[f, 0, W / 2], [0, f, Hh / 2], [0, 0, 1]]); Ki = np.linalg.inv(K)
    r2 = Ki @ vv; r2 /= np.linalg.norm(r2)
    r1 = Ki @ wall['vp']; r1 /= np.linalg.norm(r1)
    r1 = r1 - (r1 @ r2) * r2; r1 /= np.linalg.norm(r1)   # האנכי (כבידה) אמין יותר
    r3 = np.cross(r1, r2)
    cen = np.mean([quads[k].mean(0) for k in wall['fronts']], 0)
    ray = Ki @ H(cen); ray /= np.linalg.norm(ray)
    view_deg = math.degrees(math.acos(min(1, abs(ray @ r3))))
    rect = {}
    for k in wall['fronts']:
        pts = []
        for p in quads[k]:
            ray = Ki @ H(p); t = 1.0 / (ray @ r3); P = t * ray
            pts.append([P @ r1, P @ r2])
        rect[k] = np.array(pts)
    # כיוון: X גדל שמאלה->ימינה, Y גדל למטה
    sx = np.mean([q[1, 0] - q[0, 0] for q in rect.values()])
    sy = np.mean([q[3, 1] - q[0, 1] for q in rect.values()])
    for k in rect:
        if sx < 0: rect[k][:, 0] *= -1
        if sy < 0: rect[k][:, 1] *= -1
    # מלבנים
    boxes = {}
    for k, q in rect.items():
        b = [ (q[0, 0] + q[3, 0]) / 2, (q[0, 1] + q[1, 1]) / 2, (q[1, 0] + q[2, 0]) / 2, (q[3, 1] + q[2, 1]) / 2 ]
        boxes[k] = [min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3])]
    xs = [b[0] for b in boxes.values()] + [b[2] for b in boxes.values()]
    ys = [b[1] for b in boxes.values()] + [b[3] for b in boxes.values()]
    x0, y0 = min(xs), min(ys)
    span = max(max(xs) - x0, max(ys) - y0)
    for k in boxes:
        b = boxes[k]; boxes[k] = [(b[0] - x0) / span, (b[1] - y0) / span, (b[2] - x0) / span, (b[3] - y0) / span]
    # מדד: כמה המרובע המיושר קרוב למלבן (סטייה זוויתית)
    skew = []; fskew = {}
    for k, q in rect.items():
        sk = []
        for a, b in ((q[0], q[1]), (q[3], q[2])):
            t = abs(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))) % 180; sk.append(min(t, 180 - t))
        for a, b in ((q[0], q[3]), (q[1], q[2])):
            sk.append(abs(90 - abs(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])))))
        skew += sk; fskew[k] = float(np.median(sk))
    rectify_wall.last_fskew = fskew
    return boxes, float(np.median(skew)), float(np.max(skew)), view_deg

def snap(boxes, tol=0.012):
    """מאחד קווים קרובים כך ששכנים חולקים קו אחד."""
    def merge(vals):
        idx = sorted(range(len(vals)), key=lambda i: vals[i]); groups = []; cur = [idx[0]]
        for i in idx[1:]:
            if vals[i] - vals[cur[-1]] < tol: cur.append(i)
            else: groups.append(cur); cur = [i]
        groups.append(cur); out = list(vals)
        for g in groups:
            m = float(np.mean([vals[i] for i in g]))
            for i in g: out[i] = m
        return out
    keys = list(boxes)
    xs = merge([boxes[k][0] for k in keys] + [boxes[k][2] for k in keys])
    ys = merge([boxes[k][1] for k in keys] + [boxes[k][3] for k in keys])
    n = len(keys)
    return {k: [xs[i], ys[i], xs[n + i], ys[n + i]] for i, k in enumerate(keys)}
