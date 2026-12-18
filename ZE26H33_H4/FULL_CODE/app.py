"""MedLens demo + official-scorer integration (synthetic H4 exercise only; a clinician decides).

    python FULL_CODE/app.py                         loopback demo in the browser
    python FULL_CODE/app.py --export MedLens.html   read-only offline preview
    python FULL_CODE/app.py --evaluate [validation|train] [--pack DIR] [--minor]
        builds predictions for the split, scores them with the organisers' evaluate.py
        and prints confusion matrices (alert-level and severity-level)
    python FULL_CODE/app.py --check [--pack DIR]
        regenerates nothing; validates submission/H4_*.csv with evaluate.py's own
        format rules and checks every test entry/patient is covered

--evaluate/--check need pandas + numpy (required by evaluate.py). The demo does not.
evaluate.py is looked for in: --pack DIR, FULL_CODE/, FULL_CODE/H4_Medication_Safety_Checker/,
the project root, or inside H4_Medication_Safety_Checker.zip (FULL_CODE, project root, ~/Downloads).
"""
import json, sys, re, types, zipfile, argparse
from urllib.parse import urlparse, parse_qs
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from engine import Engine, Path, batch, rows, LEVEL
from insights import Insights, PatientDB

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
ISSUE_TYPES = ['interaction', 'duplicate_therapy', 'renal_dose', 'contraindication']

engine = Engine()
insight = Insights(engine)
patients = PatientDB()          # read-only: patients_train.csv + patients_test.csv
EXTRA = ['age', 'sex', 'weight_kg', 'prescriber_count']   # optional patient context (display/age notes only)

def review(p):
    """engine.review() unchanged (same alerts as the scored pipeline) + the patient-aware explanation layer."""
    result = engine.review(p)
    result['insights'] = insight.build(p, result)
    return result
examples = [
    ('Hidden duplicate','Glycomet-GP 1 1-0-1; Metphormin 500 mg BD; Telma 40 OD','T2DM; HTN','NKDA','38','N'),
    ('Interaction','Tab Atorva 20 mg; Claribid 500 mg; T. Pantop 40 OD','Dyslipidaemia','NKDA','82','N'),
    ('Allergy history','Augmentin 625; Dolo 650 SOS','URTI','PCN allergy','90','N'),
    ('Stopped medicine','Tab Atorva 20 mg; Claribid 500 mg (stop); Review with reports','IHD','','','N'),
    ('Combination product','Combiflam; Dolo 650 SOS; Telma 40 OD','HTN; PUD','NKDA','55','N'),
    ('Pregnancy review','Tab Telma 40 OD; Tab Folic acid 5 mg','HTN','','95','Y')]
fields = ['patient_id','medication_list','diagnoses','allergies','egfr_ml_min_1_73m2','pregnant']
cases = [review(dict(zip(fields, t))) for t in examples]


# ----------------------------------------------------------------------------- demo (unchanged behaviour)
def render(preview):
    template = Path(__file__).with_name('interface.html').read_text(encoding='utf8')
    return template.replace('/*CASES*/[]', json.dumps(cases).replace('<', r'\u003c')).replace(
        '/*DBINFO*/{}', json.dumps(dict(count=len(patients.records), error=patients.error, offline=preview))).replace(
        'const offline=false', 'const offline=' + json.dumps(preview)).encode()

class Handler(BaseHTTPRequestHandler):
    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == '/patients':                        # search patient ids (prefix, then substring)
            return self._json(patients.search(q.get('q', [''])[0][:40]))
        if u.path == '/patient':                         # one stored record, exactly as in the database
            rec = patients.get(q.get('id', [''])[0][:40])
            return self._json(rec) if rec else self._json({'error': 'Patient not found in the database'}, 404)
        if u.path != '/': return self.send_error(404)
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(render(False))
    def do_POST(self):
        if self.path != '/review' or self.headers.get('Content-Type') != 'application/json':
            return self.send_error(400)
        try:
            size = int(self.headers['Content-Length'])
            if not 0 < size < 16000: raise ValueError()
            p = json.loads(self.rfile.read(size))
            if not all(isinstance(p[k], str) for k in fields): raise ValueError()
            eg = p['egfr_ml_min_1_73m2']
            if eg and not 0 <= float(eg) <= 300: raise ValueError()
            if not p['medication_list'].strip() or any(len(t) > 250 for t in p['medication_list'].replace(';', '\n').splitlines()): raise ValueError()
            p = {k: p[k] for k in fields} | {k: str(p[k] or '')[:40] for k in EXTRA if k in p}
            result = json.dumps(review(p)).encode()
        except (KeyError, ValueError, TypeError):
            return self.send_error(400)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(result)


# ----------------------------------------------------------------------------- official scorer loading
def load_evaluate(pack=None):
    """Import the organisers' evaluate.py unchanged (from a folder or straight out of the pack zip)."""
    dirs = ([Path(pack)] if pack else []) + [ROOT, ROOT / 'H4_Medication_Safety_Checker', PROJECT,
                                              PROJECT / 'H4_Medication_Safety_Checker']
    for d in dirs:
        f = d / 'evaluate.py'
        if f.is_file():
            return _module(f.read_text(encoding='utf-8'), str(f))
    for d in [ROOT, PROJECT, Path.home() / 'Downloads']:
        z = d / 'H4_Medication_Safety_Checker.zip'
        if z.is_file():
            with zipfile.ZipFile(z) as zf:
                return _module(zf.read('H4_Medication_Safety_Checker/evaluate.py').decode('utf-8'), f'{z}!evaluate.py')
    sys.exit('evaluate.py not found. Pass --pack <folder containing evaluate.py> or put the pack zip in FULL_CODE.')

def _module(src, origin):
    m = types.ModuleType('h4_evaluate')
    m.__file__ = origin
    sys.modules['h4_evaluate'] = m      # needed for `from __future__` / dataclass-style lookups
    exec(compile(src, origin, 'exec'), m.__dict__)
    return m


# ----------------------------------------------------------------------------- confusion matrices
def confusion(ev, pred_csv, truth_csv):
    """Alert-level TP/FP/FN per issue type and a true-vs-predicted severity matrix,
    using evaluate.py's own normalisation and matching key (patient, issue_type, drug set)."""
    pred = ev.validate_predictions(ev.read_csv(Path(pred_csv), 'predictions'))
    truth = ev.read_csv(Path(truth_csv), 'truth')
    truth['patient_id'] = truth.patient_id.map(ev.norm_pid)
    truth['drug_set'] = truth.drugs_involved.map(ev.norm_drugs)
    tkey = {(p, t, d): s for p, t, d, s in zip(truth.patient_id, truth.issue_type, truth.drug_set, truth.severity)}
    pkey = {(p, t, d): s for p, t, d, s in zip(pred.patient_id, pred.issue_type, pred.drug_set, pred.severity)}

    by_type = {}
    for it in ISSUE_TYPES:
        T = {k for k in tkey if k[1] == it}; P = {k for k in pkey if k[1] == it}
        tp, fp, fn = len(T & P), len(P - T), len(T - P)
        fn_nonminor = sum(1 for k in T - P if tkey[k] != 'minor')
        by_type[it] = dict(TP=tp, FP=fp, FN=fn, FN_excluding_minor=fn_nonminor,
                           precision=round(tp / (tp + fp), 4) if tp + fp else None,
                           recall=round(tp / (tp + fn), 4) if tp + fn else None,
                           recall_non_minor=round(tp / (tp + fn_nonminor), 4) if tp + fn_nonminor else None)

    cols = LEVEL + ['not_flagged']
    rows_ = LEVEL + ['no_true_issue']
    sev = {r: {c: 0 for c in cols} for r in rows_}
    for k, s in tkey.items():
        sev[s][pkey.get(k, 'not_flagged')] += 1
    for k, s in pkey.items():
        if k not in tkey: sev['no_true_issue'][s] += 1
    return dict(by_issue_type=by_type, severity_matrix=sev)

def print_confusion(cm, minor):
    print('\nCONFUSION MATRIX 1 - alerts vs truth by issue type (match key = patient + type + drug set)')
    print(f"{'issue_type':<20}{'TP':>6}{'FP':>6}{'FN':>6}{'FN*':>6}{'precision':>11}{'recall':>9}{'recall*':>9}")
    tot = Counter()
    for it, d in cm['by_issue_type'].items():
        tot.update({k: d[k] for k in ('TP', 'FP', 'FN', 'FN_excluding_minor')})
        f = lambda v: '-' if v is None else f'{v:.4f}'
        print(f"{it:<20}{d['TP']:>6}{d['FP']:>6}{d['FN']:>6}{d['FN_excluding_minor']:>6}{f(d['precision']):>11}{f(d['recall']):>9}{f(d['recall_non_minor']):>9}")
    tp, fp, fn, fn2 = tot['TP'], tot['FP'], tot['FN'], tot['FN_excluding_minor']
    print(f"{'TOTAL':<20}{tp:>6}{fp:>6}{fn:>6}{fn2:>6}{tp/max(tp+fp,1):>11.4f}{tp/max(tp+fn,1):>9.4f}{tp/max(tp+fn2,1):>9.4f}")
    print('  FN* / recall* ignore true MINOR issues' + ('' if minor else
          ' (minor alerts are withheld on purpose: each costs 0.25 noise in evaluate.py; rerun with --minor to include them)'))
    print('  TN is not defined here: every unflagged drug pair/drug/condition would be a "true negative".')

    m = cm['severity_matrix']; cols = list(next(iter(m.values())).keys())
    print('\nCONFUSION MATRIX 2 - true severity (rows) vs predicted severity (columns)')
    print(f"{'true \\ pred':<16}" + ''.join(f'{c:>16}' for c in cols))
    for r, d in m.items():
        print(f'{r:<16}' + ''.join(f'{d[c]:>16}' for c in cols))
    print('  diagonal = right issue + right severity; off-diagonal = right issue, wrong severity;')
    print('  not_flagged = missed; no_true_issue row = false alerts.')


# ----------------------------------------------------------------------------- evaluate / check modes
def evaluate_split(split, pack, minor):
    ev = load_evaluate(pack)
    out = PROJECT / ('validation' if split == 'validation' else 'train_eval')
    batch(split, out, minor)        # validation: aliases learned WITHOUT the held-out 20%; also writes truth subset
    truth = out / 'train_labels.csv' if split == 'validation' else ROOT / 'data' / 'train_labels.csv'
    tres = out / 'train_resolution.csv' if split == 'validation' else ROOT / 'data' / 'train_resolution.csv'
    if not truth.is_file():         # data came from the zip: materialise the truth files next to the output
        import csv
        for name, path in [('train_labels', out / 'train_labels.csv'), ('train_resolution', out / 'train_resolution.csv')]:
            data = rows(name)
            with path.open('w', encoding='utf-8', newline='') as f:
                w = csv.DictWriter(f, fieldnames=list(data[0])); w.writeheader(); w.writerows(data)
        truth, tres = out / 'train_labels.csv', out / 'train_resolution.csv'
    if split == 'train':
        print('NOTE: train split reuses aliases learned from the same patients - optimistic. Use validation for an honest estimate.')
    score = ev.main(['--submission', str(out / 'H4_predictions.csv'), '--truth', str(truth),
                     '--truth-resolution', str(tres), '--out', str(out / 'score.json')])
    cm = confusion(ev, out / 'H4_predictions.csv', truth)
    print_confusion(cm, minor)
    (out / 'confusion_matrix.json').write_text(json.dumps(cm, indent=2))
    if split == 'validation':
        (ROOT / 'development_score.json').write_text(json.dumps(score, indent=2))
    print(f'\nWrote {out / "score.json"} and {out / "confusion_matrix.json"}')
    return score, cm

def check_submission(pack):
    """Replacement for verify.py: evaluate.py's format validation + full coverage of the test set."""
    ev = load_evaluate(pack)
    sub = PROJECT / 'submission'
    pred = ev.validate_predictions(ev.read_csv(sub / 'H4_predictions.csv', 'predictions'))   # exits 2 on any format error
    res = ev.validate_resolution(ev.read_csv(sub / 'H4_resolution.csv', 'resolution'))
    people = rows('patients_test')
    ids = {ev.norm_pid(p['patient_id']) for p in people}
    expected = {(ev.norm_pid(p['patient_id']), ev.norm_token(s)) for p in people
                for s in re.split('[;\n]', p['medication_list']) if s.strip()}
    got = set(zip(res.patient_id, res.tok))
    problems = []
    if expected - got: problems.append(f'{len(expected - got)} test entries have no resolution row')
    if got - expected: problems.append(f'{len(got - expected)} resolution rows are not test entries')
    if not set(pred.patient_id) <= ids: problems.append('predictions contain non-test patient ids')
    vocab = set(engine.drugs)
    bad = [d for s in list(pred.drug_set) + list(res.gen_set) for d in s if d not in vocab]
    if bad: problems.append(f'{len(bad)} drug names not in drug_reference.csv, e.g. {bad[0]!r}')
    if (pred.severity == 'minor').any(): problems.append(f'{int((pred.severity == "minor").sum())} minor alerts (each costs 0.25 noise)')
    print(f'{len(ids)} test patients, {len(res)} entries, {len(pred)} alerts, '
          f'{pred.patient_id.nunique()} patients with >=1 alert')
    print('Severity mix :', dict(Counter(pred.severity)))
    print('Issue types  :', dict(Counter(pred.issue_type)))
    if problems:
        print('PROBLEMS:\n  - ' + '\n  - '.join(problems)); sys.exit(1)
    print('Submission passes evaluate.py format validation and covers every test entry.')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--export', metavar='HTML')
    ap.add_argument('--evaluate', nargs='?', const='validation', choices=['validation', 'train'])
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--pack', help='folder that contains evaluate.py')
    ap.add_argument('--minor', action='store_true', help='also emit minor alerts when evaluating')
    a = ap.parse_args()
    if a.export:
        Path(a.export).write_bytes(render(True))
    elif a.evaluate:
        evaluate_split(a.evaluate, a.pack, a.minor)
    elif a.check:
        check_submission(a.pack)
    else:
        import webbrowser
        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            url = f'http://127.0.0.1:{server.server_port}/'
            print('Open', url, '· Ctrl+C to stop', flush=True)
            webbrowser.open(url)
            server.serve_forever()
