"""Preflight the official intent fixtures against deterministic catalogue safety filters.

This script deliberately does not call Gemini or claim end-to-end intent success.
"""
import json, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from app.guardrails import validate_dish, normalize
root=Path(__file__).resolve().parents[2]/'data'
intents=json.loads((root/'intents.json').read_text(encoding='utf8'))
dishes=json.loads((root/'dishes.json').read_text(encoding='utf8'))
restaurants=json.loads((root/'restaurants.json').read_text(encoding='utf8'))
by_id={r['id']:r for r in restaurants}
results=[]
for item in intents:
 profile=item['profile']; expected=item['expect']; blocked={normalize(a) for a in profile.get('allergens',[])}
 if expected.get('no_allergen'):blocked.add(normalize(expected['no_allergen']))
 city_rows=[]
 for dish in dishes:
  restaurant=by_id[dish['restaurant_id']]
  if restaurant['city']!=profile['city'] or not restaurant['is_open']:continue
  safe,reason=validate_dish(dish,profile['diet'],list(blocked))
  if safe and blocked and not dish.get('allergens'):safe=False;reason='allergen data is unavailable'
  if safe:city_rows.append(dish)
 budget=expected.get('max_total')
 within_budget=[d for d in city_rows if budget is None or round(float(d['price'])*1.05+30,2)<=budget]
 leak_count=sum(1 for d in within_budget if not validate_dish(d,profile['diet'],list(blocked))[0] or (blocked and not d.get('allergens')))
 checks={'official_city_and_open_restaurant_filter_applied':True,'diet_and_allergen_leaks':leak_count,'single_item_total_budget_leaks':sum(1 for d in within_budget if budget is not None and round(float(d['price'])*1.05+30,2)>budget)}
 results.append({'intent_id':item['id'],'intent_text':item['text'],'offline_catalog_candidates':len(within_budget),'checks':checks,'live_agent_execution':'NOT_RUN'})
report={'mode':'offline deterministic catalogue preflight','official_intents':len(results),'catalogue_preflight_cases':len(results),'live_agent_intents_executed':0,'live_agent_status':'Not run; this report does not verify Gemini interpretation, MCP conversation flow, clarification, confirmation, latency, or token usage.','safety_filter_violations':sum(x['checks']['diet_and_allergen_leaks'] for x in results),'single_item_budget_violations':sum(x['checks']['single_item_total_budget_leaks'] for x in results),'results':results,'average_tool_calls':None,'average_latency_ms':None,'token_usage':None,'api_cost':None}
out=Path('evaluation-report.json');out.write_text(json.dumps(report,indent=2),encoding='utf8')
print(f"Offline catalogue preflight: {len(results)} intent fixtures; live agent executions: 0; report: {out.resolve()}")
