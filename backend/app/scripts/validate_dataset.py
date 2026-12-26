from __future__ import annotations
import argparse, csv, json, math
from collections import Counter
from pathlib import Path
from typing import Any

EXPECTED_RESTAURANTS=120
EXPECTED_DISHES=3000
RESTAURANT_FIELDS=('id','name','city','cuisine','description','lat','lng','rating','open_hours','is_open','price_band')
DISH_FIELDS=('id','restaurant_id','name','veg_type','jain_friendly','spice_level','allergens','price','prep_minutes','rating')

def _load(root:Path,name:str)->list[dict[str,Any]]:
    json_path=root/f'{name}.json'
    if json_path.exists():
        data=json.loads(json_path.read_text(encoding='utf-8'))
        if not isinstance(data,list):raise ValueError(f'{json_path} must contain a JSON array')
        return data
    csv_path=root/f'{name}.csv'
    if not csv_path.exists():raise FileNotFoundError(f'Missing {json_path} and {csv_path}')
    with csv_path.open(encoding='utf-8-sig',newline='') as stream:return list(csv.DictReader(stream))

def _normalize_csv_record(record:dict[str,str],fields:tuple[str,...])->dict[str,Any]:
    integers={'price_band','spice_level','prep_minutes'}
    decimals={'lat','lng','rating','price'}
    booleans={'is_open','jain_friendly'}
    normalized={}
    for field in fields:
        value=record.get(field,'')
        if field in integers:normalized[field]=int(value)
        elif field in decimals:normalized[field]=float(value)
        elif field in booleans:
            lowered=value.strip().lower()
            if lowered not in {'true','false','1','0'}:raise ValueError(f'{field} must be a boolean')
            normalized[field]=lowered in {'true','1'}
        elif field=='allergens':normalized[field]=[item.strip() for item in value.split(';') if item.strip()]
        else:normalized[field]=value
    return normalized

def validate_dataset(root:Path|str)->dict[str,Any]:
    root=Path(root)
    rs=_load(root,'restaurants');ds=_load(root,'dishes')
    errors=[];missing=[];duplicates={};invalid=[]
    for label,records,fields in [('restaurants',rs,RESTAURANT_FIELDS),('dishes',ds,DISH_FIELDS)]:
        counts=Counter(str(row.get('id','')).strip() for row in records)
        repeated=sorted(key for key,count in counts.items() if not key or count>1)
        duplicates[label]=repeated
        for i,row in enumerate(records):
            for field in fields:
                if field not in row or row[field] is None or (isinstance(row[field],str) and not row[field].strip()):
                    missing.append({'dataset':label,'row':i+1,'id':row.get('id'),'field':field})
    if len(rs)!=EXPECTED_RESTAURANTS:errors.append(f'Expected {EXPECTED_RESTAURANTS} restaurants, found {len(rs)}')
    if len(ds)!=EXPECTED_DISHES:errors.append(f'Expected {EXPECTED_DISHES} dishes, found {len(ds)}')
    rest_ids={str(r.get('id')) for r in rs};dish_counts=Counter()
    for i,r in enumerate(rs):
        rid=str(r.get('id',''))
        try:
            if not isinstance(r.get('is_open'),bool):raise ValueError('is_open must be boolean')
            if not 1<=int(r['price_band'])<=4:raise ValueError('price_band must be 1–4')
            if not 0<=float(r['rating'])<=5:raise ValueError('rating must be 0–5')
            if not -90<=float(r['lat'])<=90 or not -180<=float(r['lng'])<=180:raise ValueError('coordinates are out of range')
        except (ValueError,TypeError,KeyError) as exc:invalid.append({'dataset':'restaurants','row':i+1,'id':rid,'reason':str(exc)})
    for i,d in enumerate(ds):
        did=str(d.get('id',''));rid=str(d.get('restaurant_id',''));dish_counts[rid]+=1
        try:
            if rid not in rest_ids:raise ValueError(f'unknown restaurant_id {rid}')
            if d.get('veg_type') not in {'veg','egg','nonveg'}:raise ValueError('veg_type must be veg, egg, or nonveg')
            if not isinstance(d.get('jain_friendly'),bool):raise ValueError('jain_friendly must be boolean')
            if not 0<=int(d['spice_level'])<=5:raise ValueError('spice_level must be 0–5')
            if not math.isfinite(float(d['price'])) or float(d['price'])<=0:raise ValueError('price must be positive and finite')
            if not 0<=float(d['rating'])<=5:raise ValueError('rating must be 0–5')
            if int(d['prep_minutes'])<=0:raise ValueError('prep_minutes must be positive')
            if not isinstance(d.get('allergens'),list) or any(not isinstance(x,str) or not x.strip() for x in d['allergens']):raise ValueError('allergens must be a list of non-empty strings')
        except (ValueError,TypeError,KeyError) as exc:invalid.append({'dataset':'dishes','row':i+1,'id':did,'reason':str(exc)})
    wrong_counts=[{'restaurant_id':rid,'dish_count':dish_counts.get(rid,0)} for rid in sorted(rest_ids) if dish_counts.get(rid,0)!=25]
    if wrong_counts:errors.append(f'{len(wrong_counts)} restaurants do not have exactly 25 dishes')
    for dataset,records in [('restaurants',rs),('dishes',ds)]:
        csv_path=root/f'{dataset}.csv'
        if csv_path.exists():
            with csv_path.open(encoding='utf-8-sig',newline='') as stream:csv_rows=list(csv.DictReader(stream))
            if len(csv_rows)!=len(records):errors.append(f'{dataset}.csv has {len(csv_rows)} rows but JSON has {len(records)}')
            json_ids={str(row.get('id')) for row in records};csv_ids={str(row.get('id')) for row in csv_rows}
            if json_ids!=csv_ids:errors.append(f'{dataset}.csv IDs do not match JSON IDs')
            csv_ids_list=[str(row.get('id','')).strip() for row in csv_rows]
            repeated_csv_ids=sorted(key for key,count in Counter(csv_ids_list).items() if not key or count>1)
            if repeated_csv_ids:errors.append(f'{dataset}.csv duplicate or empty IDs: {repeated_csv_ids[:20]}')
            json_by_id={str(row['id']):row for row in records}
            csv_mismatches=[]
            for row_number,row in enumerate(csv_rows,1):
                try:normalized=_normalize_csv_record(row,RESTAURANT_FIELDS if dataset=='restaurants' else DISH_FIELDS)
                except (ValueError,TypeError) as exc:
                    csv_mismatches.append({'row':row_number,'id':row.get('id'),'reason':str(exc)});continue
                expected=json_by_id.get(str(row.get('id')))
                if expected is not None:
                    differing=[field for field,value in normalized.items() if expected.get(field)!=value]
                    if differing:csv_mismatches.append({'row':row_number,'id':row.get('id'),'fields':differing})
            if csv_mismatches:errors.append(f'{dataset}.csv values do not match JSON for {len(csv_mismatches)} records')
    errors.extend(f'{label} duplicate or empty IDs: {ids[:20]}' for label,ids in duplicates.items() if ids)
    if missing:errors.append(f'{len(missing)} required fields are missing')
    if invalid:errors.append(f'{len(invalid)} records have invalid fields or relationships')
    return {'validation_status':'PASS' if not errors else 'FAIL','restaurants':len(rs),'dishes':len(ds),'restaurants_with_25_dishes':len(rest_ids)-len(wrong_counts),'cities':sorted({str(r.get('city')) for r in rs if r.get('city')}),'duplicate_ids':duplicates,'invalid_records':invalid,'missing_fields':missing,'restaurant_dish_count_issues':wrong_counts,'errors':errors}

def main()->int:
    parser=argparse.ArgumentParser(description='Validate the official Twiggy restaurant and dish data before import.')
    parser.add_argument('--data-dir',type=Path,default=Path(__file__).resolve().parents[2]/'data')
    parser.add_argument('--report',type=Path,default=Path('dataset-validation-report.json'))
    args=parser.parse_args();report=validate_dataset(args.data_dir)
    args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2));return 0 if report['validation_status']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
