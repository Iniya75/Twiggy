import os
import uuid
import pytest
os.environ.setdefault('ORDER_SIMULATOR_ENABLED','false')
os.environ['MYSQL_HOST']=''  # Unit tests use the isolated SQLite adapter; MySQL integration requires Compose.
from fastapi.testclient import TestClient
from app.main import app
from app.guardrails import validate_dish

@pytest.fixture(scope='module')
def client():
    with TestClient(app,base_url='http://localhost:8000') as c:yield c

def test_diet_and_allergen_rules():
    d={'veg_type':'egg','jain_friendly':False,'allergens':['peanuts']}
    assert not validate_dish(d,'veg',[])[0]
    assert not validate_dish(d,'jain',[])[0]
    assert not validate_dish(d,'eggetarian',['peanut'])[0]
    assert validate_dish(d,'eggetarian',[])[0]

def test_auth_catalog_cart_and_replay(client):
    email=f'{uuid.uuid4()}@example.test'
    password='test-pass-123'
    user=client.post('/api/auth/signup',json={'name':' Test ','email':f' {email.upper()} ','password':password,'city':'Bengaluru','diet':'veg','allergens':[],'budget':2000})
    assert user.status_code==200
    logged_in=client.post('/api/auth/login',json={'email':email.upper(),'password':password})
    assert logged_in.status_code==200
    assert logged_in.json()['user']['id']==user.json()['user']['id']
    assert client.get('/api/auth/me',headers={'Authorization':'Bearer '+logged_in.json()['token']}).json()['email']==email
    assert client.post('/api/auth/login',json={'email':email,'password':'incorrect-pass'}).status_code==401
    duplicate=client.post('/api/auth/signup',json={'name':'Test Again','email':email,'password':password,'city':'Bengaluru','diet':'veg','allergens':[]})
    assert duplicate.status_code==409
    h={'Authorization':'Bearer '+user.json()['token']}
    address={'label':'Home','full_name':'Test','phone':'9876543210','house':'12A','street':'Test Street','area':'Indiranagar','city':'Bengaluru','state':'Karnataka','pincode':'560038','is_default':True}
    assert client.post('/api/profile/addresses',headers=h,json=address).status_code==200
    assert len(client.get('/api/restaurants/R001/menu').json())==25
    dish=next(x for x in client.get('/api/restaurants/R001/menu').json() if x['jain_friendly'] and not x['allergens'])
    assert client.post('/api/cart/items',headers=h,json={'dish_id':dish['id'],'quantity':1}).status_code==200
    too_many=client.patch(f"/api/cart/items/{dish['id']}",headers=h,json={'dish_id':dish['id'],'quantity':20})
    assert too_many.status_code==422
    assert client.get('/api/cart',headers=h).json()['items'][0]['quantity']==1
    preview=client.post('/api/orders/preview',headers=h,json={'payment_method':'COD'}).json()
    placed=client.post('/api/orders',headers=h,json={'confirmation_id':preview['confirmation_id']})
    assert placed.status_code==200
    assert client.post('/api/orders',headers=h,json={'confirmation_id':preview['confirmation_id']}).status_code>=400
    assert client.post(f"/api/orders/{placed.json()['order_id']}/cancel",headers=h).status_code==200

def test_eta_and_address_scope(client):
    eta=client.get('/api/restaurants/R001/eta?city=Bengaluru').json()
    assert eta['fallback_used'] and eta['total_eta_minutes']==eta['prep_minutes']+eta['travel_minutes']
    user=client.post('/api/eval/token',json={'diet':'veg','allergens':[],'city':'Pune'}).json()
    h={'Authorization':'Bearer '+user['token']}
    address=client.post('/api/profile/addresses',headers=h,json={'label':'Home','full_name':'Eval','phone':'9876543210','house':'5','street':'Test Road','area':'Central','city':'Pune','state':'Maharashtra','pincode':'411001','is_default':True})
    assert address.status_code==200
    assert 'Test Road' in client.get('/api/profile/addresses',headers=h).json()[0]['line1']
    assert client.put('/api/profile',headers=h,json={'allergens':['peanut'],'budget':350}).status_code==200
    assert client.get('/api/profile',headers=h).json()['allergens']==['peanut']
    assert client.put('/api/profile',headers=h,json={'budget':None}).status_code==200
    assert client.get('/api/profile',headers=h).json()['budget'] is None

def test_featured_and_dish_search_use_official_records_and_profile_filters(client):
    featured=client.get('/api/dishes/featured',params={'city':'Bengaluru','limit':8})
    assert featured.status_code==200 and len(featured.json())==8
    assert all(item['restaurant_id'].startswith('R') and item['id'].startswith('D') for item in featured.json())
    searches=client.get('/api/search',params={'q':'dosa','city':'Bengaluru'})
    assert searches.status_code==200 and searches.json()['dishes']
    assert all('dosa' in item['name'].lower() or 'dosa' in item['restaurant_name'].lower() for item in searches.json()['dishes'])
    token=client.post('/api/eval/token',json={'diet':'veg','allergens':['peanut'],'city':'Bengaluru'}).json()['token']
    safe=client.get('/api/search',params={'q':'dosa','city':'Bengaluru'},headers={'Authorization':'Bearer '+token}).json()['dishes']
    assert all(item['veg_type']=='veg' and 'peanut' not in [a.lower() for a in item['allergens']] for item in safe)
    assert client.get('/api/dishes/featured',params={'city':'Atlantis'}).status_code==422

def test_demo_qr_payment_is_repeat_safe_and_tracking_is_explicitly_simulated(client):
    email=f'{uuid.uuid4()}@example.test'
    account=client.post('/api/auth/signup',json={'name':'Demo Payment','email':email,'password':'demo-pass-123','city':'Bengaluru','diet':'veg','allergens':[]}).json()
    h={'Authorization':'Bearer '+account['token']}
    address=client.post('/api/profile/addresses',headers=h,json={'label':'Home','full_name':'Demo Payment','phone':'9876543210','house':'1','street':'Demo Street','area':'Central','city':'Bengaluru','state':'Karnataka','pincode':'560001','is_default':True})
    dish=client.get('/api/restaurants/R001/menu').json()[0]
    assert client.post('/api/cart/items',headers=h,json={'dish_id':dish['id'],'quantity':1}).status_code==200
    preview=client.post('/api/orders/preview',headers=h,json={'address_id':address.json()['id'],'payment_method':'DEMO_QR'}).json()
    order=client.post('/api/orders',headers=h,json={'confirmation_id':preview['confirmation_id']}).json()
    qr=client.get(f"/api/orders/{order['order_id']}/demo-payment",headers=h)
    assert qr.status_code==200 and 'TWIGGY DEMO PAYMENT' in qr.json()['label']
    assert client.post(f"/api/orders/{order['order_id']}/demo-payment/confirm",headers=h,json={'amount':order['total']+1}).status_code==409
    paid=client.post(f"/api/orders/{order['order_id']}/demo-payment/confirm",headers=h,json={'amount':order['total']})
    assert paid.status_code==200 and paid.json()['payment_status']=='DEMO_PAID'
    assert client.post(f"/api/orders/{order['order_id']}/demo-payment/confirm",headers=h,json={'amount':order['total']}).json()['already_confirmed'] is True
    tracking=client.get(f"/api/orders/{order['order_id']}/tracking",headers=h).json()
    assert tracking['simulated'] is True and tracking['delivery_partner'] and tracking['route']['type']=='illustrative'

def test_mcp_streamable_http_and_tool_catalog(client):
    headers={'accept':'application/json, text/event-stream','content-type':'application/json'}
    init=client.post('/mcp/',headers=headers,json={'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'pytest','version':'1'}}})
    assert init.status_code==200
    sid=init.headers['mcp-session-id'];headers['mcp-session-id']=sid
    client.post('/mcp/',headers=headers,json={'jsonrpc':'2.0','method':'notifications/initialized'})
    result=client.post('/mcp/',headers=headers,json={'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}})
    listed=__import__('json').loads(result.text.split('data: ',1)[1])['result']['tools']
    assert result.status_code==200 and len(listed)>=13
    names={tool['name'] for tool in listed}
    assert {'search_restaurants','get_menu','add_to_cart','view_cart','preview_order','place_order','track_order','cancel_order'}<=names
    token=client.post('/api/eval/token',json={'diet':'veg','allergens':[],'city':'Bengaluru'}).json()['token']
    headers['authorization']='Bearer '+token
    called=client.post('/mcp/',headers=headers,json={'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'search_restaurants','arguments':{'city':'Bengaluru'}}})
    assert called.status_code==200
    response=__import__('json').loads(called.text.split('data: ',1)[1])['result']
    assert response.get('structuredContent') or response.get('content')
