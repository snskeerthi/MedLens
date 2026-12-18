"""Synthetic H4 exercise only. No clinical use."""
import csv, re, argparse, hashlib
from collections import defaultdict, Counter
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from difflib import SequenceMatcher

DATA = Path(__file__).resolve().parent / 'data'
LEVEL = ['contraindicated','major','moderate','minor']
def rows(name):
    if not DATA.is_dir():
        import zipfile, io
        for folder in (DATA.parent, DATA.parents[1], DATA.parents[2], Path.home()/'Downloads'):
            archive=folder/'H4_Medication_Safety_Checker.zip'
            if archive.is_file():
                with zipfile.ZipFile(archive) as z:
                    raw=z.read('H4_Medication_Safety_Checker/data/'+name+'.csv')
                return list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
        raise FileNotFoundError('Place the original H4_Medication_Safety_Checker.zip inside FULL_CODE.')
    with (DATA/(name+'.csv')).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))

def held(pid):
    return int(hashlib.sha256(pid.encode()).hexdigest(),16)%5 == 0

def compact(s):
    return re.sub('[^a-z0-9]','',s.lower())

STOP = r'\b(stop(?:ped)?|discont\w*|d/c|omit|withdrawn|withheld|off|hold|ceased|not taking)\b'
def key(s):
    s = re.sub(r'^(?:(?:stop|x|tab(?:let)?|t|c|cap(?:sule)?|inj|syp|syr|inh|mdi|rotacap|sach(?:et)?)\.?\s+)+','',s.lower().strip())
    s = re.split(r'\s+(?=\d|od\b|bd\b|bid\b|tid\b|tds\b|hs\b|sos\b|prn\b|once\b|twice\b|daily\b|weekly\b|at\b|if\b|before\b|after\b|empty\b|for\b|morning\b|night\b|bbf\b|af\b|x\b|--|[\[(]|- stop|stopped)',s)[0]
    k = compact(s)
    return re.sub(r'\d+$','',k) if k not in ('o2','vitd3','vitamind3','uprised3') else k

PATTERNS = {
'asthma':r'asth|\bba\b|wheez',
'angle_closure_glaucoma':r'glau|angle closure|closed angle|narrow angle',
'chronic_liver_disease':r'cld|cirr|liver disease|ascites',
'dementia':r'demen|alzh|memory loss|cognitive decline',
'epilepsy':r'epil|seiz|convul|\bfits\b',
'g6pd_deficiency':r'g-?6-?pd|glucose.6.phosphate',
'gout':r'gout|uric|podag',
'heart_failure':r'\bdcmp|\bc?hf|\blv (?:dys|fail)|lvef \d|cardiomy|(?:heart|card\w*|caridac) failure',
'myasthenia_gravis':r'myas|\bmg\b',
'parkinsons':r'parkin|\bpd\b(?! def)',
'peptic_ulcer':r'pud|ulc|gi bleed|bleeding du|melena'}
ALLERGY = {'nsaid_hypersensitivity':'nsaid|aspirin|asa |diclo|brufen|painkiller|ibuprofen',
           'penicillin_allergy':'penic|pcn|amox|augmentin',
           'sulfonamide_allergy':'sulf|sulph|septran|trimox'}
def conditions(p):
    found = {'pregnancy'} if p['pregnant']=='Y' else set()
    for field,patterns in [('diagnoses',PATTERNS),('allergies',ALLERGY)]:
        for phrase in re.split('[;\n]',p[field].lower()):
            if re.search(r'\b(no|not|denies|nkda|without|negative|ruled out|absent|tolerated)\b',phrase):
                continue
            found.update(k for k,v in patterns.items() if re.search(v,phrase))
    return found

def grams(k):
    return set(k[i:i+2] for i in range(len(k)-1))

class Engine:
    def __init__(self,validation=False):
        self.drugs={r['generic_name']:r for r in rows('drug_reference')}
        self.groups={r['duplicate_group']:r for r in rows('duplicate_therapy_groups')}
        self.pairs={(r['drug_a'],r['drug_b']):r for r in rows('interactions')}
        self.renal=defaultdict(list)
        self.contra=defaultdict(list)
        for r in rows('renal_rules'):
            self.renal[r['generic_name']].append(r)
        for r in rows('drug_disease_contraindications'):
            self.contra[r['generic_name']].append(r)
        self.ref={}
        for g,r in self.drugs.items():
            for a in [g]+r['common_brands'].split(';'):
                if a.strip(): self.ref[key(a)]=g
        for r in rows('combination_brands'):
            self.ref[key(r['brand_name'])]=r['generic_components']
        self.alias=defaultdict(Counter)
        self.freq=Counter()
        for r in rows('train_resolution'):
            if validation and held(r['patient_id']): continue
            g=r['resolved_generic']
            self.alias[key(r['written_token'])][g]+=1
            self.freq[g]+=1
        self.ref.update({'tmpsmx':'sulfamethoxazole;trimethoprim','tmpsmxds':'sulfamethoxazole;trimethoprim',
                         'hctz':'hydrochlorothiazide','asa':'aspirin','pcm':'paracetamol'})
        self.index=defaultdict(set)
        for a in self.ref:
            for b in grams(a): self.index[b].add(a)

    @lru_cache(maxsize=30000)
    def resolve(self,k):
        if not k: return '',0,'Unresolved'
        if k in self.ref: return self.ref[k],.99,'Reference'
        if k in self.alias:
            g,n=self.alias[k].most_common(1)[0]
            return g,round(.96*n/sum(self.alias[k].values()),2),'Learned alias' if g else 'Note'
        counts=Counter(a for b in sorted(grams(k)) for a in sorted(self.index[b]))
        best=(0,'')
        for a,_ in counts.most_common(65):
            g=self.ref[a]
            sim=SequenceMatcher(None,k,a).ratio()
            if a.startswith(k) and len(k)>=4 and len(a)-len(k)<=4: sim=max(sim,.90-.02*(len(a)-len(k)))
            score=sim+.025*(k[:1]==a[:1])+.012*min(6,self.freq[g].bit_length())
            best=max(best,(score,g))
        score,g=best
        return (g,min(.9,round(score-.09,2)),'Approximate') if score>=.69 else ('',0,'Unresolved')

    def review(self,p):
        entries=[]
        active=defaultdict(list)
        for s in re.split('[;\n]',p['medication_list']):
            s=s.strip()
            if not s: continue
            g,c,m=self.resolve(key(s))
            stopped=bool(re.search(STOP,s,re.I))
            entries.append(dict(text=s,generic=g,confidence=c,method=m,stopped=stopped,old="old rx" in s.lower()))
            if g and not stopped:
                for d in g.split(';'): active[d].append(len(entries)-1)
        alerts={}
        def add(kind,ds,rule,reason):
            ids=sorted(set(i for d in ds for i in active[d]))
            sev=rule['severity']
            item=dict(issue_type=kind,severity=sev,drugs_involved=';'.join(ds),
                      suggested_action=rule['recommended_action'],confidence=min(entries[i]['confidence'] for i in ids),
                      evidence=reason,lines=ids)
            idx=(kind,tuple(ds))
            if idx not in alerts or LEVEL.index(sev)<LEVEL.index(alerts[idx]['severity']): alerts[idx]=item
        cond=conditions(p)
        eg=p['egfr_ml_min_1_73m2']
        group=lambda d:self.drugs[d]['duplicate_group']
        for a,b in combinations(sorted(active),2):
            r=self.pairs.get((a,b))
            if r: add('interaction',[a,b],r,r['mechanism_effect'])
            if group(a) and group(a)==group(b) and len(set(active[a]+active[b]))>1:
                r=self.groups[group(a)]
                add('duplicate_therapy',[a,b],r,r['group_name']+' in separate entries')
        for d,ids in active.items():
            if len(ids)>1:
                add('duplicate_therapy',[d],self.groups.get(group(d),dict(severity='moderate',recommended_action='Reconcile duplicate entries with the prescriber and verify the total dose.')),'Same ingredient in multiple entries')
            if eg!='':
                tiers=[r for r in self.renal[d] if float(eg)<int(r['egfr_below'])]
                if tiers:
                    r=min(tiers,key=lambda x:int(x['egfr_below']))
                    add('renal_dose',[d],r,f"eGFR {eg} below {r['egfr_below']} in the exercise table")
            for r in self.contra[d]:
                if r['condition_id'] in cond: add('contraindication',[d],r,r['condition_name']+' · '+r['reason'])
            cat=self.drugs[d]['pregnancy_category']
            if 'pregnancy' in cond and cat in ('D','X'):
                add('contraindication',[d],dict(severity='major' if cat=='D' else 'contraindicated',recommended_action='Escalate to obstetric and prescribing clinicians for immediate review of exposure and alternatives.'),'Pregnancy · exercise category '+cat)
        return dict(patient=p,entries=entries,alerts=sorted(alerts.values(),key=lambda x:LEVEL.index(x['severity'])))

def write(path,fields,items):
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields.split(),extrasaction='ignore')
        w.writeheader()
        w.writerows(items)

def batch(split,out,minor=False):
    out.mkdir(parents=True,exist_ok=True)
    val=split=='validation'
    eng=Engine(val)
    patients=rows('patients_test' if split=='test' else 'patients_train')
    if val: patients=[p for p in patients if held(p['patient_id'])]
    predictions,resolution=[],[]
    for p in patients:
        pid=p['patient_id']
        result=eng.review(p)
        for e in result['entries']:
            resolution.append(dict(patient_id=pid,written_token=e['text'],resolved_generic=e['generic']))
        for a in result['alerts']:
            if minor or a['severity']!='minor': predictions.append(dict(patient_id=pid,**a))
    write(out/'H4_predictions.csv','patient_id issue_type severity drugs_involved suggested_action confidence',predictions)
    write(out/'H4_resolution.csv','patient_id written_token resolved_generic',resolution)
    print(len(patients),'patients',len(resolution),'entries',len(predictions),'alerts')
    if val:
        for name in ['train_labels','train_resolution','patients_train']:
            data=rows(name)
            write(out/(name+'.csv'),' '.join(data[0]),[r for r in data if held(r['patient_id'])])

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('split',choices=['validation','train','test'])
    parser.add_argument('out',type=Path)
    parser.add_argument('--minor',action='store_true')
    args=parser.parse_args()
    batch(args.split,args.out,args.minor)
