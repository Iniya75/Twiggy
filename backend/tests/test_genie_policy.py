import asyncio, os, uuid
from types import SimpleNamespace
import bcrypt
import pytest
from google.genai import types
os.environ['MYSQL_HOST']=''
from app.genie import TOOL_SCHEMAS, _explicit_confirmation, _extract_constraints, run_genie, stream_final_reply
from app.main import conn, token

def test_confirmation_requires_clear_order_language():
    assert _explicit_confirmation('Yes, place the order')
    assert _explicit_confirmation('Confirm order')
    assert not _explicit_confirmation('Okay')
    assert not _explicit_confirmation('Looks good')
    assert _explicit_confirmation('ஆம், ஆர்டரை உறுதி செய்')
    assert _explicit_confirmation('हाँ, ऑर्डर पक्का करो')

def test_agent_declares_existing_mcp_tool_contracts():
    names={tool['name'] for tool in TOOL_SCHEMAS}
    assert {'search_restaurants','get_menu','search_dishes','get_cart','add_to_cart','remove_from_cart','preview_order','confirm_order'} <= names
    assert 'update_cart_quantity' in names

def test_request_constraints_are_extracted_deterministically():
    result=_extract_constraints('Find spicy vegetarian food under ₹300, without peanuts, delivered in 30 minutes')
    assert result['budget']==300
    assert result['max_eta']==30
    assert result['spice_min']==3
    assert result['allergens']==['peanut']
    assert _extract_constraints('எனக்கு வேர்க்கடலை அலர்ஜி')['allergens']==['peanut']
    assert _extract_constraints('मुझे मूंगफली से एलर्जी है')['allergens']==['peanut']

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
        assert all(x['result']['veg_type']=='veg' for x in state['tool_results'][0]['result'])
        assert 'safe dishes' in text
    finally:
        with conn() as c:c.execute('DELETE FROM agent_messages WHERE conversation_id=?',(cid,));c.execute('DELETE FROM agent_conversations WHERE id=?',(cid,));c.execute('DELETE FROM users WHERE id=?',(uid,))
