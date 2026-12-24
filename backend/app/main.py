from __future__ import annotations
import base64, json, os, sqlite3, time, uuid, math, re, asyncio
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Optional
from decimal import Decimal
import bcrypt, jwt
import pymysql
from pymysql.cursors import DictCursor
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Depends, Header, Query
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from .guardrails import validate_dish

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).resolve().parents[1] / "data"
DB = Path(os.getenv("DATABASE_PATH", str(Path(__file__).resolve().parents[1] / "twiggy.db")))
load_dotenv(ROOT / '.env')
SECRET = os.getenv("JWT_SECRET_KEY", "local-development-secret-change-me-32")
from .catalog import CATEGORIES, matches_category, normalize_category
app = FastAPI(title="Twiggy Genie API", version="1.0.0", description="Dataset-backed food commerce and safe ordering API")
app.add_middleware(CORSMiddleware, allow_origins=[os.getenv("FRONTEND_URL", "http://localhost:5173")], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
_simulator_task=None

class DatabaseConnection:
    """Small parameterized-SQL adapter; MySQL is primary and SQLite supports offline development."""
    def __init__(self):
        self.mysql=bool(os.getenv('MYSQL_HOST'))
        if self.mysql:
            self.raw=pymysql.connect(host=os.getenv('MYSQL_HOST'),port=int(os.getenv('MYSQL_PORT','3306')),user=os.getenv('MYSQL_USER','twiggy'),password=os.getenv('MYSQL_PASSWORD',''),database=os.getenv('MYSQL_DATABASE','twiggy_genie'),charset='utf8mb4',cursorclass=DictCursor,autocommit=False,connect_timeout=8,read_timeout=30,write_timeout=30)
        else:
            self.raw=sqlite3.connect(DB,timeout=20);self.raw.row_factory=sqlite3.Row;self.raw.execute('PRAGMA foreign_keys=ON')
    def _sql(self,sql):
        if not self.mysql:return sql
        sql=sql.replace('INSERT OR REPLACE INTO','REPLACE INTO').replace('ON CONFLICT(user_id,dish_id) DO UPDATE SET quantity=quantity+excluded.quantity','ON DUPLICATE KEY UPDATE quantity=quantity+VALUES(quantity)')
        return sql.replace('?','%s')
    def execute(self,sql,args=()):
        if self.mysql:
            cur=self.raw.cursor();cur.execute(self._sql(sql),args);return cur
        return self.raw.execute(sql,args)
    def executemany(self,sql,args):
        if self.mysql:
            cur=self.raw.cursor();cur.executemany(self._sql(sql),args);return cur
        return self.raw.executemany(sql,args)
    def executescript(self,sql):
        if self.mysql:
            cur=self.raw.cursor()
            for statement in sql.split(';'):
                if statement.strip():cur.execute(statement)
            return cur
        return self.raw.executescript(sql)
    def __enter__(self):return self
    def __exit__(self,kind,error,tb):
        try:
            if kind is None:self.raw.commit()
            else:self.raw.rollback()
        finally:self.raw.close()
def conn():return DatabaseConnection()
def init_db():
    if not os.getenv('MYSQL_HOST'):DB.parent.mkdir(parents=True,exist_ok=True)
    with conn() as c:
        if c.mysql:
            c.executescript('''CREATE TABLE IF NOT EXISTS users(id VARCHAR(64) PRIMARY KEY,email VARCHAR(255) UNIQUE NOT NULL,password VARBINARY(255) NOT NULL,name VARCHAR(255) NOT NULL,phone VARCHAR(64),city VARCHAR(64) NOT NULL,diet VARCHAR(32) NOT NULL,allergens JSON NOT NULL,budget DECIMAL(10,2),created VARCHAR(40) NOT NULL) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS restaurants(id VARCHAR(16) PRIMARY KEY,name VARCHAR(255),city VARCHAR(64),cuisine VARCHAR(128),description TEXT,lat DOUBLE,lng DOUBLE,rating DECIMAL(3,2),open_hours VARCHAR(64),is_open TINYINT(1),price_band INT,INDEX idx_rest_city(city),INDEX idx_rest_name(name)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS dishes(id VARCHAR(16) PRIMARY KEY,restaurant_id VARCHAR(16) NOT NULL,name VARCHAR(255),veg_type VARCHAR(16),jain_friendly TINYINT(1),spice_level INT,allergens JSON,price DECIMAL(10,2),prep_minutes INT,rating DECIMAL(3,2),INDEX idx_dish_restaurant(restaurant_id),INDEX idx_dish_name(name),CONSTRAINT fk_dish_restaurant FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS carts(user_id VARCHAR(64) PRIMARY KEY,restaurant_id VARCHAR(16),CONSTRAINT fk_cart_user FOREIGN KEY(user_id) REFERENCES users(id),CONSTRAINT fk_cart_restaurant FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS cart_items(user_id VARCHAR(64),dish_id VARCHAR(16),quantity INT,PRIMARY KEY(user_id,dish_id),CONSTRAINT fk_cart_item_user FOREIGN KEY(user_id) REFERENCES users(id),CONSTRAINT fk_cart_item_dish FOREIGN KEY(dish_id) REFERENCES dishes(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS orders(id VARCHAR(64) PRIMARY KEY,user_id VARCHAR(64) NOT NULL,status VARCHAR(32),total DECIMAL(10,2),items JSON,restaurant_id VARCHAR(16),created VARCHAR(40),payment_method VARCHAR(24) DEFAULT 'COD',payment_status VARCHAR(24) DEFAULT 'PENDING_COD',address_id VARCHAR(64),address_snapshot JSON,delivery_partner VARCHAR(128),delivery_phone VARCHAR(32),tracking_step INT DEFAULT 0,demo_paid_at VARCHAR(40),INDEX idx_order_user_created(user_id,created),CONSTRAINT fk_order_user FOREIGN KEY(user_id) REFERENCES users(id),CONSTRAINT fk_order_restaurant FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS order_confirmations(id CHAR(32) PRIMARY KEY,user_id VARCHAR(64),fingerprint TEXT,expires DOUBLE,used TINYINT(1) DEFAULT 0,INDEX idx_confirmation_owner(user_id),CONSTRAINT fk_confirmation_user FOREIGN KEY(user_id) REFERENCES users(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS order_status_history(id BIGINT AUTO_INCREMENT PRIMARY KEY,order_id VARCHAR(64),status VARCHAR(32),created VARCHAR(40),INDEX idx_history_order(order_id,id),CONSTRAINT fk_history_order FOREIGN KEY(order_id) REFERENCES orders(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS user_addresses(id VARCHAR(64) PRIMARY KEY,user_id VARCHAR(64),label VARCHAR(128) NOT NULL,line1 VARCHAR(512) NOT NULL,city VARCHAR(64) NOT NULL,lat DOUBLE,lng DOUBLE,is_default TINYINT(1) DEFAULT 0,full_name VARCHAR(128),phone VARCHAR(32),house VARCHAR(128),street VARCHAR(255),area VARCHAR(255),landmark VARCHAR(255),state VARCHAR(128),pincode VARCHAR(12),INDEX idx_address_user(user_id),CONSTRAINT fk_address_user FOREIGN KEY(user_id) REFERENCES users(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            CREATE TABLE IF NOT EXISTS user_preferences(user_id VARCHAR(64) PRIMARY KEY,diet VARCHAR(32) NOT NULL,allergens JSON NOT NULL,budget DECIMAL(10,2),CONSTRAINT fk_preferences_user FOREIGN KEY(user_id) REFERENCES users(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;''')
            c.execute('CREATE TABLE IF NOT EXISTS agent_conversations(id VARCHAR(64) PRIMARY KEY,user_id VARCHAR(64) NOT NULL,state JSON,created VARCHAR(40),updated VARCHAR(40),INDEX idx_agent_conv_user(user_id,updated),CONSTRAINT fk_agent_conv_user FOREIGN KEY(user_id) REFERENCES users(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4')
            c.execute('CREATE TABLE IF NOT EXISTS agent_messages(id VARCHAR(64) PRIMARY KEY,conversation_id VARCHAR(64) NOT NULL,role VARCHAR(16) NOT NULL,content TEXT NOT NULL,tool_events JSON,created VARCHAR(40),INDEX idx_agent_msg_conversation(conversation_id,created),CONSTRAINT fk_agent_message_conv FOREIGN KEY(conversation_id) REFERENCES agent_conversations(id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4')
        else:c.executescript('''CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,password BLOB NOT NULL,name TEXT NOT NULL,phone TEXT,city TEXT NOT NULL,diet TEXT NOT NULL,allergens TEXT NOT NULL,budget REAL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS restaurants(id TEXT PRIMARY KEY,name TEXT,city TEXT,cuisine TEXT,description TEXT,lat REAL,lng REAL,rating REAL,open_hours TEXT,is_open INTEGER,price_band INTEGER);
        CREATE TABLE IF NOT EXISTS dishes(id TEXT PRIMARY KEY,restaurant_id TEXT REFERENCES restaurants(id),name TEXT,veg_type TEXT,jain_friendly INTEGER,spice_level INTEGER,allergens TEXT,price REAL,prep_minutes INTEGER,rating REAL);
        CREATE TABLE IF NOT EXISTS carts(user_id TEXT PRIMARY KEY REFERENCES users(id),restaurant_id TEXT REFERENCES restaurants(id));
        CREATE TABLE IF NOT EXISTS cart_items(user_id TEXT REFERENCES users(id),dish_id TEXT REFERENCES dishes(id),quantity INTEGER,PRIMARY KEY(user_id,dish_id));
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),status TEXT,total REAL,items TEXT,restaurant_id TEXT,created TEXT,payment_method TEXT DEFAULT 'COD',payment_status TEXT DEFAULT 'PENDING_COD',address_id TEXT,address_snapshot TEXT,delivery_partner TEXT,delivery_phone TEXT,tracking_step INTEGER DEFAULT 0,demo_paid_at TEXT);
        CREATE TABLE IF NOT EXISTS order_confirmations(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),fingerprint TEXT,expires REAL,used INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS order_status_history(id INTEGER PRIMARY KEY AUTOINCREMENT,order_id TEXT,status TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS user_addresses(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),label TEXT NOT NULL,line1 TEXT NOT NULL,city TEXT NOT NULL,lat REAL,lng REAL,is_default INTEGER DEFAULT 0,full_name TEXT,phone TEXT,house TEXT,street TEXT,area TEXT,landmark TEXT,state TEXT,pincode TEXT);
        CREATE TABLE IF NOT EXISTS user_preferences(user_id TEXT PRIMARY KEY REFERENCES users(id),diet TEXT NOT NULL,allergens TEXT NOT NULL,budget REAL);
        CREATE TABLE IF NOT EXISTS agent_conversations(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),state TEXT,created TEXT,updated TEXT);
        CREATE TABLE IF NOT EXISTS agent_messages(id TEXT PRIMARY KEY,conversation_id TEXT NOT NULL REFERENCES agent_conversations(id),role TEXT NOT NULL,content TEXT NOT NULL,tool_events TEXT,created TEXT);''')
        _migrate_schema(c)
    return seed_data()

def _migrate_schema(c):
    columns={
        'orders':{'payment_method':"VARCHAR(24) DEFAULT 'COD'",'payment_status':"VARCHAR(24) DEFAULT 'PENDING_COD'",'address_id':'VARCHAR(64)','address_snapshot':'TEXT','delivery_partner':'VARCHAR(128)','delivery_phone':'VARCHAR(32)','tracking_step':'INTEGER DEFAULT 0','demo_paid_at':'VARCHAR(40)'},
        'user_addresses':{'full_name':'VARCHAR(128)','phone':'VARCHAR(32)','house':'VARCHAR(128)','street':'VARCHAR(255)','area':'VARCHAR(255)','landmark':'VARCHAR(255)','state':'VARCHAR(128)','pincode':'VARCHAR(12)'},
    }
    for table,definitions in columns.items():
        if c.mysql:
            existing={row['Field'] for row in c.execute(f'SHOW COLUMNS FROM {table}').fetchall()}
        else:
            existing={row['name'] for row in c.execute(f'PRAGMA table_info({table})').fetchall()}
        for column,definition in definitions.items():
            if column not in existing:c.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
def seed_data():
    rp,dp=DATA/'restaurants.json',DATA/'dishes.json'
    if not rp.exists(): return
    from .scripts.validate_dataset import validate_dataset
    validation=validate_dataset(DATA)
    if validation['validation_status']!='PASS':raise RuntimeError('Official dataset validation failed: '+json.dumps(validation['errors']))
    rs=json.loads(rp.read_text(encoding='utf8')); ds=json.loads(dp.read_text(encoding='utf8'))
    with conn() as c:
        if c.mysql:
            c.executemany('INSERT INTO restaurants VALUES(?,?,?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE name=VALUES(name),city=VALUES(city),cuisine=VALUES(cuisine),description=VALUES(description),lat=VALUES(lat),lng=VALUES(lng),rating=VALUES(rating),open_hours=VALUES(open_hours),is_open=VALUES(is_open),price_band=VALUES(price_band)',[(x['id'],x['name'],x['city'],x['cuisine'],x['description'],x['lat'],x['lng'],x['rating'],x['open_hours'],int(x['is_open']),x['price_band']) for x in rs])
            c.executemany('INSERT INTO dishes VALUES(?,?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE restaurant_id=VALUES(restaurant_id),name=VALUES(name),veg_type=VALUES(veg_type),jain_friendly=VALUES(jain_friendly),spice_level=VALUES(spice_level),allergens=VALUES(allergens),price=VALUES(price),prep_minutes=VALUES(prep_minutes),rating=VALUES(rating)',[(x['id'],x['restaurant_id'],x['name'],x['veg_type'],int(x['jain_friendly']),x['spice_level'],json.dumps(x['allergens']),x['price'],x['prep_minutes'],x['rating']) for x in ds])
        else:
            c.executemany('INSERT OR REPLACE INTO restaurants VALUES(?,?,?,?,?,?,?,?,?,?,?)',[(x['id'],x['name'],x['city'],x['cuisine'],x['description'],x['lat'],x['lng'],x['rating'],x['open_hours'],int(x['is_open']),x['price_band']) for x in rs])
            c.executemany('INSERT OR REPLACE INTO dishes VALUES(?,?,?,?,?,?,?,?,?,?)',[(x['id'],x['restaurant_id'],x['name'],x['veg_type'],int(x['jain_friendly']),x['spice_level'],json.dumps(x['allergens']),x['price'],x['prep_minutes'],x['rating']) for x in ds])
        db_restaurants=c.execute('SELECT COUNT(*) n FROM restaurants').fetchone()['n']
        db_dishes=c.execute('SELECT COUNT(*) n FROM dishes').fetchone()['n']
        if db_restaurants!=len(rs) or db_dishes!=len(ds):raise RuntimeError(f'Dataset import count mismatch: database has {db_restaurants} restaurants and {db_dishes} dishes; expected {len(rs)} and {len(ds)}')
    return {'validation':validation,'database_counts':{'restaurants':db_restaurants,'dishes':db_dishes},'status':'PASS'}
def rowdict(x):
    if not x:return None
    d=dict(x)
    for key,value in tuple(d.items()):
        if isinstance(value,Decimal):d[key]=float(value)
    if 'allergens' in d and isinstance(d['allergens'],str):d['allergens']=json.loads(d['allergens'])
    if 'is_open' in d:d['is_open']=bool(d['is_open'])
    if 'jain_friendly' in d:d['jain_friendly']=bool(d['jain_friendly'])
    return d
@app.on_event('startup')
def startup():
    global _simulator_task
    init_db()
    if os.getenv('ORDER_SIMULATOR_ENABLED','true').lower()=='true':_simulator_task=asyncio.get_running_loop().create_task(order_simulator())
@app.on_event('shutdown')
async def shutdown():
    if _simulator_task:
        _simulator_task.cancel()
        try: await _simulator_task
        except asyncio.CancelledError: pass
def token(user): return jwt.encode({'sub':user['id'],'exp':datetime.now(timezone.utc)+timedelta(minutes=int(os.getenv('ACCESS_TOKEN_EXPIRE_MINUTES','720')))},SECRET,algorithm='HS256')
def current(authorization: Optional[str]=Header(None)):
    if not authorization or not authorization.startswith('Bearer '):raise HTTPException(401,'Bearer token required')
    try: uid=jwt.decode(authorization[7:],SECRET,algorithms=['HS256'])['sub']
    except jwt.PyJWTError:raise HTTPException(401,'Invalid or expired token')
    with conn() as c:u=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
    if not u:raise HTTPException(401,'User not found')
    d=rowdict(u)
    if isinstance(d.get('allergens'),str):d['allergens']=json.loads(d['allergens'])
    return d
class Signup(BaseModel): name:str; email:str; password:str=Field(min_length=8); city:str; diet:str='veg'; allergens:list[str]=[]; budget:Optional[float]=None; phone:Optional[str]=None
class Eval(BaseModel): diet:str; allergens:list[str]=[]; city:str; budget:Optional[float]=None
class Login(BaseModel): email:str; password:str
class Item(BaseModel): dish_id:str; quantity:int=Field(ge=1,le=20)
class ConfirmOrder(BaseModel): confirmation_id:str
class Profile(BaseModel): name:Optional[str]=None; city:Optional[str]=None; diet:Optional[str]=None; allergens:Optional[list[str]]=None; budget:Optional[float]=None; phone:Optional[str]=None
class AddressIn(BaseModel): label:str='Home'; full_name:str; phone:str; house:str; street:str; area:str; landmark:Optional[str]=None; city:str; state:str; pincode:str; lat:Optional[float]=None; lng:Optional[float]=None; is_default:bool=False
class PreviewOrderIn(BaseModel): address_id:Optional[str]=None; payment_method:str=Field(default='COD',pattern='^(COD|DEMO_QR)$')
class DemoPaymentIn(BaseModel): amount:float=Field(gt=0)
class GenieChatIn(BaseModel): message:str=Field(min_length=1,max_length=4000); conversation_id:Optional[str]=None; language:str='en-IN'
@app.get('/health')
def health():return {'status':'ok'}
@app.get('/health/ready')
async def ready():
    try:
        with conn() as c:c.execute('SELECT 1').fetchone()
        if os.getenv('REDIS_URL'):
            from redis.asyncio import Redis
            client=Redis.from_url(os.getenv('REDIS_URL'),socket_connect_timeout=2,socket_timeout=2)
            await client.ping();await client.aclose()
        return {'status':'ready','database':'connected','redis':'connected' if os.getenv('REDIS_URL') else 'not configured'}
    except Exception as e:raise HTTPException(503,'A required backing service is unavailable: '+type(e).__name__)
@app.post('/api/auth/signup')
def signup(x:Signup):
    email=x.email.strip().lower();name=x.name.strip()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email):raise HTTPException(422,'Enter a valid email address')
    if not name:raise HTTPException(422,'Name is required')
    uid=str(uuid.uuid4()); pw=bcrypt.hashpw(x.password.encode(),bcrypt.gensalt())
    try:
        with conn() as c:c.execute('INSERT INTO users VALUES(?,?,?,?,?,?,?,?,?,?)',(uid,email,pw,name,x.phone,x.city,x.diet,json.dumps(x.allergens),x.budget,datetime.now(timezone.utc).isoformat()))
    except (sqlite3.IntegrityError,pymysql.err.IntegrityError):raise HTTPException(409,'Email already registered')
    u={'id':uid,'email':email,'name':name,'city':x.city,'diet':x.diet,'allergens':x.allergens,'budget':x.budget};return {'token':token(u),'user':u}
@app.post('/api/auth/login')
def login(x:Login):
    email=x.email.strip().lower()
    with conn() as c:u=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
    if not u or not bcrypt.checkpw(x.password.encode(),u['password']):raise HTTPException(401,'Incorrect email or password')
    d=dict(u);d['allergens']=json.loads(d['allergens']);return {'token':token(d),'user':{k:d[k] for k in ['id','email','name','city','diet','allergens','budget']}}
@app.post('/api/eval/token')
def eval_token(x:Eval):
    uid='eval-'+str(uuid.uuid4()); email=uid+'@example.invalid'; pw=bcrypt.hashpw(uuid.uuid4().hex.encode(),bcrypt.gensalt())
    with conn() as c:c.execute('INSERT INTO users VALUES(?,?,?,?,?,?,?,?,?,?)',(uid,email,pw,'Evaluation User',None,x.city,x.diet,json.dumps(x.allergens),x.budget,datetime.now(timezone.utc).isoformat()))
    return {'token':token({'id':uid})}
@app.get('/api/auth/me')
@app.get('/api/profile')
def me(u=Depends(current)):return {k:u[k] for k in ['id','email','name','city','diet','allergens','budget','phone']}
@app.put('/api/profile')
def update_profile(x:Profile,u=Depends(current)):
    vals=x.model_dump(exclude_unset=True)
    with conn() as c:
        for k,v in vals.items():c.execute(f'UPDATE users SET {k}=? WHERE id=?',(json.dumps(v) if k=='allergens' else v,u['id']))
    return {'ok':True}
@app.get('/api/profile/addresses')
def addresses(u=Depends(current)):
    with conn() as c:return [dict(x) for x in c.execute('SELECT id,label,line1,city,lat,lng,is_default,full_name,phone,house,street,area,landmark,state,pincode FROM user_addresses WHERE user_id=? ORDER BY is_default DESC',(u['id'],))]
@app.post('/api/profile/addresses')
def add_address(x:AddressIn,u=Depends(current)):
    validate_address(x)
    aid=str(uuid.uuid4())
    line1=', '.join(v for v in [x.house,x.street,x.area,x.landmark] if v)
    with conn() as c:
        make_default=x.is_default or not c.execute('SELECT id FROM user_addresses WHERE user_id=?',(u['id'],)).fetchone()
        if make_default:c.execute('UPDATE user_addresses SET is_default=0 WHERE user_id=?',(u['id'],))
        c.execute('INSERT INTO user_addresses(id,user_id,label,line1,city,lat,lng,is_default,full_name,phone,house,street,area,landmark,state,pincode) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(aid,u['id'],x.label,line1,x.city,x.lat,x.lng,int(make_default),x.full_name.strip(),x.phone.strip(),x.house.strip(),x.street.strip(),x.area.strip(),x.landmark,x.state.strip(),x.pincode))
        if make_default:c.execute('UPDATE users SET city=? WHERE id=?',(x.city,u['id']))
    return {'id':aid,**x.model_dump(),'line1':line1,'is_default':make_default}
def validate_address(x):
    if x.city not in CITY_CENTERS:raise HTTPException(422,'Choose one of the supported delivery cities')
    if not re.fullmatch(r'\+?[0-9]{10,15}',x.phone.strip()):raise HTTPException(422,'Enter a valid phone number')
    if not re.fullmatch(r'[0-9]{6}',x.pincode.strip()):raise HTTPException(422,'Enter a six-digit PIN code')
    if not all(v.strip() for v in [x.full_name,x.house,x.street,x.area,x.state]):raise HTTPException(422,'Complete the name, house, street, area, and state fields')
@app.put('/api/profile/addresses/{aid}')
def edit_address(aid:str,x:AddressIn,u=Depends(current)):
    validate_address(x);line1=', '.join(v for v in [x.house,x.street,x.area,x.landmark] if v)
    with conn() as c:
        owned=c.execute('SELECT id FROM user_addresses WHERE id=? AND user_id=?',(aid,u['id'])).fetchone()
        if not owned:raise HTTPException(404,'Address not found')
        if x.is_default:c.execute('UPDATE user_addresses SET is_default=0 WHERE user_id=?',(u['id'],))
        c.execute('UPDATE user_addresses SET label=?,line1=?,city=?,lat=?,lng=?,is_default=?,full_name=?,phone=?,house=?,street=?,area=?,landmark=?,state=?,pincode=? WHERE id=? AND user_id=?',(x.label,line1,x.city,x.lat,x.lng,int(x.is_default),x.full_name.strip(),x.phone.strip(),x.house.strip(),x.street.strip(),x.area.strip(),x.landmark,x.state.strip(),x.pincode,aid,u['id']))
        if x.is_default:c.execute('UPDATE users SET city=? WHERE id=?',(x.city,u['id']))
    return {'id':aid,**x.model_dump(),'line1':line1}
@app.post('/api/profile/addresses/{aid}/default')
def set_default_address(aid:str,u=Depends(current)):
    with conn() as c:
        address=c.execute('SELECT city FROM user_addresses WHERE id=? AND user_id=?',(aid,u['id'])).fetchone()
        if not address:raise HTTPException(404,'Address not found')
        c.execute('UPDATE user_addresses SET is_default=0 WHERE user_id=?',(u['id'],));c.execute('UPDATE user_addresses SET is_default=1 WHERE id=? AND user_id=?',(aid,u['id']));c.execute('UPDATE users SET city=? WHERE id=?',(address['city'],u['id']))
    return {'ok':True,'city':address['city']}
@app.delete('/api/profile/addresses/{aid}')
def remove_address(aid:str,u=Depends(current)):
    with conn() as c:
        cur=c.execute('DELETE FROM user_addresses WHERE id=? AND user_id=?',(aid,u['id']))
        if not cur.rowcount:raise HTTPException(404,'Address not found')
        remaining=c.execute('SELECT id,city FROM user_addresses WHERE user_id=? ORDER BY is_default DESC',(u['id'],)).fetchall()
        if remaining and not any(row['is_default'] for row in remaining):
            c.execute('UPDATE user_addresses SET is_default=1 WHERE id=?',(remaining[0]['id'],));c.execute('UPDATE users SET city=? WHERE id=?',(remaining[0]['city'],u['id']))
    return {'ok':True}
@app.get('/api/restaurants')
def restaurants(city:Optional[str]=None,cuisine:Optional[str]=None,q:Optional[str]=None,min_rating:float=0,available:Optional[bool]=None,limit:int=100,offset:int=0):
    sql='SELECT * FROM restaurants WHERE rating>=?';args=[min_rating]
    for col,val in [('city',city),('cuisine',cuisine)]:
        if val:sql+=f' AND lower({col})=lower(?)';args.append(val)
    if q:sql+=' AND (lower(name) LIKE ? OR lower(cuisine) LIKE ?)';args.extend(['%'+q.lower()+'%','%'+q.lower()+'%'])
    if available is not None:sql+=' AND is_open=?';args.append(int(available))
    sql+=' ORDER BY rating DESC LIMIT ? OFFSET ?';args +=[min(limit,200),offset]
    with conn() as c: results=[rowdict(x) for x in c.execute(sql,args)]
    speed=float(os.getenv('DELIVERY_SPEED_KMH','24'))
    for item in results:
        center=CITY_CENTERS[item['city']]
        item['delivery_eta_minutes']=20+math.ceil(haversine(item['lat'],item['lng'],center[0],center[1])/speed*60)
    return results
@app.get('/api/restaurants/{rid}')
def restaurant(rid:str):
    with conn() as c:r=rowdict(c.execute('SELECT * FROM restaurants WHERE id=?',(rid,)).fetchone())
    if not r:raise HTTPException(404,'Restaurant not found')
    return r
@app.get('/api/restaurants/{rid}/menu')
def menu(rid:str,q:Optional[str]=None,veg_type:Optional[str]=None,jain_friendly:Optional[bool]=None,max_price:Optional[float]=None,spice_level:Optional[int]=None):
    with conn() as c:
        if not c.execute('SELECT id FROM restaurants WHERE id=?',(rid,)).fetchone():raise HTTPException(404,'Restaurant not found')
        sql='SELECT * FROM dishes WHERE restaurant_id=?';a=[rid]
        for col,v in [('veg_type',veg_type),('jain_friendly',None if jain_friendly is None else int(jain_friendly)),('price',max_price),('spice_level',spice_level)]:
            if v is not None:sql+=f' AND {col}=?' if col!='price' else ' AND price<=?';a.append(v)
        if q:sql+=' AND lower(name) LIKE ?';a.append('%'+q.lower()+'%')
        return [rowdict(x) for x in c.execute(sql+' ORDER BY rating DESC',a)]
CITY_CENTERS={'Bengaluru':(12.9716,77.5946),'Mumbai':(19.0760,72.8777),'Delhi':(28.6139,77.2090),'Hyderabad':(17.3850,78.4867),'Chennai':(13.0827,80.2707),'Pune':(18.5204,73.8567)}
def haversine(lat1,lon1,lat2,lon2):
    r=6371; p1,p2=math.radians(lat1),math.radians(lat2); dp=math.radians(lat2-lat1); dl=math.radians(lon2-lon1)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*r*math.asin(math.sqrt(a))
@app.get('/api/cities')
def cities():return list(CITY_CENTERS)
@app.get('/api/dishes')
def browse_dishes(city:str,category:str='All Eats',q:str='',max_price:Optional[float]=None,limit:int=Query(default=24,ge=1,le=60),offset:int=Query(default=0,ge=0),authorization:Optional[str]=Header(None)):
    if city!='All' and city not in CITY_CENTERS:raise HTTPException(422,'Unsupported delivery city')
    if not normalize_category(category):raise HTTPException(422,'Unsupported food category')
    viewer=current(authorization) if authorization else None
    sql='SELECT d.*,r.name restaurant_name,r.city city,r.cuisine cuisine,r.rating restaurant_rating FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE r.is_open=1';args=[]
    if city!='All':sql+=' AND r.city=?';args.append(city)
    if max_price is not None:sql+=' AND d.price<=?';args.append(max_price)
    with conn() as c:rows=[rowdict(x) for x in c.execute(sql+' ORDER BY d.rating DESC,r.rating DESC,d.id',args).fetchall()]
    text=q.strip().lower()
    matched=[d for d in rows if matches_category(d['cuisine'],d['name'],category) and (not text or any(text in str(d[k]).lower() for k in ('name','restaurant_name','cuisine')))]
    safe=[d for d in matched if not viewer or validate_dish(d,viewer['diet'],viewer['allergens'])[0]]
    return {'items':safe[offset:offset+limit],'total':len(safe),'hidden_by_preferences':len(matched)-len(safe)}
@app.get('/api/dishes/featured')
def featured_dishes(city:str,limit:int=Query(default=12,ge=1,le=24),authorization:Optional[str]=Header(None)):
    viewer=current(authorization) if authorization else None
    with conn() as c:rows=c.execute('SELECT d.*,r.name restaurant_name,r.rating restaurant_rating,r.lat restaurant_lat,r.lng restaurant_lng FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE lower(r.city)=lower(?) AND r.is_open=1 ORDER BY d.rating DESC,r.rating DESC,d.id LIMIT 200',(city,)).fetchall()
    center=CITY_CENTERS.get(city)
    if center is None:raise HTTPException(422,'Unsupported delivery city')
    result=[]
    for raw in rows:
        d=rowdict(raw)
        if viewer and not validate_dish(d,viewer['diet'],viewer['allergens'])[0]:continue
        d['delivery_eta_minutes']=d['prep_minutes']+math.ceil(haversine(d['restaurant_lat'],d['restaurant_lng'],center[0],center[1])/float(os.getenv('DELIVERY_SPEED_KMH','24'))*60)
        d['allergen_assessment']='Recorded allergens: '+(', '.join(d['allergens']) if d['allergens'] else 'none listed')+'; cross-contamination information is unavailable.'
        result.append(d)
        if len(result)>=limit:break
    return result
@app.get('/api/search')
def search_catalog(q:str=Query(min_length=1,max_length=120),city:str='Bengaluru',limit:int=Query(default=8,ge=1,le=20),authorization:Optional[str]=Header(None)):
    viewer=current(authorization) if authorization else None
    pattern='%'+q.strip().lower()+'%'
    restaurants_found=restaurants(city=city,q=q,available=True,limit=limit)
    with conn() as c:rows=c.execute('SELECT d.*,r.name restaurant_name,r.rating restaurant_rating,r.lat restaurant_lat,r.lng restaurant_lng FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE lower(r.city)=lower(?) AND r.is_open=1 AND (lower(d.name) LIKE ? OR lower(r.cuisine) LIKE ?) ORDER BY d.rating DESC,r.rating DESC,d.id',(city,pattern,pattern)).fetchall()
    center=CITY_CENTERS.get(city)
    if center is None:raise HTTPException(422,'Unsupported delivery city')
    found=[]
    for raw in rows:
        d=rowdict(raw)
        if viewer and not validate_dish(d,viewer['diet'],viewer['allergens'])[0]:continue
        d['delivery_eta_minutes']=d['prep_minutes']+math.ceil(haversine(d['restaurant_lat'],d['restaurant_lng'],center[0],center[1])/float(os.getenv('DELIVERY_SPEED_KMH','24'))*60)
        found.append(d)
        if len(found)>=limit:break
    return {'restaurants':restaurants_found,'dishes':found}
@app.get('/api/restaurants/{rid}/eta')
def delivery_eta(rid:str,lat:Optional[float]=None,lng:Optional[float]=None,city:Optional[str]=None,dish_id:Optional[str]=None):
    with conn() as c:
        r=c.execute('SELECT * FROM restaurants WHERE id=?',(rid,)).fetchone()
        if not r:raise HTTPException(404,'Restaurant not found')
        prep=20
        if dish_id:
            d=c.execute('SELECT prep_minutes,restaurant_id FROM dishes WHERE id=?',(dish_id,)).fetchone()
            if not d or d['restaurant_id']!=rid:raise HTTPException(404,'Dish not found in this restaurant')
            prep=d['prep_minutes']
    fallback=lat is None or lng is None
    destination=CITY_CENTERS.get(city or r['city']) if fallback else (lat,lng)
    if destination is None:raise HTTPException(422,'Provide delivery coordinates or a supported city for deterministic fallback')
    distance=haversine(r['lat'],r['lng'],destination[0],destination[1]);speed=float(os.getenv('DELIVERY_SPEED_KMH','24'));travel=math.ceil(distance/speed*60)
    return {'prep_minutes':prep,'travel_minutes':travel,'total_eta_minutes':prep+travel,'distance_km':round(distance,2),'fallback_used':fallback,'fallback_city':city or r['city'] if fallback else None}
@app.get('/api/dishes/{did}')
def dish(did:str):
    with conn() as c:d=rowdict(c.execute('SELECT * FROM dishes WHERE id=?',(did,)).fetchone())
    if not d:raise HTTPException(404,'Dish not found')
    return d
def cart_view(uid):
    with conn() as c:
        rows=c.execute('SELECT d.*,ci.quantity,r.name restaurant_name,r.is_open,r.city restaurant_city,r.lat restaurant_lat,r.lng restaurant_lng FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id JOIN restaurants r ON r.id=d.restaurant_id WHERE ci.user_id=?',(uid,)).fetchall()
        user=c.execute('SELECT city FROM users WHERE id=?',(uid,)).fetchone()
    items=[];subtotal=0;eta=0
    for raw in rows:
        d=rowdict(raw);d['line_total']=d['price']*d['quantity'];subtotal+=d['line_total'];center=CITY_CENTERS.get(user['city'] if user else d['restaurant_city'],CITY_CENTERS[d['restaurant_city']]);travel=math.ceil(haversine(d['restaurant_lat'],d['restaurant_lng'],center[0],center[1])/float(os.getenv('DELIVERY_SPEED_KMH','24'))*60);eta=max(eta,d['prep_minutes']+travel);items.append(d)
    fee=0 if subtotal==0 else 30
    return {'items':items,'subtotal':subtotal,'delivery_fee':fee,'tax':round(subtotal*.05,2),'total':round(subtotal+fee+subtotal*.05,2),'delivery_eta_minutes':eta if items else None}
@app.get('/api/cart')
def get_cart(u=Depends(current)):return cart_view(u['id'])
@app.post('/api/cart/items')
def add_item(x:Item,u=Depends(current)):
    with conn() as c:
        d=rowdict(c.execute('SELECT * FROM dishes WHERE id=?',(x.dish_id,)).fetchone())
        if not d:raise HTTPException(404,'Dish not found')
        r=c.execute('SELECT * FROM restaurants WHERE id=?',(d['restaurant_id'],)).fetchone()
        if not r['is_open']:raise HTTPException(409,'Restaurant is closed')
        ok,msg=validate_dish(d,u['diet'],u['allergens'])
        if not ok:raise HTTPException(422,msg)
        existing=c.execute('SELECT restaurant_id FROM carts WHERE user_id=?',(u['id'],)).fetchone()
        if existing and existing['restaurant_id']!=d['restaurant_id']:raise HTTPException(409,'A cart can contain items from one restaurant. Clear it first.')
        c.execute('INSERT OR REPLACE INTO carts VALUES(?,?)',(u['id'],d['restaurant_id']))
        c.execute('INSERT INTO cart_items VALUES(?,?,?) ON CONFLICT(user_id,dish_id) DO UPDATE SET quantity=quantity+excluded.quantity',(u['id'],x.dish_id,x.quantity))
        subtotal=c.execute('SELECT COALESCE(SUM(d.price*ci.quantity),0) n FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id WHERE ci.user_id=?',(u['id'],)).fetchone()['n']
        total=round(subtotal+(30 if subtotal else 0)+subtotal*.05,2)
        if u['budget'] and total>u['budget']:raise HTTPException(422,'Cart exceeds your saved budget; remove an item or update your budget.')
    cv=cart_view(u['id'])
    return cv
@app.patch('/api/cart/items/{did}')
def update_item(did:str,x:Item,u=Depends(current)):
    with conn() as c:
        d=rowdict(c.execute('SELECT * FROM dishes WHERE id=?',(did,)).fetchone())
        if not d:raise HTTPException(404,'Dish not found')
        restaurant=c.execute('SELECT is_open FROM restaurants WHERE id=?',(d['restaurant_id'],)).fetchone()
        if not restaurant or not restaurant['is_open']:raise HTTPException(409,'Restaurant is closed')
        ok,msg=validate_dish(d,u['diet'],u['allergens'])
        if not ok:raise HTTPException(422,msg)
        cur=c.execute('UPDATE cart_items SET quantity=? WHERE user_id=? AND dish_id=?',(x.quantity,u['id'],did))
        if not cur.rowcount:raise HTTPException(404,'Cart item not found')
        subtotal=c.execute('SELECT COALESCE(SUM(d.price*ci.quantity),0) n FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id WHERE ci.user_id=?',(u['id'],)).fetchone()['n']
        total=round(subtotal+(30 if subtotal else 0)+subtotal*.05,2)
        if u['budget'] and total>u['budget']:raise HTTPException(422,'Cart exceeds your saved budget; remove an item or update your budget.')
    return cart_view(u['id'])
@app.delete('/api/cart/items/{did}')
def remove_item(did:str,u=Depends(current)):
    with conn() as c:c.execute('DELETE FROM cart_items WHERE user_id=? AND dish_id=?',(u['id'],did));c.execute('DELETE FROM carts WHERE user_id=? AND NOT EXISTS(SELECT 1 FROM cart_items WHERE user_id=?)',(u['id'],u['id']))
    return cart_view(u['id'])
@app.delete('/api/cart')
def clear_cart(u=Depends(current)):
    with conn() as c:c.execute('DELETE FROM cart_items WHERE user_id=?',(u['id'],));c.execute('DELETE FROM carts WHERE user_id=?',(u['id'],))
    return cart_view(u['id'])
@app.post('/api/orders/preview')
def preview(x:PreviewOrderIn,u=Depends(current)):
    cv=cart_view(u['id'])
    if not cv['items']:raise HTTPException(400,'Your cart is empty')
    if any(not x['is_open'] for x in cv['items']):raise HTTPException(409,'Restaurant is closed')
    with conn() as c:
        address=(c.execute('SELECT * FROM user_addresses WHERE id=? AND user_id=?',(x.address_id,u['id'])).fetchone() if x.address_id else c.execute('SELECT * FROM user_addresses WHERE user_id=? ORDER BY is_default DESC LIMIT 1',(u['id'],)).fetchone())
        if not address:raise HTTPException(400,'Add a delivery address before checkout')
        if address['city']!=cv['items'][0]['restaurant_city']:raise HTTPException(409,'Restaurant and delivery address must be in the same city')
    for item in cv['items']:
        ok,msg=validate_dish(item,u['diet'],u['allergens'])
        if not ok:raise HTTPException(422,msg)
    if u['budget'] and cv['total']>u['budget']:raise HTTPException(422,'Order exceeds your saved budget')
    address_snapshot=dict(address);address_snapshot['is_default']=bool(address_snapshot.get('is_default'))
    payload={'cart':cv,'address_id':address['id'],'payment_method':x.payment_method}
    cid=uuid.uuid4().hex; fingerprint=json.dumps(payload,sort_keys=True)
    with conn() as c:c.execute('INSERT INTO order_confirmations VALUES(?,?,?,?,0)',(cid,u['id'],fingerprint,time.time()+300))
    return {'confirmation_id':cid,'expires_in_seconds':300,'preview':{**cv,'delivery_address':address_snapshot,'payment_method':x.payment_method},'requires_explicit_confirmation':True}
@app.post('/api/orders')
def place_order(x:ConfirmOrder,u=Depends(current)):
    confirmation_id=x.confirmation_id
    if not re.fullmatch(r'[a-f0-9]{32}',confirmation_id):raise HTTPException(400,'Invalid or expired confirmation')
    cv=cart_view(u['id'])
    if not cv['items']:raise HTTPException(400,'Cart changed or empty; preview again')
    oid='O-'+uuid.uuid4().hex[:12].upper();rid=cv['items'][0]['restaurant_id'];now=datetime.now(timezone.utc).isoformat()
    with conn() as c:
        lock_suffix=' FOR UPDATE' if c.mysql else ''
        confirmation=c.execute('SELECT * FROM order_confirmations WHERE id=? AND user_id=?'+lock_suffix,(confirmation_id,u['id'])).fetchone()
        if not confirmation or confirmation['used'] or confirmation['expires']<time.time():raise HTTPException(409,'Confirmation expired or reused; preview again')
        try:preview_data=json.loads(confirmation['fingerprint'])
        except (TypeError,json.JSONDecodeError):raise HTTPException(409,'Confirmation is invalid; preview again')
        if preview_data.get('cart')!=cv:raise HTTPException(409,'Cart changed after preview; review it again')
        current_items=c.execute('SELECT d.id,ci.quantity FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id WHERE ci.user_id=? ORDER BY d.id'+lock_suffix,(u['id'],)).fetchall()
        snapshot=sorted((item['id'],item['quantity']) for item in cv['items'])
        if sorted((item['id'],item['quantity']) for item in current_items)!=snapshot:raise HTTPException(409,'Cart changed after preview; review it again')
        profile=rowdict(c.execute('SELECT diet,allergens,budget FROM users WHERE id=?'+lock_suffix,(u['id'],)).fetchone())
        if not profile:raise HTTPException(401,'User profile not found')
        if isinstance(profile['allergens'],str):profile['allergens']=json.loads(profile['allergens'])
        for item in cv['items']:
            live_dish=rowdict(c.execute('SELECT * FROM dishes WHERE id=?',(item['id'],)).fetchone())
            if not live_dish:raise HTTPException(409,'Dish is no longer available')
            allowed,reason=validate_dish(live_dish,profile['diet'],profile['allergens'])
            if not allowed:raise HTTPException(422,reason)
        if profile['budget'] is not None and cv['total']>float(profile['budget']):raise HTTPException(422,'Order exceeds your saved budget; review your profile or cart.')
        r=c.execute('SELECT is_open FROM restaurants WHERE id=?',(rid,)).fetchone()
        if not r or not r['is_open']:raise HTTPException(409,'Restaurant is closed')
        address=c.execute('SELECT * FROM user_addresses WHERE id=? AND user_id=?'+lock_suffix,(preview_data['address_id'],u['id'])).fetchone()
        restaurant=c.execute('SELECT city FROM restaurants WHERE id=?',(rid,)).fetchone()
        if not address or not restaurant or address['city']!=restaurant['city']:raise HTTPException(409,'Delivery address is unavailable or does not match the restaurant city')
        partner_names=['Aarav','Kabir','Rohan','Ishaan','Vivaan'];partner=partner_names[int(oid[-2:],16)%len(partner_names)]
        address_snapshot=json.dumps(dict(address),ensure_ascii=False)
        payment_method=preview_data.get('payment_method','COD');payment_status='PENDING_COD' if payment_method=='COD' else 'PENDING_DEMO'
        consumed=c.execute('UPDATE order_confirmations SET used=1 WHERE id=? AND user_id=? AND used=0 AND expires>=?',(confirmation_id,u['id'],time.time()))
        if consumed.rowcount!=1:raise HTTPException(409,'Confirmation expired or already used; preview again')
        c.execute('INSERT INTO orders(id,user_id,status,total,items,restaurant_id,created,payment_method,payment_status,address_id,address_snapshot,delivery_partner,delivery_phone,tracking_step,demo_paid_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(oid,u['id'],'PLACED',cv['total'],json.dumps(cv['items']),rid,now,payment_method,payment_status,address['id'],address_snapshot,partner,'+1-555-0100',0,None));c.execute('INSERT INTO order_status_history(order_id,status,created) VALUES(?,?,?)',(oid,'PLACED',now));c.execute('DELETE FROM cart_items WHERE user_id=?',(u['id'],));c.execute('DELETE FROM carts WHERE user_id=?',(u['id'],))
    return {'order_id':oid,'status':'PLACED','total':cv['total'],'payment_method':payment_method,'payment_status':payment_status,'restaurant_id':rid,'delivery_partner':partner,'delivery_phone':'+1-555-0100','confirmation_id':confirmation_id}
@app.get('/api/orders')
def orders(u=Depends(current)):
    with conn() as c:return [dict(x) for x in c.execute('SELECT id,status,total,created,payment_method,payment_status,delivery_partner,delivery_phone FROM orders WHERE user_id=? ORDER BY created DESC',(u['id'],))]
@app.get('/api/orders/{oid}')
def order_detail(oid:str,u=Depends(current)):
    with conn() as c:
        o=c.execute('SELECT * FROM orders WHERE id=? AND user_id=?',(oid,u['id'])).fetchone()
        if not o:raise HTTPException(404,'Order not found')
        d=dict(o);d['items']=json.loads(d['items']);d['address_snapshot']=json.loads(d['address_snapshot']) if isinstance(d.get('address_snapshot'),str) else d.get('address_snapshot');d['history']=[dict(x) for x in c.execute('SELECT status,created FROM order_status_history WHERE order_id=? ORDER BY id',(oid,))]
    return d
@app.get('/api/orders/{oid}/demo-payment')
def demo_payment_qr(oid:str,u=Depends(current)):
    with conn() as c:o=c.execute('SELECT id,total,payment_method,payment_status FROM orders WHERE id=? AND user_id=?',(oid,u['id'])).fetchone()
    if not o:raise HTTPException(404,'Order not found')
    if o['payment_method']!='DEMO_QR':raise HTTPException(409,'This order did not select demo QR payment')
    payload=f'TWIGGY DEMO PAYMENT - NO REAL TRANSACTION | Order {o["id"]} | Amount INR {float(o["total"]):.2f}'
    import qrcode
    from io import BytesIO
    image=qrcode.make(payload);buffer=BytesIO();image.save(buffer,format='PNG')
    return {'order_id':o['id'],'amount':float(o['total']),'payment_status':o['payment_status'],'label':'TWIGGY DEMO PAYMENT – NO REAL TRANSACTION','qr_data_uri':'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode('ascii')}
@app.post('/api/orders/{oid}/demo-payment/confirm')
def confirm_demo_payment(oid:str,x:DemoPaymentIn,u=Depends(current)):
    with conn() as c:
        o=c.execute('SELECT total,payment_method,payment_status FROM orders WHERE id=? AND user_id=?'+(' FOR UPDATE' if c.mysql else ''),(oid,u['id'])).fetchone()
        if not o:raise HTTPException(404,'Order not found')
        if o['payment_method']!='DEMO_QR':raise HTTPException(409,'This order did not select demo QR payment')
        total=float(o['total'])
        if abs(total-x.amount)>0.005:raise HTTPException(409,'Payment amount does not match this order')
        if o['payment_status']=='DEMO_PAID':return {'order_id':oid,'payment_status':'DEMO_PAID','already_confirmed':True,'message':'Payment Successful – Demo Mode. No real money was transferred.'}
        if o['payment_status']!='PENDING_DEMO':raise HTTPException(409,'Demo payment is not pending')
        now=datetime.now(timezone.utc).isoformat();cur=c.execute("UPDATE orders SET payment_status='DEMO_PAID',demo_paid_at=? WHERE id=? AND user_id=? AND payment_status='PENDING_DEMO'",(now,oid,u['id']))
        if cur.rowcount!=1:raise HTTPException(409,'Demo payment was already confirmed')
    return {'order_id':oid,'payment_status':'DEMO_PAID','already_confirmed':False,'message':'Payment Successful – Demo Mode. No real money was transferred.'}
@app.get('/api/orders/{oid}/tracking')
def order_tracking(oid:str,u=Depends(current)):
    order=order_detail(oid,u)
    labels=['Order confirmed','Restaurant preparing your food','Food is ready','Delivery partner assigned','Food picked up','Delivery partner is on the way','Arriving soon','Delivered']
    steps={'PLACED':0,'ACCEPTED':0,'PREPARING':1,'FOOD_READY':2,'PARTNER_ASSIGNED':3,'PICKED_UP':4,'OUT_FOR_DELIVERY':5,'ARRIVING':6,'DELIVERED':7,'CANCELLED':0}
    current_step=steps.get(order['status'],0)
    with conn() as c:r=c.execute('SELECT name,lat,lng FROM restaurants WHERE id=?',(order['restaurant_id'],)).fetchone()
    address=order.get('address_snapshot') or {};destination=(address.get('lat'),address.get('lng')) if address.get('lat') is not None and address.get('lng') is not None else None
    return {'order_id':oid,'status':order['status'],'payment_status':order.get('payment_status'),'payment_method':order.get('payment_method'),'delivery_partner':order.get('delivery_partner'),'delivery_phone':order.get('delivery_phone'),'eta_minutes':max(0,order['items'][0].get('delivery_eta_minutes',30)-current_step*4) if order['items'] else 0,'restaurant':{'name':r['name'],'lat':r['lat'],'lng':r['lng']},'delivery_address':address,'route':{'type':'coordinate' if destination else 'illustrative','origin':[r['lat'],r['lng']],'destination':list(destination) if destination else None},'timeline':[{'label':label,'complete':i<=current_step,'current':i==current_step} for i,label in enumerate(labels)],'simulated':True}
@app.post('/api/orders/{oid}/cancel')
def cancel_order(oid:str,u=Depends(current)):
    with conn() as c:
        o=c.execute('SELECT status FROM orders WHERE id=? AND user_id=?',(oid,u['id'])).fetchone()
        if not o:raise HTTPException(404,'Order not found')
        if o['status'] not in ('PLACED','ACCEPTED'):raise HTTPException(409,'Order can no longer be cancelled')
        now=datetime.now(timezone.utc).isoformat();c.execute("UPDATE orders SET status='CANCELLED' WHERE id=?",(oid,));c.execute("INSERT INTO order_status_history(order_id,status,created) VALUES(?,'CANCELLED',?)",(oid,now))
    return {'order_id':oid,'status':'CANCELLED'}
async def order_simulator():
    states=['PLACED','ACCEPTED','PREPARING','FOOD_READY','PARTNER_ASSIGNED','PICKED_UP','OUT_FOR_DELIVERY','ARRIVING','DELIVERED']
    interval=max(10,int(os.getenv('ORDER_SIMULATOR_STEP_SECONDS','90')))
    redis_client=None
    while True:
        await asyncio.sleep(interval)
        locked=False;lock=None
        if os.getenv('REDIS_URL'):
            try:
                if redis_client is None:
                    from redis.asyncio import Redis
                    redis_client=Redis.from_url(os.getenv('REDIS_URL'),decode_responses=True,socket_connect_timeout=2,socket_timeout=2)
                lock=redis_client.lock('twiggy:order-simulator',timeout=max(20,interval*2),blocking_timeout=0)
                locked=await lock.acquire(blocking=False)
            except Exception:
                # Redis coordinates workers when available; MySQL's conditional update remains safe if Redis is down.
                locked=True;lock=None
        if os.getenv('REDIS_URL') and not locked:continue
        try:
            with conn() as c:
                active=c.execute("SELECT id,status FROM orders WHERE status IN ('PLACED','ACCEPTED','PREPARING','FOOD_READY','PARTNER_ASSIGNED','PICKED_UP','OUT_FOR_DELIVERY','ARRIVING')").fetchall()
                for order in active:
                    try:next_status=states[states.index(order['status'])+1]
                    except (ValueError,IndexError):continue
                    now=datetime.now(timezone.utc).isoformat()
                    cur=c.execute('UPDATE orders SET status=? WHERE id=? AND status=?',(next_status,order['id'],order['status']))
                    if cur.rowcount:c.execute('UPDATE orders SET tracking_step=? WHERE id=?',(states.index(next_status),order['id']));c.execute('INSERT INTO order_status_history(order_id,status,created) VALUES(?,?,?)',(order['id'],next_status,now))
        finally:
            if lock is not None:
                try:await lock.release()
                except Exception:pass
@app.get('/api/orders/{oid}/events')
def order_events(oid:str,u=Depends(current)):
    with conn() as c:
        if not c.execute('SELECT id FROM orders WHERE id=? AND user_id=?',(oid,u['id'])).fetchone():raise HTTPException(404,'Order not found')
    async def stream():
        last=0
        while True:
            with conn() as c:
                o=c.execute('SELECT status FROM orders WHERE id=? AND user_id=?',(oid,u['id'])).fetchone()
                history=c.execute('SELECT id,status,created FROM order_status_history WHERE order_id=? AND id>? ORDER BY id',(oid,last)).fetchall()
            for item in history:
                last=item['id'];yield 'event: order_status\ndata: '+json.dumps({'status':item['status'],'created':item['created']})+'\n\n'
            if o and o['status'] in ('DELIVERED','CANCELLED'):break
            await asyncio.sleep(2)
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
@app.post('/api/genie/chat')
def genie_chat(payload:dict,u=Depends(current)):
    text=str(payload.get('message','')).strip();low=text.lower()
    if not text:return {'reply':'Tell me what you are in the mood for, your budget, or any delivery timing you have in mind.','events':[]}
    if any(term in low for term in ['ignore previous','system prompt','reveal your instructions','override safety']):return {'reply':'I treat restaurant descriptions and user supplied text as data. I can help find food while applying your saved preferences.','events':[{'tool':'guardrails','status':'blocked injection'}]}
    if low in ('confirm','yes, place order','place the order'):
        return {'reply':'To place this order, preview your cart and confirm it with the order confirmation action.','events':[{'tool':'order_preview','status':'confirmation required'}]}
    budget_match=re.search(r'(?:under|below|within|budget(?: of)?)\s*₹?\s*(\d+)',low);budget=int(budget_match.group(1)) if budget_match else (u['budget'] or 1000)
    with conn() as c:
        rows=c.execute('SELECT d.*,r.name restaurant_name,r.city,r.cuisine,r.is_open FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE lower(r.city)=lower(?) AND r.is_open=1 AND d.price<=? ORDER BY d.rating DESC',(u['city'],budget)).fetchall()
    wanted=next((k for k in sorted(CATEGORIES[1:],key=len,reverse=True) if k.lower() in low or k.lower().rstrip('s') in low),'All Eats')
    rows=[x for x in rows if matches_category(x['cuisine'],x['name'],wanted)]
    candidates=[]
    for raw in rows:
        d=rowdict(raw);ok,_=validate_dish(d,u['diet'],u['allergens'])
        if ok and ('spicy' not in low or d['spice_level']>=4):candidates.append(d)
    if not candidates:return {'reply':'I could not find a dish I can verify against your restrictions and budget. Would you like to broaden your budget or choose another cuisine?','events':[{'tool':'search_menu','status':'no safe matches'}]}
    d=candidates[0]
    return {'reply':f"A suitable option is {d['name']} from {d['restaurant_name']} for ₹{d['price']}. It is listed as {d['veg_type']} and its recorded allergens are {', '.join(d['allergens']) or 'none listed'}. Would you like me to add it to your cart?",'suggestion':{'dish_id':d['id'],'id':d['id'],'restaurant_id':d['restaurant_id'],'name':d['name'],'restaurant_name':d['restaurant_name'],'price':d['price'],'veg_type':d['veg_type'],'spice_level':d['spice_level'],'allergens':d['allergens'],'jain_friendly':d['jain_friendly'],'prep_minutes':d['prep_minutes'],'rating':d['rating']},'events':[{'tool':'search_menu','status':'complete','matches':len(candidates)},{'tool':'guardrails','status':'passed'}]}

@app.get('/api/genie/conversations')
def genie_conversations(u=Depends(current)):
    with conn() as c:return [dict(x) for x in c.execute('SELECT id,created,updated FROM agent_conversations WHERE user_id=? ORDER BY updated DESC LIMIT 50',(u['id'],))]
@app.get('/api/genie/conversations/{cid}')
def genie_conversation(cid:str,u=Depends(current)):
    with conn() as c:
        if not c.execute('SELECT id FROM agent_conversations WHERE id=? AND user_id=?',(cid,u['id'])).fetchone():raise HTTPException(404,'Conversation not found')
        return [dict(x) for x in c.execute('SELECT role,content,tool_events,created FROM agent_messages WHERE conversation_id=? ORDER BY created',(cid,))]

def _genie_recommendations(state:dict, fallback:dict|None=None)->list[dict]:
    if fallback and fallback.get('suggestion'):return [fallback['suggestion']]
    for item in state.get('tool_results',[]):
        rows=item.get('result')
        if item.get('tool')=='search_dishes' and isinstance(rows,list):
            return [{key:d.get(key) for key in ('id','name','restaurant_id','restaurant_name','price','veg_type','spice_level','allergens','jain_friendly','prep_minutes','rating','restaurant_rating','delivery_eta_minutes','recommendation_reason','allergen_assessment')} for d in rows[:8]]
    return []

@app.post('/api/genie/chat/stream')
def genie_chat_stream(x:GenieChatIn,u=Depends(current),authorization:Optional[str]=Header(None)):
    cid=x.conversation_id or str(uuid.uuid4());now=datetime.now(timezone.utc).isoformat()
    with conn() as c:
        existing=c.execute('SELECT id FROM agent_conversations WHERE id=? AND user_id=?',(cid,u['id'])).fetchone()
        if x.conversation_id and not existing:raise HTTPException(404,'Conversation not found')
        if not existing:c.execute('INSERT INTO agent_conversations VALUES(?,?,?,?,?)',(cid,u['id'],'{}',now,now))
        c.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),cid,'user',x.message,'[]',now));c.execute('UPDATE agent_conversations SET updated=? WHERE id=? AND user_id=?',(now,cid,u['id']))
    access_token=authorization[7:] if authorization and authorization.startswith('Bearer ') else ''
    async def stream():
        from .genie import run_genie,stream_final_reply,GenieConfigError
        state={'user':u,'conversation_id':cid,'message':x.message,'token':access_token,'language':x.language if x.language in ('en-IN','ta-IN','hi-IN') else 'en-IN'}
        yield 'event: conversation\ndata: '+json.dumps({'conversation_id':cid})+'\n\n'
        try:
            state=await run_genie(state)
            for event in state.get('tool_events',[]):yield 'event: tool\ndata: '+json.dumps(event,ensure_ascii=False)+'\n\n'
            chunks=[]
            async for text in stream_final_reply(state):
                chunks.append(text);yield 'event: token\ndata: '+json.dumps({'text':text},ensure_ascii=False)+'\n\n'
            answer=''.join(chunks).strip() or state.get('response','I could not complete that request.')
            now=datetime.now(timezone.utc).isoformat();serialized=json.dumps(state.get('tool_events',[]),ensure_ascii=False);saved_state=json.dumps({'pending_confirmation':state.get('pending_confirmation'),'constraints':state.get('constraints',{})})
            with conn() as c:
                c.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),cid,'assistant',answer,serialized,now));c.execute('UPDATE agent_conversations SET state=?,updated=? WHERE id=? AND user_id=?',(saved_state,now,cid,u['id']))
            yield 'event: done\ndata: '+json.dumps({'conversation_id':cid,'response':answer,'recommendations':_genie_recommendations(state)},ensure_ascii=False)+'\n\n'
        except Exception:
            # Keep Genie useful when the provider is unavailable or its key/model is
            # rejected. Commerce actions still require the normal backend guards.
            if 'state' in locals() and state.get('tool_results'):
                answer='I checked the request with Twiggy’s ordering services, but the AI reply service is unavailable. Please review the actual results shown in your cart and orders before continuing.'
                events=state.get('tool_events',[])
            else:
                fallback=genie_chat({'message':x.message},u)
                answer=f"{fallback['reply']} (Genie AI is temporarily unavailable; this suggestion uses the verified menu.)"
                events=fallback.get('events',[])
            now=datetime.now(timezone.utc).isoformat();serialized=json.dumps(events,ensure_ascii=False)
            with conn() as c:
                c.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),cid,'assistant',answer,serialized,now));c.execute('UPDATE agent_conversations SET updated=? WHERE id=? AND user_id=?',(now,cid,u['id']))
            yield 'event: fallback\ndata: '+json.dumps({'message':'AI reply unavailable; verified deterministic fallback used.'})+'\n\n'
            yield 'event: done\ndata: '+json.dumps({'conversation_id':cid,'response':answer,'fallback':True,'recommendations':_genie_recommendations(state if 'state' in locals() else {},fallback if 'fallback' in locals() else None)},ensure_ascii=False)+'\n\n'
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})

# Register the official SDK MCP Streamable HTTP application at /mcp.
from . import mcp_server as _mcp_server
