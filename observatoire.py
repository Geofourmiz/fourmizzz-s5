#!/usr/bin/env python3
"""Collecte publique Fourmizzz S5 et construction d'un site statique reproductible."""
import argparse, csv, hashlib, json, math, re, sqlite3, statistics, sys, time, unicodedata
from collections import defaultdict
from fractions import Fraction
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
BASE = 'https://s5.fourmizzz.fr/api/exports/'
TZ = ZoneInfo('Europe/Brussels')
UTC = timezone.utc
# Règle APS : ressources par cm² de TDC moyen et par journée.
RESOURCE_FACTOR = 48
RESOURCE_PARTICIPANTS = 40
RESOURCE_EXEMPT = 5
RESOURCE_TAG = 'APS'
RESOURCE_CHANGE = date(2026, 12, 30)
CONVOY_ANCHOR = date(2026, 12, 30)
RESOURCE_PROMOTED = {'lauriane'}
RESOURCE_REMOVED = {'mirandagurl'}

def now(): return datetime.now(UTC).isoformat(timespec='seconds')
def local(v): return datetime.strptime(v, '%Y%m%d%H%M').replace(tzinfo=UTC).astimezone(TZ)
def day(v): return local(v).date().isoformat()
def expected(d):
    a = datetime.combine(date.fromisoformat(d), datetime.min.time(), TZ)
    b = a + timedelta(days=1)
    return int((b.astimezone(UTC)-a.astimezone(UTC)).total_seconds()/3600)
def norm(s): return ' '.join(re.findall('[a-z0-9]+', unicodedata.normalize('NFKD', s.casefold()).encode('ascii','ignore').decode()))
def get(route='', version=None):
    url = BASE + route + ('?' + urlencode({'version':version}) if version else '')
    with urlopen(Request(url, headers={'User-Agent':'Observatoire-TDC-S5/2.0','Accept':'application/json'}),timeout=45) as r:
        raw = r.read(); modified = r.headers.get('Last-Modified')
    return json.loads(raw), hashlib.sha256(raw).hexdigest(), modified

def atomic(p, content):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp'); tmp.write_text(content,encoding='utf-8'); tmp.replace(p)
def read_archive(folder):
    rows={}
    for p in sorted(folder.glob('????-??-??.jsonl')):
        for line in p.read_text(encoding='utf-8').splitlines():
            if line.strip():
                r=json.loads(line); key=(r['version'],r['tag'])
                if key in rows: raise ValueError(f'Doublon dans les archives : {key}')
                rows[key]=r
    return rows

def save_day(folder, rows, d):
    rr=sorted((r for r in rows.values() if day(r['version'])==d),key=lambda r:(r['version'],r['tag']))
    atomic(folder/f'{d}.jsonl', ''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in rr))

def resolve(cfg, folder):
    p=folder/'alliances.json'; cache=json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
    result={}; live=None
    for a in cfg['alliances']:
        name=a['name']; tag=a.get('tag') or cache.get(name)
        if not tag:
            if live is None: live=get('alliances/')[0]
            matches=[x for x in live if norm(name) in norm(x['name'])]
            if len(matches)!=1: raise ValueError(f'Alliance {name!r} : {len(matches)} correspondances. Renseigner le tag exact dans config.json.')
            tag=matches[0]['tag']
        if tag in result: raise ValueError('Tag en double dans config.json')
        result[tag]=name; cache[name]=tag
    atomic(p,json.dumps(cache,ensure_ascii=False,indent=2)+'\n')
    return result

def collect(cfg, folder, rows, since=None):
    tags=resolve(cfg,folder); versions=sorted(set(get()[0]['players'])); listed_utc=now()
    print(f'Dernière version joueurs annoncée : {versions[-1] if versions else None} (liste reçue {listed_utc})',flush=True)
    today=datetime.now(TZ).date(); begin=since or cfg.get('start_date') or (min((day(v) for v,t in rows if t in tags),default=(today-timedelta(days=1)).isoformat()))
    date.fromisoformat(begin)
    todo=[v for v in versions if day(v)>=begin and any((v,t) not in rows for t in tags)]
    limit=int(cfg.get('max_exports_per_run',96)); failures=[]
    if limit<1: raise ValueError('max_exports_per_run doit être positif')
    print(f'{len(todo)} export(s) manquant(s) depuis {begin}, limite {limit} par exécution. Tags : {tags}',flush=True)
    # Priorité à la dernière version, puis rattrapage chronologique sans doublons.
    queue=([todo[-1]]+todo[:-1]) if todo else []
    imported=0
    for i,v in enumerate(queue[:limit]):
        if i: time.sleep(1)
        try:
            players,sha,modified=get('players/',v)
            if not isinstance(players,list) or not players: raise ValueError('Export joueurs vide/invalide')
            selected=defaultdict(list); seen=set()
            for j in players:
                if j['alliance'] not in tags: continue
                if type(j['id']) is not int or type(j['field']) is not int or j['field']<0 or not isinstance(j['pseudo'],str) or j['id'] in seen: raise ValueError('Joueur invalide ou dupliqué')
                seen.add(j['id']); selected[j['alliance']].append([j['id'],j['pseudo'],j['field']])
            for tag in tags:
                if (v,tag) not in rows:
                    rows[v,tag]={'version':v,'tag':tag,'collected_utc':now(),'last_modified':modified,'sha256':sha,'members':sorted(selected[tag])}
            save_day(folder,rows,day(v)); imported+=1; print(v, {t:len(selected[t]) for t in tags},flush=True)
        except Exception as e:
            failures.append(f'{v}: {e}'); print(f'ERREUR {v}: {e}',file=sys.stderr)
            # Ne pas multiplier les requêtes en cas d'indisponibilité générale.
            if len(failures)>=3: break
    return tags, {'attempt_utc':now(),'listed_utc':listed_utc,'latest_available_version':versions[-1] if versions else None,'imported':imported,'errors':failures,'pending':sum(any((v,t) not in rows for t in tags) for v in todo),'demo':False}

def stats(vals):
    if not vals: return {}
    m=statistics.mean(vals); sd=statistics.pstdev(vals)
    return {'n':len(vals),'mean':m,'min':min(vals),'max':max(vals),'first':vals[0],'last':vals[-1],'delta':vals[-1]-vals[0],'sd':sd,'cv':100*sd/m if m else None}

def resource_members(tag, d, ranked, roster):
    """Daily membership at last export; historical rules until effective date."""
    new = tag == RESOURCE_TAG and date.fromisoformat(d) >= RESOURCE_CHANGE
    candidates = [r for r in ranked if r['id'] in roster and
                  not (new and r['pseudo'].casefold().strip() in RESOURCE_REMOVED)]
    limit = min(RESOURCE_PARTICIPANTS, len(candidates)) if new else min(RESOURCE_PARTICIPANTS, max(0,len(candidates)-RESOURCE_EXEMPT))
    if new:
        candidates.sort(key=lambda r:r['pseudo'].casefold().strip() not in RESOURCE_PROMOTED)
    return {r['id'] for r in candidates[:limit]}

def resource_tables(daily, hourly, hours, alliance, status):
    totals=defaultdict(int); groups=defaultdict(list); details=[]; summaries=[]
    tags={RESOURCE_TAG, 'DEMO'} if status.get('demo') else {RESOURCE_TAG}
    latest={(r['tag'],r['date']):r['version'] for r in hours if r['tag'] in tags}
    roster=defaultdict(set)
    for r in hourly:
        if r['tag'] in tags:
            k=r['tag'],r['date']; totals[k[0],k[1],r['id']]+=r['tdc']
            if r['version']==latest[k]: roster[k].add(r['id'])
    for r in daily:
        if r['tag'] in tags: groups[r['tag'],r['date']].append(r)
    collective={(r['tag'],r['date']):r for r in alliance}
    today=datetime.now(TZ).date().isoformat()
    for (tag,d),rr in sorted(groups.items()):
        exact=lambda r: Fraction(totals[tag,d,r['id']],r['n'])
        rr=sorted(rr,key=lambda r:(-exact(r),r['id']))
        present=roster[tag,d]
        active=resource_members(tag,d,rr,present)
        n=len(rr); count=len(active); valid=count>0
        a=collective[tag,d]
        production={r['id']:round(exact(r)*RESOURCE_FACTOR) for r in rr}
        allprod=sum(production.values()); pool=sum(production[i] for i in active)
        complete=d<today and a['n']==a['expected'] and all(r['n']==a['expected'] for r in rr)
        state=('Aucun participant disponible' if not valid else 'Estimations sur journée complète' if complete else 'Provisoire – journée ou présence incomplète')
        if count!=RESOURCE_PARTICIPANTS: state+=f' · {count}/{RESOURCE_PARTICIPANTS} participants'
        for mode,base in [('total',allprod),('equilibre',pool)]:
            ref=round(Fraction(base,count)) if valid else None
            give=receive=0
            for i,r in enumerate(rr):
                included=r['id'] in active; prod=production[r['id']]
                delta=prod-ref if included and valid else None
                g=max(delta,0) if delta is not None else 0
                rec=max(-delta,0) if delta is not None else 0
                give+=g; receive+=rec
                action=('Sorti / exclu de la chaîne' if r['id'] not in present or (tag==RESOURCE_TAG and date.fromisoformat(d)>=RESOURCE_CHANGE and r['pseudo'].casefold().strip() in RESOURCE_REMOVED) else 'Exempté') if not included else 'À donner' if delta>0 else 'À recevoir' if delta<0 else 'Aucun transfert'
                details.append(dict(tag=tag,date=d,mode=mode,rank=i+1,id=r['id'],pseudo=r['pseudo'],mean=r['mean'],n=r['n'],expected=r['expected'],coverage=r['coverage'],participant=included,state=state,action=action,res_production=prod,res_reference=ref if included else None,res_delta=delta,res_give=g,res_receive=rec))
            summaries.append(dict(tag=tag,date=d,mode=mode,members=n,present=len(present),participants=count,excluded=len(present-active),departed=len(set(production)-present),divisor=count,factor=RESOURCE_FACTOR,n=a['n'],expected=a['expected'],coverage=a['coverage'],complete=complete,valid=valid,state=state,res_total=allprod,res_participants=pool,res_excluded=allprod-pool,res_pool=base,res_reference=ref,res_give=give if valid else None,res_receive=receive if valid else None,res_deficit=receive-give if valid else None))
    return details,summaries

def convoy_tables(daily,hourly,hours,alliance,status):
    """Fixed 3-day cycles, prior 3 calendar days, current roster within cycle.
    Missing days are never zeros. No transfers if any current member has no baseline.
    """
    tag='DEMO' if status.get('demo') else RESOURCE_TAG
    days=sorted({r['date'] for r in hours if r['tag']==tag})
    if not days: return [],[]
    today=date.fromisoformat(days[-1]) if status.get('demo') else datetime.now(TZ).date()
    anchor=today-timedelta(days=6) if status.get('demo') else CONVOY_ANCHOR
    lookup={(r['date'],r['id']):r for r in daily if r['tag']==tag}
    sums=defaultdict(int); membership=defaultdict(dict)
    for r in hourly:
        if r['tag']==tag:
            sums[r['date'],r['id']]+=r['tdc']; membership[r['version']][r['id']]=r['pseudo']
    versions=[r for r in hours if r['tag']==tag]
    coverage={r['date']:r for r in alliance if r['tag']==tag}
    out=[]; summary=[]
    start=anchor
    while start<=today:
        end=start+timedelta(days=2); ds=[(start-timedelta(days=k)).isoformat() for k in (3,2,1)]
        eligible=[r for r in versions if r['date']<=min(end,today).isoformat()]
        last=max(eligible,key=lambda r:r['version'],default=None)
        roster=membership[last['version']] if last else {}
        forecasts=[]; exact={}
        for ident,pseudo in roster.items():
            if tag==RESOURCE_TAG and pseudo.casefold().strip() in RESOURCE_REMOVED: continue
            obs=[lookup[d,ident] for d in ds if (d,ident) in lookup]
            vals=[Fraction(sums[r['date'],ident],r['n']) for r in obs]
            val=sum(vals,Fraction())/len(vals) if vals else None
            exact[ident]=val
            forecasts.append(dict(id=ident,pseudo=pseudo,mean=float(val) if val is not None else None,days_used=len(vals),n=sum(r['n'] for r in obs),expected=sum(expected(d) for d in ds)))
        forecasts.sort(key=lambda r:(exact[r['id']] is None,-(exact[r['id']] or 0),r['id']))
        active=resource_members(tag,start.isoformat(),forecasts,set(exact))
        count=len(active); valid=count>0 and all(v is not None for v in exact.values())
        full=all(coverage.get(d,{}).get('n')==expected(d) for d in ds) and all(r['n']==r['expected'] for r in forecasts)
        current_roster=bool(last and last['date']>=start.isoformat())
        state='Prévision calculée' if valid else 'Prévision non calculable : historique individuel absent ou aucun participant'
        if valid and not full: state+=' · Provisoire (historique incomplet)'
        if not current_roster: state+=' · Effectif du dernier export antérieur au cycle'
        if count!=RESOURCE_PARTICIPANTS: state+=f' · {count}/{RESOURCE_PARTICIPANTS} participants'
        prod={i:round(v*RESOURCE_FACTOR) if v is not None else None for i,v in exact.items()}
        total=sum(v for v in prod.values() if v is not None) if all(v is not None for v in prod.values()) else None
        pool=sum(prod[i] for i in active) if valid else None
        base_fields=dict(tag=tag,date=start.isoformat(),end=end.isoformat(),source_start=ds[0],source_end=ds[-1],roster_version=last['version'] if last else None)
        for mode,base in [('total',total),('equilibre',pool)]:
            ref=round(Fraction(base,count)) if valid else None; give=receive=0
            for r in forecasts:
                i=r['id']; inc=i in active; delta=prod[i]-ref if valid and inc else None
                g=max(delta,0) if delta is not None else 0 if not inc else None
                rec=max(-delta,0) if delta is not None else 0 if not inc else None
                give+=g or 0; receive+=rec or 0
                action='Exempté' if not inc else 'Non calculé' if delta is None else 'À donner' if delta>0 else 'À recevoir' if delta<0 else 'Aucun transfert'
                out.append(dict(base_fields,mode=mode,**r,participant=inc,action=action,state=state,res_production=prod[i],res_reference=ref if inc else None,res_delta=delta,res_give=g,res_receive=rec,res_give3=3*g if g is not None else None,res_receive3=3*rec if rec is not None else None))
            summary.append(dict(base_fields,mode=mode,members=len(forecasts),participants=count,valid=valid,complete=full,state=state,res_total=total,res_reference=ref,res_give3=3*give if valid else None,res_receive3=3*receive if valid else None,res_deficit3=3*(receive-give) if valid else None))
        start+=timedelta(days=3)
    return out,summary

def aggregate(rows, tags, status):
    snapshots=sorted((r for r in rows.values() if r['tag'] in tags),key=lambda r:(r['version'],r['tag']))
    latest={(r['tag'],r['version'][:10]):r['version'] for r in snapshots}
    raw=[]; hourly=[]; hours=[]; audit=[]; g=defaultdict(list); ag=defaultdict(list)
    for r in snapshots:
        v,t=r['version'],r['tag']; dt=local(v); d=day(v); selected=latest[t,v[:10]]==v
        members=r['members']; total=sum(m[2] for m in members)
        base={'tag':t,'date':d,'version':v,'local':dt.isoformat(timespec='minutes'),'utc':dt.astimezone(UTC).isoformat(timespec='minutes')}
        audit.append(dict(base,selected=selected,n_members=len(members),total=total,collected_utc=r['collected_utc'],last_modified=r['last_modified'],sha256=r['sha256'],source=BASE+'players/?version='+v if not status['demo'] else 'SIMULATION'))
        for ident,pseudo,tdc in members:
            m=dict(base,id=ident,pseudo=pseudo,tdc=tdc,selected=selected); raw.append(m)
            if selected: hourly.append(m); g[t,d,ident].append(m)
        if selected:
            h=dict(base,n_members=len(members),total=total); hours.append(h); ag[t,d].append(h)
    daily=[]; alliance=[]
    for (t,d,i),rr in sorted(g.items()):
        s=stats([r['tdc'] for r in rr]); daily.append(dict(tag=t,date=d,id=i,pseudo=rr[-1]['pseudo'],expected=expected(d),coverage=100*s['n']/expected(d),alliance_hours=len(ag[t,d]),**s))
    for (t,d),rr in sorted(ag.items()):
        s=stats([r['total'] for r in rr]); alliance.append(dict(tag=t,date=d,expected=expected(d),coverage=100*s['n']/expected(d),members_mean=statistics.mean(r['n_members'] for r in rr),**s))
    lookup={(r['tag'],r['id'],r['date']):r['mean'] for r in daily}
    for r in daily:
        d=date.fromisoformat(r['date'])
        for n in (7,14,30):
            vals=[lookup.get((r['tag'],r['id'],(d-timedelta(days=k)).isoformat())) for k in range(n)]
            r[f'ma{n}']=statistics.mean(vals) if all(v is not None for v in vals) else None
    prev={}
    for r in hourly:
        k=(r['tag'],r['id']); old=prev.get(k)
        r['hour_delta']=r['tdc']-old['tdc'] if old and datetime.strptime(r['version'][:10],'%Y%m%d%H')-datetime.strptime(old['version'][:10],'%Y%m%d%H')==timedelta(hours=1) else None
        prev[k]=r
    resources,resource_summary=resource_tables(daily,hourly,hours,alliance,status)
    convoys,convoy_summary=convoy_tables(daily,hourly,hours,alliance,status)
    return dict(tags=tags,status=status,daily=daily,alliance=alliance,hourly=hourly,hours=hours,raw=raw,audit=audit,
                resources=resources,resource_summary=resource_summary,convoys=convoys,convoy_summary=convoy_summary,
                resource_rules=dict(factor=RESOURCE_FACTOR,participants=RESOURCE_PARTICIPANTS,excluded_before_change=RESOURCE_EXEMPT,tag=RESOURCE_TAG,effective_date=RESOURCE_CHANGE.isoformat(),convoy_anchor=CONVOY_ANCHOR.isoformat(),promoted=sorted(RESOURCE_PROMOTED),removed=sorted(RESOURCE_REMOVED)))

FIELDS={
 'raw':'tag date version local utc id pseudo tdc selected',
 'hourly':'tag date version local utc id pseudo tdc hour_delta selected',
 'hours':'tag date version local utc n_members total',
 'daily':'tag date id pseudo n expected alliance_hours coverage mean min max first last delta sd cv ma7 ma14 ma30',
 'alliance':'tag date n expected coverage members_mean mean min max first last delta sd cv',
 'audit':'tag date version local utc selected n_members total collected_utc last_modified sha256 source',
 'resources':'tag date mode rank id pseudo mean n expected coverage participant state action res_production res_reference res_delta res_give res_receive',
 'resource_summary':'tag date mode members present participants excluded departed divisor factor n expected coverage complete valid state res_total res_participants res_excluded res_pool res_reference res_give res_receive res_deficit',
 'convoys':'tag date end source_start source_end roster_version mode id pseudo mean days_used n expected participant action state res_production res_reference res_delta res_give res_receive res_give3 res_receive3',
 'convoy_summary':'tag date end source_start source_end roster_version mode members participants valid complete state res_total res_reference res_give3 res_receive3 res_deficit3'}
NAMES={'raw':'mesures_brutes','hourly':'mesures_horaires','hours':'alliance_horaire','daily':'moyennes_journalieres','alliance':'alliance_journaliere','audit':'journal_exports','resources':'redistribution_journaliere','resource_summary':'bilan_ressources_journalier','convoys':'convois_3_jours','convoy_summary':'bilan_convois_3_jours'}

def safe_text(v):
    # Protection des tableurs contre l'interprétation d'un pseudo comme formule.
    return "'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v

def csv_value(v):
    if isinstance(v,float): return format(v,'.12g').replace('.',',')
    return safe_text(v)

def excel(data,out):
    import xlsxwriter
    with xlsxwriter.Workbook(str(out),{'strings_to_formulas':False,'strings_to_urls':False}) as wb:
        head=wb.add_format({'bold':True,'bg_color':'#173B43','font_color':'white','text_wrap':True})
        num=wb.add_format({'num_format':'#,##0.00'}); integer=wb.add_format({'num_format':'#,##0'})
        for k,fields in FIELDS.items():
            ws=wb.add_worksheet(NAMES[k][:31]); cols=fields.split(); ws.freeze_panes(1,0); ws.set_row(0,30)
            ws.write_row(0,0,cols,head); ws.set_column(0,len(cols)-1,17)
            for j,c in enumerate(cols):
                if c.startswith('res_'): ws.set_column(j,j,25)
                if c in ('local','utc','collected_utc','last_modified','pseudo','source','sha256','state'): ws.set_column(j,j,30 if c not in ('sha256','source') else 65)
            for i,r in enumerate(data[k],1):
                if i>=1048576: break
                for j,c in enumerate(cols):
                    v=r.get(c)
                    if c.startswith('res_') and type(v) is int and abs(v)>=10**15:
                        # Excel ne conserve que 15 chiffres significatifs pour les nombres.
                        ws.write_string(i,j,str(v))
                    elif v is not None: ws.write(i,j,v,num if isinstance(v,float) else integer if type(v) is int and c not in ('id',) else None)
            ws.autofilter(0,0,min(len(data[k]),1048575),len(cols)-1)
        ws=wb.add_worksheet('Graphiques'); ws.write('A1','TDC total moyen par alliance (cm²)',head)
        chart=wb.add_chart({'type':'line'}); dates=sorted({r['date'] for r in data['alliance']}); ws.write_column(2,0,dates)
        for j,(tag,name) in enumerate(data['tags'].items(),1):
            ws.write(1,j,name,head); lookup={r['date']:r['mean'] for r in data['alliance'] if r['tag']==tag}
            for i,d in enumerate(dates,2):
                if d in lookup: ws.write_number(i,j,lookup[d],num)
            if dates: chart.add_series({'name':['Graphiques',1,j],'categories':['Graphiques',2,0,len(dates)+1,0],'values':['Graphiques',2,j,len(dates)+1,j]})
        if dates: chart.set_title({'name':'TDC total moyen'}); chart.set_y_axis({'name':'cm²'}); chart.show_blanks_as('gap'); ws.insert_chart(1,len(data['tags'])+3,chart,{'x_scale':1.5,'y_scale':1.4})
        ws.set_column(0,0,15); ws.set_column(1,len(data['tags']),23)

def build(data,out,standalone=False):
    from plotly.offline import get_plotlyjs
    out.mkdir(parents=True,exist_ok=True)
    for k,fields in FIELDS.items():
        cols=fields.split()
        with (out/(NAMES[k]+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f,delimiter=';'); w.writerow(cols); w.writerows([[csv_value(r.get(c)) for c in cols] for r in data[k]])
    excel(data,out/'observatoire.xlsx')
    data['status']['generated_utc']=now()
    atomic(out/'status.json',json.dumps(data['status'],ensure_ascii=False,indent=2)+'\n')
    data['files']={k:v+'.csv' for k,v in NAMES.items()}
    # Les mesures brutes complètes sont téléchargeables ; la vue interactive utilise les heures retenues.
    payload={k:v for k,v in data.items() if k!='raw'}
    # Chaînes décimales dans le navigateur, pour éviter la limite IEEE-754 des entiers JS.
    for k in ('resources','resource_summary','convoys','convoy_summary'):
        payload[k]=[{c:str(v) if c.startswith('res_') and v is not None else v for c,v in r.items()} for r in data[k]]
    js='window.OBS='+json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')+';'
    template=(ROOT/'dashboard.html').read_text(encoding='utf-8')
    if standalone:
        # Les CSV de la démo sont également accessibles en téléchargement depuis le HTML autonome.
        import base64
        payload['demo_files']={p.name:base64.b64encode(p.read_bytes()).decode() for p in out.glob('*.csv')}
        payload['demo_files']['observatoire.xlsx']=base64.b64encode((out/'observatoire.xlsx').read_bytes()).decode()
        js='window.OBS='+json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')+';'
        html=template.replace('<!--LIBRARIES-->','<script>'+get_plotlyjs()+'</script>\n<script>'+js+'</script>')
    else:
        atomic(out/'plotly.min.js',get_plotlyjs()); atomic(out/'data.js',js)
        version_token=datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
        html=template.replace('<!--LIBRARIES-->',f'<script src="plotly.min.js"></script><script src="data.js?v={version_token}"></script>')
    atomic(out/'index.html',html); atomic(out/'.nojekyll','')

def demo():
    import random
    rng=random.Random(137); tags={'DEMO':'Peuples du Silence — simulation','EXEMPLE':'Alliance comparative — simulation'}; rows={}
    t=datetime(2026,11,15,0,tzinfo=UTC); end=t+timedelta(days=39,hours=12)
    while t<end:
        v=t.strftime('%Y%m%d%H%M'); d=(t-datetime(2026,11,15,tzinfo=UTC)).days
        for tag in tags:
            if rng.random()<0.025: continue
            members=[]
            for i,p in enumerate([f'Joueur {j:02d}' for j in range(1,46)] if tag=='DEMO' else ['Comparatif A','Comparatif B','Comparatif C']):
                if tag=='DEMO' and i==44 and d<2: continue
                val=max(0,round((i+2)*230000+d*(i+1)*3200+100000*math.sin(t.hour/24*6.28+i)+rng.randint(-30000,30000)))
                members.append([i+1+(100 if tag=='EXEMPLE' else 0),p,val])
            rows[v,tag]={'version':v,'tag':tag,'collected_utc':t.isoformat(),'last_modified':None,'sha256':None,'members':members}
        t+=timedelta(hours=1)
    return rows,tags,{'attempt_utc':None,'errors':[],'pending':0,'demo':True}

def import_legacy(path, folder, rows):
    if not path.is_file(): raise ValueError(f'Base SQLite introuvable : {path}')
    with sqlite3.connect(path) as db:
        params=dict(db.execute('SELECT cle,valeur FROM parametres'))
        tag=params.get('tag')
        if not tag: raise ValueError('Tag absent de la base initiale')
        versions=[r[0] for r in db.execute('SELECT version FROM exports ORDER BY version')]
        members=defaultdict(list)
        for v,i,p,tdc in db.execute('SELECT version,joueur_id,pseudo,tdc FROM mesures ORDER BY version,joueur_id'):
            members[v].append([i,p,tdc])
    days=set()
    for v in versions:
        if (v,tag) in rows: continue
        rows[v,tag]={'version':v,'tag':tag,'collected_utc':None,'last_modified':None,'sha256':None,'members':members[v]}; days.add(day(v))
    for d in days: save_day(folder,rows,d)
    print(f'Import SQLite : {len(days)} jour(s) ajouté(s). Tag : {tag}. Renseigner ce tag dans config.json si nécessaire.')
    return tag

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--depuis'); p.add_argument('--import-db',type=Path,help='Importer la base SQLite du premier script'); p.add_argument('--demo',action='store_true'); p.add_argument('--rapport-seul',action='store_true'); p.add_argument('--liste-alliances',action='store_true'); p.add_argument('--archive',type=Path,default=ROOT/'archive'); p.add_argument('--site',type=Path,default=ROOT/'site'); a=p.parse_args()
    if a.liste_alliances:
        for x in get('alliances/')[0]: print(x['tag'],x['name'],sep='\t')
        return 0
    if a.demo:
        rows,tags,status=demo(); build(aggregate(rows,tags,status),a.site,standalone=True); return 0
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8')); rows=read_archive(a.archive)
    if a.import_db: import_legacy(a.import_db,a.archive,rows)
    meta=a.archive/'status.json'; status=json.loads(meta.read_text(encoding='utf-8')) if meta.exists() else {'attempt_utc':None,'errors':[],'pending':None,'demo':False}
    if not a.rapport_seul:
        try: tags,status=collect(cfg,a.archive,rows,a.depuis)
        except Exception as e:
            print(f'Collecte impossible : {e}',file=sys.stderr); status={'attempt_utc':now(),'errors':[str(e)],'pending':None,'demo':False}; tags={}
        atomic(meta,json.dumps(status,ensure_ascii=False,indent=2)+'\n')
    else: tags={}
    if not tags:
        cache=a.archive/'alliances.json'; resolved=json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {}
        tags={a.get('tag') or resolved.get(a['name']):a['name'] for a in cfg['alliances'] if a.get('tag') or resolved.get(a['name'])}
    build(aggregate(rows,tags,status),a.site); return 1 if status['errors'] else 0

if __name__=='__main__': sys.exit(main())
