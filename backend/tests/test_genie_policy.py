import asyncio, os, uuid
from types import SimpleNamespace
import bcrypt
import pytest
from google.genai import types
os.environ['MYSQL_HOST']=''
from app.genie import TOOL_SCHEMAS, _dispatch, _explicit_confirmation, _explicit_rejection, _extract_constraints, _resolve_exact_recommendation, _understand_and_execute, run_genie, stream_final_reply, detect_language, _system_instruction, _is_contextual_recommendation, _contextual_tool_args
from app.main import conn, token

def test_confirmation_requires_clear_order_language():
    assert _explicit_confirmation('Yes, place the order')
    assert _explicit_confirmation('Confirm order')
    assert not _explicit_confirmation('Okay')
    assert not _explicit_confirmation('Looks good')
    assert _explicit_confirmation('ஆம், ஆர்டரை உறுதி செய்')
    assert _explicit_confirmation('हाँ, ऑर्डर पक्का करो')
    assert _explicit_rejection("No, don't place the order")
    assert _explicit_rejection('வேண்டாம்')
    assert not _explicit_rejection('Yes, place the order')

def test_agent_declares_existing_mcp_tool_contracts():
    names={tool['name'] for tool in TOOL_SCHEMAS}
    assert {'search_restaurants','get_menu','search_dishes','get_cart','add_to_cart','remove_from_cart','preview_order','confirm_order'} <= names
    assert 'update_cart_quantity' in names

def test_request_constraints_are_extracted_deterministically():
    result=_extract_constraints('Find spicy vegetarian food under ₹300, without peanuts, delivered in 30 minutes')
    assert result['max_price']==300
    assert result['max_eta']==30
    assert result['spice_min']==3
    assert result['allergens']==['peanut']
    assert _extract_constraints('Show Chinese restaurants in Chennai')['category']=='Chinese'
    assert _extract_constraints('Find cafes near me')['category']=='Cafe'
    assert _extract_constraints('Keep the order total under ₹300')['budget']==300
    assert _extract_constraints('எனக்கு வேர்க்கடலை அலர்ஜி')['allergens']==['peanut']
    assert _extract_constraints('मुझे मूंगफली से एलर्जी है')['allergens']==['peanut']
    combined=_extract_constraints('Suggest spicy chicken dishes under ₹300')
    assert combined['max_price']==300
    assert combined['spice_min']==3
    assert _extract_constraints('Suggest some South Indian food')['category']=='South Indian'
    assert _extract_constraints('I want a light meal')['category']=='Healthy'
    assert _extract_constraints('Show vegetarian dishes')['diet']=='veg'
    assert _extract_constraints('Show non-vegetarian dishes')['diet']=='nonveg'

def test_hinglish_detection_preserves_existing_languages_and_catalogue_text():
    assert detect_language('Bhai mujhe ek chicken biryani chahiye')=='hi-Latn-IN'
    assert detect_language('Mere cart mein kya hai?')=='hi-Latn-IN'
    assert detect_language('300 rupees ke andar kuch suggest karo')=='hi-Latn-IN'
    assert detect_language('मुझे चिकन बिरयानी चाहिए')=='hi-IN'
    assert detect_language('எனக்கு சிக்கன் பிரியாணி வேண்டும்')=='ta-IN'
    assert detect_language('Add chicken biryani','en-IN')=='en-IN'
    assert detect_language('Show cheaper options','hi-Latn-IN')=='hi-Latn-IN'
    prompt=_system_instruction({'diet':'nonveg','allergens':[],'city':'Bengaluru','budget':None},'hi-Latn-IN')
    assert 'natural Hinglish in Roman/Latin script' in prompt
    assert 'Preserve official dish and restaurant names' in prompt

def test_hinglish_budget_and_light_food_constraints():
    assert _extract_constraints('300 rupees ke andar kuch suggest karo')['max_price']==300
    assert _extract_constraints('Kuch light food suggest karo')['category']=='Healthy'

def test_local_time_and_weather_constraints_are_detected_with_combined_filters():
    constraints=_extract_constraints('Anything under ₹200 suitable for this weather tonight?')
    assert constraints['max_price']==200
    assert constraints['time_of_day']=='night'
    assert _extract_constraints("It's raining, suggest something hot")['weather_condition']=='rainy'
    assert _extract_constraints("It's too hot today. What should I eat now?")['weather_condition']=='hot'
    assert _is_contextual_recommendation('What should I eat now?')
    args=_contextual_tool_args('Suggest spicy chicken under ₹200 for rainy weather',{'city':'Chennai'}, {'max_price':200,'spice_min':3})
    assert args['query']=='chicken' and args['max_price']==200 and args['spice_min']==3
    assert args['weather_condition']=='rainy' and args['use_weather'] is True

def test_contextual_catalogue_filter_uses_real_dish_attributes():
    from app.genie import _matches_contextual_dish
    assert _matches_contextual_dish({'name':'Idli Sambar','restaurant_name':'South Kitchen'},'morning',None)
    assert _matches_contextual_dish({'name':'Quinoa Salad','restaurant_name':'Healthy Cafe'},None,'hot')
    assert _matches_contextual_dish({'name':'Dabeli','restaurant_name':'Street Food'},'evening','rainy')
    assert not _matches_contextual_dish({'name':'Paneer Biryani','restaurant_name':'Indian Kitchen'},'morning','hot')

def test_contextual_recommendation_dispatch_combines_weather_and_catalogue_filters(monkeypatch):
    from app.genie import _dispatch
    seen=[]
    async def fake_mcp_call(name,args,access_token):
        seen.append((name,args))
        if name=='get_local_weather':return {'available':True,'condition':'hot','temperature_c':36,'city':'Bengaluru','location_precision':'city'}
        if name=='search_dishes':return [{'id':'D1','name':'Quinoa Salad','restaurant_id':'R001','restaurant_name':'Healthy Cafe','city':'Bengaluru','price':180,'veg_type':'veg','allergens':[],'spice_level':0,'rating':4.5,'prep_minutes':12}]
        raise AssertionError(name)
    monkeypatch.setattr('app.genie._mcp_call',fake_mcp_call)
    user={'id':'context-weather-user','city':'Bengaluru','diet':'veg','allergens':[],'budget':None}
    result,_=asyncio.run(_dispatch('recommend_contextual_dishes',{'city':'Bengaluru','query':'','category':'','max_price':200,'time_of_day':'evening','use_weather':True},user,'weather-token',None,False,{'city':'Bengaluru','max_price':200,'diet':'veg'}))
    assert [item['id'] for item in result['recommendations']]==['D1']
    assert result['weather']['condition']=='hot'
    assert result['applied_weather_condition']=='hot'
    assert seen[0][0]=='get_local_weather' and seen[1][1]['max_price']==200

def test_group_order_mcp_tools_are_registered_with_owner_and_participant_rules():
    names={tool['name'] for tool in TOOL_SCHEMAS}
    assert {'create_group_order','join_group_order','group_order_summary','add_group_item','set_group_item_quantity','remove_group_item','close_group_order','preview_group_order'}<=names
    prompt=_system_instruction({'diet':'veg','allergens':[],'city':'Bengaluru','budget':None},'en-IN').lower()
    assert 'only the group owner may close the group' in prompt
    assert 'participants cannot approve or place the group' in prompt

def test_genie_group_requests_dispatch_to_authenticated_mcp_tools(monkeypatch):
    seen=[]
    async def fake_mcp_call(name,args,access_token):
        seen.append((name,args,access_token))
        return {'group_id':'G-TEST','items':[],'total':30.0}
    monkeypatch.setattr('app.genie._mcp_call',fake_mcp_call)
    user={'id':'group-agent-user','city':'Bengaluru','diet':'veg','allergens':[],'budget':None}
    result,_=asyncio.run(_dispatch('group_order_summary',{},user,'bearer-token',None,False,{}))
    assert result['group_id']=='G-TEST'
    assert seen==[('group_order_summary',{'group_id':''},'bearer-token')]

def test_order_this_resolves_exact_previous_dish_and_restaurant(monkeypatch):
    seen=[]
    async def fake_mcp_call(name,args,access_token):
        seen.append((name,args))
        if name=='add_to_cart':
            return {'items':[{'id':args['dish_id'],'restaurant_id':'R068','quantity':1,'line_total':184}], 'subtotal':184.0,'delivery_fee':30.0,'tax':9.2,'total':223.2}
        if name=='view_cart':
            return {'items':[{'id':'D1696','restaurant_id':'R068','quantity':1,'line_total':184}], 'subtotal':184.0,'delivery_fee':30.0,'tax':9.2,'total':223.2}
        raise AssertionError(f'Unexpected MCP tool {name}: {args}')
    monkeypatch.setattr('app.genie._mcp_call',fake_mcp_call)
    recommendation={'id':'D1696','dish_id':'D1696','name':'Veg Dum Biryani (Combo)','restaurant_id':'R068','restaurant_name':'Masala Cafe 68','price':184.0,'veg_type':'veg','allergens':[]}
    user={'id':'context-user','city':'Bengaluru','diet':'veg','allergens':[],'budget':300}
    state=asyncio.run(_understand_and_execute({'user':user,'message':'order this','token':'test-token','recommended_dish':recommendation,'constraints':{}}))
    assert ('add_to_cart',{'dish_id':'D1696','quantity':1}) in seen
    assert ('view_cart',{}) in seen
    assert state['recommended_dish']['id']=='D1696'
    assert state['recommended_dish']['restaurant_id']=='R068'
    assert state['recommended_dish']['price']==184.0
    assert 'Masala Cafe 68' in state['response']
    assert 'D1696' not in state['response']
    assert 'Cart total: ₹223.2' in state['response']
    assert 'not final order placement' in state['response']

def test_make_it_two_updates_exact_previous_dish_quantity(monkeypatch):
    seen=[]
    async def fake_mcp_call(name,args,access_token):
        seen.append((name,args))
        if name=='view_cart':
            return {'items':[{'id':'D1696','restaurant_id':'R068','quantity':1,'line_total':184}],'total':223.2}
        if name=='update_cart_quantity':
            return {'items':[{'id':'D1696','restaurant_id':'R068','quantity':2,'line_total':368}],'total':406.4}
        raise AssertionError(f'Unexpected MCP tool {name}: {args}')
    monkeypatch.setattr('app.genie._mcp_call',fake_mcp_call)
    recommendation={'id':'D1696','dish_id':'D1696','name':'Veg Dum Biryani (Combo)','restaurant_id':'R068','restaurant_name':'Masala Cafe 68','price':184.0}
    user={'id':'quantity-user','city':'Bengaluru','diet':'veg','allergens':[],'budget':300}
    state=asyncio.run(_understand_and_execute({'user':user,'message':'Make it two','token':'test-token','recommended_dish':recommendation,'constraints':{}}))
    assert ('view_cart',{}) in seen
    assert ('update_cart_quantity',{'dish_id':'D1696','quantity':2}) in seen
    assert 'quantity 2' in state['response']
    assert state['recommended_dish']['price']==184.0

def test_exact_recommendation_resolves_backend_price_and_restaurant():
    user={'id':'exact-user','city':'Bengaluru','diet':'veg','allergens':[],'budget':300}
    exact=asyncio.run(_resolve_exact_recommendation({'id':'D1696','restaurant_id':'R068','price':184.0},user))
    assert exact['id']=='D1696'
    assert exact['restaurant_id']=='R068'
    assert exact['restaurant_name']=='Masala Cafe 68'
    assert exact['price']==184.0

def test_exact_recommendation_rejects_wrong_restaurant_or_missing_dish():
    user={'id':'exact-user','city':'Bengaluru','diet':'veg','allergens':[],'budget':300}
    wrong=asyncio.run(_resolve_exact_recommendation({'id':'D1696','restaurant_id':'R044','price':184.0},user))
    missing=asyncio.run(_resolve_exact_recommendation({'id':'D999999','restaurant_id':'R068','price':184.0},user))
    assert 'no longer available' in wrong['error'].lower()
    assert 'no longer available' in missing['error'].lower()

def test_exact_recommendation_rejects_closed_restaurant():
    user={'id':'closed-user','city':'Bengaluru','diet':'veg','allergens':[],'budget':300}
    exact=asyncio.run(_resolve_exact_recommendation({'id':'D0301','restaurant_id':'R013','price':100.0},user))
    assert 'currently closed' in exact['error'].lower()

def test_dish_price_limit_is_not_reduced_by_delivery_charges(monkeypatch):
    observed={}
    async def fake_mcp_call(name,args,token):
        observed.update(name=name,args=args)
        return []
    monkeypatch.setattr('app.genie._mcp_call',fake_mcp_call)
    user={'id':'price-limit-test','city':'Chennai','diet':'veg','allergens':[],'budget':None}
    asyncio.run(_dispatch('search_dishes',{'query':'dosa','max_price':180},user,'test-token',None,False,{'city':'Chennai','max_price':150}))
    assert observed=={'name':'search_dishes','args':{'city':'Chennai','query':'dosa','max_price':150,'category':''}}

def test_genie_preview_approval_rejection_and_confirmation(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY','test-only-key')
    seen=[]
    async def fake_mcp_call(name,args,access_token):
        seen.append((name,args))
        if name=='view_cart':return {'items':[],'total':0}
        if name=='preview_order':
            return {'confirmation_id':'c'*32,'preview':{'items':[{'id':'D1','name':'Masala Dosa','quantity':1,'line_total':120}],'subtotal':120,'delivery_fee':30,'tax':6,'total':156,'payment_method':args['payment_method']}}
        if name=='place_order':return {'order_id':'O-APPROVED','status':'PLACED'}
        raise AssertionError(f'Unexpected MCP tool {name}')
    class FakeModels:
        def __init__(self):self.calls=0
        def generate_content(self,**kwargs):
            self.calls+=1
            if self.calls==1:
                part=types.Part(function_call=types.FunctionCall(name='preview_order',args={'payment_method':'DEMO_QR'}))
                return SimpleNamespace(candidates=[SimpleNamespace(content=types.Content(role='model',parts=[part]))])
            return SimpleNamespace(candidates=[SimpleNamespace(content=types.Content(role='model',parts=[types.Part(text='Review the verified total.')]))],text='Review the verified total.')
    class FakeClient:
        def __init__(self,**kwargs):self.models=FakeModels()
        def close(self):pass
    monkeypatch.setattr('app.genie.genai.Client',FakeClient)
    monkeypatch.setattr('app.genie._mcp_call',fake_mcp_call)
    user={'id':'approval-user','city':'Bengaluru','diet':'veg','allergens':[],'budget':None}
    async def exercise():
        preview=await _understand_and_execute({'user':user,'message':'Review this order with demo QR','token':'test-token','constraints':{}})
        rejected=await _understand_and_execute({'user':user,'message':"No, don't place the order.",'token':'test-token','pending_confirmation':preview['pending_confirmation'],'approval':preview['approval'],'constraints':{}})
        confirmed=await _understand_and_execute({'user':user,'message':'Yes, place the order.','token':'test-token','pending_confirmation':preview['pending_confirmation'],'approval':preview['approval'],'constraints':{}})
        return preview,rejected,confirmed
    preview,rejected,confirmed=asyncio.run(exercise())
    assert preview['approval']['status']=='WAITING_FOR_APPROVAL'
    assert preview['approval']['payment_method']=='DEMO_QR'
    assert preview['approval']['preview']['total']==156
    assert rejected['pending_confirmation'] is None
    assert rejected['approval']['status']=='REJECTED'
    assert not any(name=='place_order' for name,_ in seen[:3])
    assert confirmed['approval']['status']=='ORDER_CONFIRMED'
    assert confirmed['approval']['order_id']=='O-APPROVED'

def test_langgraph_orchestrates_real_tool_dispatch_with_stubbed_sdk(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY','test-only-key')
    uid='agent-'+uuid.uuid4().hex
    user={'id':uid,'email':uid+'@example.test','name':'Graph Test','phone':None,'city':'Bengaluru','diet':'veg','allergens':[],'budget':None}
    cid=str(uuid.uuid4())
    with conn() as c:
        c.execute('INSERT INTO users VALUES(?,?,?,?,?,?,?,?,?,?)',(uid,user['email'],bcrypt.hashpw(b'not-used',bcrypt.gensalt()),user['name'],None,user['city'],user['diet'],'[]',None,'2026-01-01T00:00:00+00:00'))
        c.execute('INSERT INTO agent_conversations VALUES(?,?,?,?,?)',(cid,uid,'{}','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00'))
    class FakeModels:
        def __init__(self):self.calls=0
        def generate_content(self,**kwargs):
            self.calls+=1
            if self.calls==1:
                part=types.Part(function_call=types.FunctionCall(name='search_dishes',args={'query':'dosa'}))
                return SimpleNamespace(candidates=[SimpleNamespace(content=types.Content(role='model',parts=[part]))])
            return SimpleNamespace(candidates=[SimpleNamespace(content=types.Content(role='model',parts=[types.Part(text='Found safe dosa dishes.')]))],text='Found safe dosa dishes.')
        def generate_content_stream(self,**kwargs):return [SimpleNamespace(text='Found '),SimpleNamespace(text='safe dishes.')]
    class FakeClient:
        def __init__(self,**kwargs):self.models=FakeModels()
        def close(self):pass
    monkeypatch.setattr('app.genie.genai.Client',FakeClient)
    async def exercise():
        state=await run_genie({'user':user,'conversation_id':cid,'message':'Find spicy vegetarian dosa under ₹300 without peanuts, in 30 minutes','token':token(user)})
        streamed=''.join([chunk async for chunk in stream_final_reply(state)])
        return state,streamed
    try:
        state,text=asyncio.run(exercise())
        assert state['tool_events'][0]['tool']=='search_dishes'
        assert all(x['veg_type']=='veg' for x in state['tool_results'][0]['result'])
        assert 'safe dishes' in text
    finally:
        with conn() as c:c.execute('DELETE FROM agent_messages WHERE conversation_id=?',(cid,));c.execute('DELETE FROM agent_conversations WHERE id=?',(cid,));c.execute('DELETE FROM users WHERE id=?',(uid,))
