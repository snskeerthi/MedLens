"""Run with python verify.py from FULL_CODE after generating the test submission."""
import csv, re, threading, json, urllib.request
from collections import Counter
from pathlib import Path
from app import cases, engine, Handler, HTTPServer
from engine import rows, LEVEL

def read(name):
    with (Path(__file__).resolve().parents[1]/'submission'/('H4_'+name+'.csv')).open(encoding='utf8',newline='') as f:
        return list(csv.DictReader(f))

def verify():
    people=rows('patients_test')
    ids={p['patient_id'] for p in people}
    expected=Counter((p['patient_id'],s.strip()) for p in people for s in re.split('[;\n]',p['medication_list']) if s.strip())
    res=read('resolution')
    assert Counter((r['patient_id'],r['written_token']) for r in res)==expected
    for r in res:
        if r['resolved_generic']: assert set(r['resolved_generic'].split(';'))<=engine.drugs.keys()
    seen=set()
    for a in read('predictions'):
        ds=frozenset(a['drugs_involved'].split(';'))
        key=(a['patient_id'],a['issue_type'],ds)
        assert key not in seen and ds<=engine.drugs.keys() and key[0] in ids
        assert key[1] in {'interaction','duplicate_therapy','renal_dose','contraindication'}
        assert 0<=float(a['confidence'])<=1 and a['suggested_action'].strip() and a['severity'] in LEVEL
        seen.add(key)
    print(len(ids),'patients,',len(res),'entries,',len(seen),'unique alerts')
    assert not cases[3]['alerts']
    assert {a['issue_type'] for a in cases[4]['alerts']}=={'interaction','duplicate_therapy','renal_dose','contraindication'}
    def check(med,eg='',dx=''):
        return engine.review(dict(medication_list=med,egfr_ml_min_1_73m2=eg,diagnoses=dx,pregnant='N',allergies=''))['alerts']
    assert not check('metformin','','CKD 4')
    assert not check('metformin','45')
    assert check('metformin','30')[0]['severity']=='moderate'
    assert check('metformin','29')[0]['severity']=='major'
    assert not check('propranolol','','asthma ruled out')
    assert check('propranolol','','asthma')
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        url=f'http://127.0.0.1:{server.server_port}/'
        assert b'MedLens' in urllib.request.urlopen(url).read()
        for case in cases:
            req=urllib.request.Request(url+'review',json.dumps(case['patient']).encode(),{'Content-Type':'application/json'})
            assert json.load(urllib.request.urlopen(req))==case
        server.shutdown()
    print('Checks passed')

if __name__=='__main__': verify()
