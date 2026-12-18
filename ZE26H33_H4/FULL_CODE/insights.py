"""Patient-aware explanation layer for the MedLens demo (synthetic H4 exercise only; a clinician decides).

This module never changes engine.Engine.review() or the batch/CSV pipeline, so the scored
predictions and evaluate.py results are untouched. It adds, for the interactive demo only:
  * a patient database (patients_train.csv + patients_test.csv) with search and lookup,
  * an ingredient table, patient-factor links and an overall risk level,
  * nodes/edges for the interactive composition -> risk flowchart,
"""
import re
from engine import rows, conditions, LEVEL

RISK = {'contraindicated': 'critical', 'major': 'high', 'moderate': 'moderate', 'minor': 'low'}
SOURCE = {'interaction': 'interactions.csv', 'duplicate_therapy': 'duplicate_therapy_groups.csv',
          'renal_dose': 'renal_rules.csv', 'contraindication': 'drug_disease_contraindications.csv'}
NEG = re.compile(r'\b(no|not|denies|nkda|nka|nil|without|negative|ruled out|absent|tolerated)\b')


# ----------------------------------------------------------------------------- patient database
class PatientDB:
    """Read-only index over the pack's patient files. Values are shown exactly as stored."""
    FIELDS = ['patient_id', 'age', 'sex', 'weight_kg', 'egfr_ml_min_1_73m2', 'pregnant',
              'diagnoses', 'allergies', 'medication_list', 'prescriber_count']

    def __init__(self):
        self.records, self.error = {}, ''
        for split, name in (('train', 'patients_train'), ('test', 'patients_test')):
            try:
                for r in rows(name):
                    pid = (r.get('patient_id') or '').strip()
                    if not pid or pid.upper() in self.records:      # skip blanks; never duplicate a record
                        continue
                    rec = {f: (r.get(f) or '').strip() for f in self.FIELDS}
                    rec['patient_id'], rec['split'] = pid, split
                    self.records[pid.upper()] = rec
            except (OSError, KeyError, ValueError) as e:
                self.error += f'{name}: {e}. '
        self.ids = sorted(self.records)

    def search(self, q, limit=25):
        q = q.strip().upper()
        hits = [i for i in self.ids if i.startswith(q)] or [i for i in self.ids if q in i]
        return [{k: self.records[i][k] for k in ('patient_id', 'age', 'sex', 'split')} for i in hits[:limit]]

    def get(self, pid):
        return self.records.get((pid or '').strip().upper())


# ----------------------------------------------------------------------------- insight builder
class Insights:
    def __init__(self, engine):
        self.e = engine
        self.cond_meta = {r['condition_id']: r for r in rows('conditions')}
        self.kind_by_name = {r['condition_name']: r['kind'] for r in self.cond_meta.values()}
        names = sorted(engine.drugs, key=len, reverse=True)
        self.name_re = re.compile(r'(?<![a-z])(' + '|'.join(map(re.escape, names)) + r')(?![a-z])')

    # -- helpers
    def _active(self, result):
        act = {}
        for i, en in enumerate(result['entries']):
            if en['generic'] and not en['stopped']:
                for d in en['generic'].split(';'):
                    act.setdefault(d, []).append(i)
        return act

    def _factor(self, a, p):
        """(node id, label, detail) of the patient-specific factor behind an alert."""
        t = a['issue_type']
        if t == 'interaction':
            return 'meds', 'Current medicines', 'Both ingredients are in the current list'
        if t == 'duplicate_therapy':
            return 'meds', 'Current medicines', 'Same or same-group ingredient in separate entries'
        if t == 'renal_dose':
            return 'egfr', f"eGFR {p.get('egfr_ml_min_1_73m2')}", 'Recorded kidney function below the table threshold'
        name = a['evidence'].split(' · ')[0]
        kind = 'pregnancy' if name.lower().startswith('pregnan') else self.kind_by_name.get(name, 'diagnosis')
        return 'f:' + name, name, {'allergy': 'Recorded allergy', 'pregnancy': 'Pregnancy status = Y'}.get(kind, 'Recorded diagnosis')

    def _allergy_name_hits(self, p, active, flagged):
        """Extra cross-check: an allergy phrase that names an active ingredient (or one of its brands)
        and is not already covered by a table contraindication. Shown for review, never scored."""
        out = []
        for phrase in re.split('[;\n]', (p.get('allergies') or '').lower()):
            if not phrase.strip() or NEG.search(phrase):
                continue
            for d in active:
                if d in flagged:
                    continue
                brands = [b.strip().lower() for b in self.e.drugs[d]['common_brands'].split(';') if b.strip()]
                if re.search(r'(?<![a-z])' + re.escape(d) + r'(?![a-z])', phrase) or any(
                        re.search(r'(?<![a-z])' + re.escape(b) + r'(?![a-z])', phrase) for b in brands):
                    out.append(dict(drug=d, phrase=phrase.strip()))
        return out

    # -- main entry
    def build(self, p, result):
        active = self._active(result)
        alerts = result['alerts']
        cond_ids = conditions(dict(p, pregnant=p.get('pregnant', ''), diagnoses=p.get('diagnoses', ''),
                                   allergies=p.get('allergies', '')))
        ingredients = []
        for d, idx in active.items():
            r = self.e.drugs[d]
            mine = [i for i, a in enumerate(alerts) if d in a['drugs_involved'].split(';')]
            worst = min((LEVEL.index(alerts[i]['severity']) for i in mine), default=None)
            ingredients.append(dict(generic=d, drug_class=r['drug_class'], group=r['therapeutic_group'],
                                    pregnancy=r['pregnancy_category'], renal=r['renal_adjustment_flag'],
                                    entries=[result['entries'][i]['text'] for i in idx], alerts=mine,
                                    risk=RISK[LEVEL[worst]] if worst is not None else 'none'))
        ingredients.sort(key=lambda x: (['critical', 'high', 'moderate', 'low', 'none'].index(x['risk']), x['generic']))

        # factors (all recorded ones, linked or not)
        factors = {'meds': dict(label='Current medicines', detail=f"{len(result['entries'])} entries · "
                                f"prescribers: {p.get('prescriber_count') or 'not recorded'}", alerts=[])}
        eg = p.get('egfr_ml_min_1_73m2')
        factors['egfr'] = dict(label=f'eGFR {eg}' if eg else 'eGFR not recorded',
                               detail='Kidney checks use this value' if eg else 'Kidney checks skipped', alerts=[])
        for c in sorted(cond_ids):
            name = self.cond_meta[c]['condition_name'] if c in self.cond_meta else c.replace('_', ' ').title()
            factors.setdefault('f:' + name, dict(label=name, detail=self.cond_meta.get(c, {}).get('kind', 'recorded'), alerts=[]))
        if p.get('age'):
            factors['age'] = dict(label=f"Age {p['age']}", detail='Context only: the exercise tables have no age rules', alerts=[])
        findings = []
        for i, a in enumerate(alerts):
            fid, flabel, fdetail = self._factor(a, p)
            factors.setdefault(fid, dict(label=flabel, detail=fdetail, alerts=[]))['alerts'].append(i)
            findings.append(dict(index=i, risk=RISK[a['severity']], factor=flabel, factor_detail=fdetail,
                                 source=SOURCE[a['issue_type']] + (' + drug_reference.csv (pregnancy category)'
                                                                    if 'exercise category' in a['evidence'] else ''),
                                 why=a['evidence']))
        flagged = {d for a in alerts if a['issue_type'] == 'contraindication' for d in a['drugs_involved'].split(';')}
        allergy_hits = self._allergy_name_hits(p, active, flagged)

        notes = []
        try:
            age = float(p.get('age') or 'nan')
        except ValueError:
            age = float('nan')
        if age >= 65:
            notes.append(f'Age {p["age"]}: older adults are often more sensitive to medicines. The exercise tables contain no '
                         'age-specific rules, so no age alert is generated; review doses clinically.')
        if len(active) >= 8:
            notes.append(f'{len(active)} active ingredients (polypharmacy): consider a structured medication review.')
        if not eg:
            notes.append('eGFR not recorded: kidney-dose checks were not possible.')
        if not (p.get('allergies') or '').strip():
            notes.append('Allergy history not recorded: allergy checks were not possible.')
        if p.get('pregnant') in ('', 'NA') and p.get('sex') != 'M':
            notes.append('Pregnancy status unknown: pregnancy checks were not applied.')

        worst = min((LEVEL.index(a['severity']) for a in alerts), default=None)
        overall = RISK[LEVEL[worst]] if worst is not None else 'none found'

        # flowchart graph
        nodes, edges = [], []
        def node(i, col, label, risk='none', sub='', al=()):
            nodes.append(dict(id=i, col=col, label=label, risk=risk, sub=sub, alerts=sorted(set(al))))
        for k, en in enumerate(result['entries']):
            if en['generic'] and not en['stopped']:
                gs = en['generic'].split(';')
                al = [i for i, a in enumerate(alerts) if set(gs) & set(a['drugs_involved'].split(';'))]
                node(f'm{k}', 0, en['text'], sub='combination' if len(gs) > 1 else '', al=al)
                edges += [dict(a=f'm{k}', b='i:' + g, alerts=[i for i in al if g in alerts[i]['drugs_involved'].split(';')]) for g in gs]
        for ing in ingredients:
            node('i:' + ing['generic'], 1, ing['generic'], ing['risk'], ing['drug_class'], ing['alerts'])
        for fid, f in factors.items():
            node(fid, 2, f['label'], sub=f['detail'], al=f['alerts'])
        for i, a in enumerate(alerts):
            fid = self._factor(a, p)[0]
            node(f'a{i}', 3, a['issue_type'].replace('_', ' '), RISK[a['severity']], a['drugs_involved'].replace(';', ' + '), [i])
            for d in a['drugs_involved'].split(';'):
                edges.append(dict(a='i:' + d, b=fid, alerts=[i]))
            edges.append(dict(a=fid, b=f'a{i}', alerts=[i]))
            edges.append(dict(a=f'a{i}', b='l:' + RISK[a['severity']], alerts=[i]))
            node(f'r{i}', 5, a['suggested_action'], RISK[a['severity']], 'for prescriber review', [i])
            edges.append(dict(a='l:' + RISK[a['severity']], b=f'r{i}', alerts=[i]))
        for lv in ['critical', 'high', 'moderate', 'low']:
            al = [i for i, a in enumerate(alerts) if RISK[a['severity']] == lv]
            if al:
                node('l:' + lv, 4, lv.upper(), lv, f'{len(al)} finding(s)', al)
        merged = {}
        for ed in edges:
            merged.setdefault((ed['a'], ed['b']), set()).update(ed['alerts'])
        edges = [dict(a=a, b=b, alerts=sorted(s)) for (a, b), s in merged.items()]

        serious = sum(a['severity'] in ('contraindicated', 'major') for a in alerts)
        summary = (f'{len(alerts)} finding(s), {serious} serious. Overall risk: {overall}. ' if alerts else
                   'No issue found in the information reviewed. This does not mean the list is safe; the list may be incomplete. ')
        summary += 'A clinician decides; no medicine should be started, stopped or replaced on the basis of this tool.'
        return dict(overall=overall, ingredients=ingredients, findings=findings, factors=factors, notes=notes,
                    allergy_name_matches=allergy_hits, graph=dict(nodes=nodes, edges=edges),
                    summary=summary)
