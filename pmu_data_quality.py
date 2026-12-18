"""Honest labels for uncalibrated scores and distinct editorial citations."""
import unicodedata

def canonical_source(value):
    s=' '.join(unicodedata.normalize('NFKD',str(value)).encode('ascii','ignore').decode().casefold().split())
    return 'geny' if s in ('geny','genybet') else s

def citation_counts(sources_by_horse, declared_sources=0):
    mapped={name:sorted({canonical_source(s) for s in sources if s}) for name,sources in sources_by_horse.items()}
    available=set().union(*(set(v) for v in mapped.values())) if mapped else set()
    count=max(int(declared_sources or 0),len(available))
    return mapped,count,{name:len(sources) for name,sources in mapped.items()}

def label_scores(rows):
    total=sum(max(0,float(r.get('score_total') or 0)) for r in rows)
    for r in rows:
        r['part_score_pct']=round(max(0,float(r.get('score_total') or 0))*100/total,1) if total else None
        r['probabilite']=None
        r['probabilite_statut']='NON_CALIBREE'
    return rows

def mask_unknown_aptitudes(row, performances):
    fields=('score_forme_fraiche','score_distance','score_terrain','score_jockey_hippo','score_hippodrome')
    if not performances:
        for field in fields:row[field]=None
        row['aptitudes_statut']='HISTORIQUE_DETAILLE_ABSENT'
    return row
