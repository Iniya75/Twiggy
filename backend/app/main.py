from __future__ import annotations
import base64, json, os, sqlite3, time, uuid, math, re, asyncio, secrets, hashlib
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Optional, Literal
from decimal import Decimal, ROUND_HALF_UP
import bcrypt, jwt
import pymysql
from pymysql.cursors import DictCursor
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Depends, Header, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from .guardrails import validate_dish
from .city_images import image_path as city_dish_image_path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).resolve().parents[1] / "data"
DB = Path(os.getenv("DATABASE_PATH", str(Path(__file__).resolve().parents[1] / "twiggy.db")))
load_dotenv(ROOT / '.env')
SECRET = os.getenv("JWT_SECRET_KEY", "local-development-secret-change-me-32")
logger=logging.getLogger("twiggy.genie")
from .catalog import CATEGORIES, category_sql, matches_category, normalize_category
app = FastAPI(title="Twiggy Genie API", version="1.0.0", description="Dataset-backed food commerce and safe ordering API")
app.add_middleware(CORSMiddleware, allow_origins=[os.getenv("FRONTEND_URL", "http://localhost:5173")], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
_simulator_task=None

class DatabaseConnection:
    """Small parameterized-SQL adapter; MySQL is primary and SQLite supports offline development."""
    def __init__(self):
        self.mysql=bool(os.getenv('MYSQL_HOST'))
        
        if self.mysql:
            connection_options = {
                "host": os.getenv("MYSQL_HOST"),
                "port": int(os.getenv("MYSQL_PORT", "3306")),
                "user": os.getenv("MYSQL_USER", "twiggy"),
                "password": os.getenv("MYSQL_PASSWORD", ""),
                "database": os.getenv("MYSQL_DATABASE", "twiggy_genie"),
                "charset": "utf8mb4",
                "cursorclass": DictCursor,
                "autocommit": False,
                "connect_timeout": 8,
                "read_timeout": 30,
                "write_timeout": 30,
            }
    
            ssl_ca = os.getenv("MYSQL_SSL_CA")
    
            if ssl_ca:
                ca_path = Path(ssl_ca)
                if not ca_path.is_absolute():
                    ca_path = ROOT / ca_path
    
                connection_options["ssl"] = {"ca": str(ca_path)}
                connection_options["ssl_verify_cert"] = True
                connection_options["ssl_verify_identity"] = True
    
            self.raw = pymysql.connect(**connection_options)

        else:
            self.raw=sqlite3.connect(DB,timeout=20);self.raw.row_factory=sqlite3.Row;self.raw.execute('PRAGMA foreign_keys=ON')
    def _sql(self,sql):
        if not self.mysql:return sql
        sql=sql.replace('INSERT OR REPLACE INTO','REPLACE INTO').replace('ON CONFLICT(user_id,dish_id) DO UPDATE SET quantity=quantity+excluded.quantity','ON DUPLICATE KEY UPDATE quantity=quantity+VALUES(quantity)').replace('ON CONFLICT(group_id,user_id,dish_id) DO UPDATE SET quantity=quantity+excluded.quantity,updated=excluded.updated','ON DUPLICATE KEY UPDATE quantity=quantity+VALUES(quantity),updated=VALUES(updated)')
        return sql.replace('?','%s')
    def execute(self, sql, args=()):
        if self.mysql:
            # TiDB can revalidate legacy foreign-key metadata even when an
            # existing table is declared with CREATE TABLE IF NOT EXISTS.
            # Check first and skip the DDL entirely when the table exists.
            match = re.match(
                r"^\s*CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+`?([A-Za-z0-9_]+)`?",
                sql,
                re.IGNORECASE,
            )
            cur = self.raw.cursor()
            if match:
                table_name = match.group(1)
                cur.execute("SHOW TABLES LIKE %s", (table_name,))
                if cur.fetchone():
                    return cur
                cur = self.raw.cursor()
            cur.execute(self._sql(sql), args)
            return cur
        return self.raw.execute(sql, args)
    def executemany(self,sql,args):
        if self.mysql:
            cur=self.raw.cursor();cur.executemany(self._sql(sql),args);return cur
        return self.raw.executemany(sql,args)
    def executescript(self, sql):
        if self.mysql:
            cur = self.raw.cursor()
            for statement in sql.split(';'):
                if statement.strip():
                    try:
                        cur = self.execute(statement)
                    except Exception:
                        logger.exception(
                            "MySQL schema statement failed:\n%s",
                            statement,
                        )
                        raise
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
    if not os.getenv('MYSQL_HOST'):
        DB.parent.mkdir(parents=True, exist_ok=True)

    with conn() as c:
        if c.mysql:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS users(
                id VARCHAR(64) PRIMARY KEY,
                email VARCHAR(255) UNIQUE NOT NULL,
                password VARBINARY(255) NOT NULL,
                name VARCHAR(255) NOT NULL,
                phone VARCHAR(64),
                city VARCHAR(64) NOT NULL,
                diet VARCHAR(32) NOT NULL,
                allergens JSON NOT NULL,
                budget DECIMAL(10,2),
                created VARCHAR(40) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS restaurants(
                id VARCHAR(16) PRIMARY KEY,
                name VARCHAR(255),
                city VARCHAR(64),
                cuisine VARCHAR(128),
                description TEXT,
                lat DOUBLE,
                lng DOUBLE,
                rating DECIMAL(3,2),
                open_hours VARCHAR(64),
                is_open TINYINT(1),
                price_band INT,
                INDEX idx_rest_city(city),
                INDEX idx_rest_name(name)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS dishes(
                id VARCHAR(16) PRIMARY KEY,
                restaurant_id VARCHAR(16) NOT NULL,
                name VARCHAR(255),
                veg_type VARCHAR(16),
                jain_friendly TINYINT(1),
                spice_level INT,
                allergens JSON,
                price DECIMAL(10,2),
                prep_minutes INT,
                rating DECIMAL(3,2),
                INDEX idx_dish_restaurant(restaurant_id),
                INDEX idx_dish_name(name),
                CONSTRAINT fk_dish_restaurant
                    FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS carts(
                user_id VARCHAR(64) PRIMARY KEY,
                restaurant_id VARCHAR(16),
                CONSTRAINT fk_cart_user
                    FOREIGN KEY(user_id) REFERENCES users(id),
                CONSTRAINT fk_cart_restaurant
                    FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS cart_items(
                user_id VARCHAR(64),
                dish_id VARCHAR(16),
                quantity INT,
                PRIMARY KEY(user_id,dish_id),
                CONSTRAINT fk_cart_item_user
                    FOREIGN KEY(user_id) REFERENCES users(id),
                CONSTRAINT fk_cart_item_dish
                    FOREIGN KEY(dish_id) REFERENCES dishes(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS orders(
                id VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                status VARCHAR(32),
                total DECIMAL(10,2),
                items JSON,
                restaurant_id VARCHAR(16),
                created VARCHAR(40),
                payment_method VARCHAR(24) DEFAULT 'COD',
                payment_status VARCHAR(24) DEFAULT 'PENDING_COD',
                address_id VARCHAR(64),
                address_snapshot JSON,
                delivery_partner VARCHAR(128),
                delivery_phone VARCHAR(32),
                tracking_step INT DEFAULT 0,
                demo_paid_at VARCHAR(40),
                INDEX idx_order_user_created(user_id,created),
                CONSTRAINT fk_order_user
                    FOREIGN KEY(user_id) REFERENCES users(id),
                CONSTRAINT fk_order_restaurant
                    FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS order_items(
                order_id VARCHAR(64) NOT NULL,
                dish_id VARCHAR(16) NOT NULL,
                name VARCHAR(255) NOT NULL,
                quantity INT NOT NULL,
                unit_price DECIMAL(10,2) NOT NULL,
                line_total DECIMAL(10,2) NOT NULL,
                PRIMARY KEY(order_id,dish_id),
                INDEX idx_order_item_dish(dish_id),
                CONSTRAINT fk_order_item_order
                    FOREIGN KEY(order_id) REFERENCES orders(id),
                CONSTRAINT fk_order_item_dish
                    FOREIGN KEY(dish_id) REFERENCES dishes(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS order_confirmations(
                id CHAR(32) PRIMARY KEY,
                user_id VARCHAR(64),
                fingerprint TEXT,
                expires DOUBLE,
                used TINYINT(1) DEFAULT 0,
                INDEX idx_confirmation_owner(user_id),
                CONSTRAINT fk_confirmation_user
                    FOREIGN KEY(user_id) REFERENCES users(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS order_status_history(
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                order_id VARCHAR(64),
                status VARCHAR(32),
                created VARCHAR(40),
                INDEX idx_history_order(order_id,id),
                CONSTRAINT fk_history_order
                    FOREIGN KEY(order_id) REFERENCES orders(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS delivery_partners(
                id VARCHAR(32) PRIMARY KEY,
                name VARCHAR(128) NOT NULL,
                phone VARCHAR(32) NOT NULL,
                city VARCHAR(64) NOT NULL,
                available TINYINT(1) NOT NULL DEFAULT 1,
                INDEX idx_partner_city_available(city,available)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS order_delivery_assignments(
                id VARCHAR(64) PRIMARY KEY,
                order_id VARCHAR(64) NOT NULL,
                partner_id VARCHAR(32) NOT NULL,
                assigned_at VARCHAR(40) NOT NULL,
                release_at VARCHAR(40),
                status VARCHAR(16) NOT NULL DEFAULT 'ASSIGNED',
                UNIQUE KEY uq_assignment_order(order_id),
                INDEX idx_assignment_partner_status(partner_id,status),
                CONSTRAINT fk_assignment_order
                    FOREIGN KEY(order_id) REFERENCES orders(id),
                CONSTRAINT fk_assignment_partner
                    FOREIGN KEY(partner_id) REFERENCES delivery_partners(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS user_addresses(
                id VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(64),
                label VARCHAR(128) NOT NULL,
                line1 VARCHAR(512) NOT NULL,
                city VARCHAR(64) NOT NULL,
                lat DOUBLE,
                lng DOUBLE,
                is_default TINYINT(1) DEFAULT 0,
                full_name VARCHAR(128),
                phone VARCHAR(32),
                house VARCHAR(128),
                street VARCHAR(255),
                area VARCHAR(255),
                landmark VARCHAR(255),
                state VARCHAR(128),
                pincode VARCHAR(12),
                coordinate_source VARCHAR(32) DEFAULT 'city_fallback',
                INDEX idx_address_user(user_id),
                CONSTRAINT fk_address_user
                    FOREIGN KEY(user_id) REFERENCES users(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

            CREATE TABLE IF NOT EXISTS user_preferences(
                user_id VARCHAR(64) PRIMARY KEY,
                diet VARCHAR(32) NOT NULL,
                allergens JSON NOT NULL,
                budget DECIMAL(10,2),
                CONSTRAINT fk_preferences_user
                    FOREIGN KEY(user_id) REFERENCES users(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            ''')

            # Create agent tables only when they do not already exist.
            if not c.execute(
                "SHOW TABLES LIKE 'agent_conversations'"
            ).fetchone():
                c.execute('''
                    CREATE TABLE agent_conversations(
                        id VARCHAR(64) PRIMARY KEY,
                        user_id VARCHAR(64) NOT NULL,
                        state JSON,
                        created VARCHAR(40),
                        updated VARCHAR(40),
                        INDEX idx_agent_conv_user(user_id,updated)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                ''')

            if not c.execute(
                "SHOW TABLES LIKE 'agent_messages'"
            ).fetchone():
                c.execute('''
                    CREATE TABLE agent_messages(
                        id VARCHAR(64) PRIMARY KEY,
                        conversation_id VARCHAR(64) NOT NULL,
                        role VARCHAR(16) NOT NULL,
                        content TEXT NOT NULL,
                        tool_events JSON,
                        created VARCHAR(40),
                        INDEX idx_agent_msg_conversation(conversation_id,created),
                        CONSTRAINT fk_agent_message_conv
                            FOREIGN KEY(conversation_id)
                            REFERENCES agent_conversations(id)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                ''')

            c.execute('''
                CREATE TABLE IF NOT EXISTS group_orders(
                    id VARCHAR(64) PRIMARY KEY,
                    owner_id VARCHAR(64) NOT NULL,
                    restaurant_id VARCHAR(16) NOT NULL,
                    city VARCHAR(64) NOT NULL,
                    invite_hash CHAR(64) NOT NULL UNIQUE,
                    status VARCHAR(16) NOT NULL DEFAULT 'OPEN',
                    created VARCHAR(40) NOT NULL,
                    expires DOUBLE NOT NULL,
                    INDEX idx_group_owner(owner_id,status),
                    CONSTRAINT fk_group_owner
                        FOREIGN KEY(owner_id) REFERENCES users(id),
                    CONSTRAINT fk_group_restaurant
                        FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            ''')

            c.execute('''
                CREATE TABLE IF NOT EXISTS group_participants(
                    group_id VARCHAR(64) NOT NULL,
                    user_id VARCHAR(64) NOT NULL,
                    joined VARCHAR(40) NOT NULL,
                    PRIMARY KEY(group_id,user_id),
                    INDEX idx_group_participant_user(user_id,group_id),
                    CONSTRAINT fk_group_participant_group
                        FOREIGN KEY(group_id) REFERENCES group_orders(id),
                    CONSTRAINT fk_group_participant_user
                        FOREIGN KEY(user_id) REFERENCES users(id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            ''')

            c.execute('''
                CREATE TABLE IF NOT EXISTS group_order_items(
                    group_id VARCHAR(64) NOT NULL,
                    user_id VARCHAR(64) NOT NULL,
                    dish_id VARCHAR(16) NOT NULL,
                    quantity INT NOT NULL,
                    updated VARCHAR(40) NOT NULL,
                    PRIMARY KEY(group_id,user_id,dish_id),
                    CONSTRAINT fk_group_item_group
                        FOREIGN KEY(group_id) REFERENCES group_orders(id),
                    CONSTRAINT fk_group_item_user
                        FOREIGN KEY(user_id) REFERENCES users(id),
                    CONSTRAINT fk_group_item_dish
                        FOREIGN KEY(dish_id) REFERENCES dishes(id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            ''')

            c.execute('''
                CREATE TABLE IF NOT EXISTS group_action_requests(
                    group_id VARCHAR(64) NOT NULL,
                    user_id VARCHAR(64) NOT NULL,
                    request_id VARCHAR(64) NOT NULL,
                    created VARCHAR(40) NOT NULL,
                    PRIMARY KEY(group_id,user_id,request_id),
                    CONSTRAINT fk_group_request_group
                        FOREIGN KEY(group_id) REFERENCES group_orders(id),
                    CONSTRAINT fk_group_request_user
                        FOREIGN KEY(user_id) REFERENCES users(id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            ''')

        else:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS users(
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                password BLOB NOT NULL,
                name TEXT NOT NULL,
                phone TEXT,
                city TEXT NOT NULL,
                diet TEXT NOT NULL,
                allergens TEXT NOT NULL,
                budget REAL,
                created TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS restaurants(
                id TEXT PRIMARY KEY,
                name TEXT,
                city TEXT,
                cuisine TEXT,
                description TEXT,
                lat REAL,
                lng REAL,
                rating REAL,
                open_hours TEXT,
                is_open INTEGER,
                price_band INTEGER
            );

            CREATE TABLE IF NOT EXISTS dishes(
                id TEXT PRIMARY KEY,
                restaurant_id TEXT REFERENCES restaurants(id),
                name TEXT,
                veg_type TEXT,
                jain_friendly INTEGER,
                spice_level INTEGER,
                allergens TEXT,
                price REAL,
                prep_minutes INTEGER,
                rating REAL
            );

            CREATE TABLE IF NOT EXISTS carts(
                user_id TEXT PRIMARY KEY REFERENCES users(id),
                restaurant_id TEXT REFERENCES restaurants(id)
            );

            CREATE TABLE IF NOT EXISTS cart_items(
                user_id TEXT REFERENCES users(id),
                dish_id TEXT REFERENCES dishes(id),
                quantity INTEGER,
                PRIMARY KEY(user_id,dish_id)
            );

            CREATE TABLE IF NOT EXISTS orders(
                id TEXT PRIMARY KEY,
                user_id TEXT REFERENCES users(id),
                status TEXT,
                total REAL,
                items TEXT,
                restaurant_id TEXT,
                created TEXT,
                payment_method TEXT DEFAULT 'COD',
                payment_status TEXT DEFAULT 'PENDING_COD',
                address_id TEXT,
                address_snapshot TEXT,
                delivery_partner TEXT,
                delivery_phone TEXT,
                tracking_step INTEGER DEFAULT 0,
                demo_paid_at TEXT
            );

            CREATE TABLE IF NOT EXISTS order_items(
                order_id TEXT NOT NULL REFERENCES orders(id),
                dish_id TEXT NOT NULL REFERENCES dishes(id),
                name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                unit_price REAL NOT NULL,
                line_total REAL NOT NULL,
                PRIMARY KEY(order_id,dish_id)
            );

            CREATE TABLE IF NOT EXISTS order_confirmations(
                id TEXT PRIMARY KEY,
                user_id TEXT REFERENCES users(id),
                fingerprint TEXT,
                expires REAL,
                used INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS order_status_history(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT,
                status TEXT,
                created TEXT
            );

            CREATE TABLE IF NOT EXISTS user_addresses(
                id TEXT PRIMARY KEY,
                user_id TEXT REFERENCES users(id),
                label TEXT NOT NULL,
                line1 TEXT NOT NULL,
                city TEXT NOT NULL,
                lat REAL,
                lng REAL,
                is_default INTEGER DEFAULT 0,
                full_name TEXT,
                phone TEXT,
                house TEXT,
                street TEXT,
                area TEXT,
                landmark TEXT,
                state TEXT,
                pincode TEXT,
                coordinate_source TEXT DEFAULT 'city_fallback'
            );

            CREATE TABLE IF NOT EXISTS user_preferences(
                user_id TEXT PRIMARY KEY REFERENCES users(id),
                diet TEXT NOT NULL,
                allergens TEXT NOT NULL,
                budget REAL
            );

            CREATE TABLE IF NOT EXISTS agent_conversations(
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id),
                state TEXT,
                created TEXT,
                updated TEXT
            );

            CREATE TABLE IF NOT EXISTS agent_messages(
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES agent_conversations(id),
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                tool_events TEXT,
                created TEXT
            );

            CREATE TABLE IF NOT EXISTS delivery_partners(
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                city TEXT NOT NULL,
                available INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS order_delivery_assignments(
                id TEXT PRIMARY KEY,
                order_id TEXT UNIQUE NOT NULL REFERENCES orders(id),
                partner_id TEXT NOT NULL REFERENCES delivery_partners(id),
                assigned_at TEXT NOT NULL,
                release_at TEXT,
                status TEXT NOT NULL DEFAULT 'ASSIGNED'
            );

            CREATE INDEX IF NOT EXISTS idx_assignment_partner_status
                ON order_delivery_assignments(partner_id,status);

            CREATE TABLE IF NOT EXISTS group_orders(
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL REFERENCES users(id),
                restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
                city TEXT NOT NULL,
                invite_hash TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'OPEN',
                created TEXT NOT NULL,
                expires REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_group_owner
                ON group_orders(owner_id,status);

            CREATE TABLE IF NOT EXISTS group_participants(
                group_id TEXT NOT NULL REFERENCES group_orders(id),
                user_id TEXT NOT NULL REFERENCES users(id),
                joined TEXT NOT NULL,
                PRIMARY KEY(group_id,user_id)
            );

            CREATE INDEX IF NOT EXISTS idx_group_participant_user
                ON group_participants(user_id,group_id);

            CREATE TABLE IF NOT EXISTS group_order_items(
                group_id TEXT NOT NULL REFERENCES group_orders(id),
                user_id TEXT NOT NULL REFERENCES users(id),
                dish_id TEXT NOT NULL REFERENCES dishes(id),
                quantity INTEGER NOT NULL,
                updated TEXT NOT NULL,
                PRIMARY KEY(group_id,user_id,dish_id)
            );

            CREATE TABLE IF NOT EXISTS group_action_requests(
                group_id TEXT NOT NULL REFERENCES group_orders(id),
                user_id TEXT NOT NULL REFERENCES users(id),
                request_id TEXT NOT NULL,
                created TEXT NOT NULL,
                PRIMARY KEY(group_id,user_id,request_id)
            );
            ''')

        if c.mysql:
            c.execute('''
                CREATE TABLE IF NOT EXISTS wishlist_dishes(
                    user_id VARCHAR(64) NOT NULL,
                    dish_id VARCHAR(16) NOT NULL,
                    created VARCHAR(40) NOT NULL,
                    PRIMARY KEY(user_id,dish_id),
                    INDEX idx_wishlist_created(user_id,created),
                    CONSTRAINT fk_wishlist_user
                        FOREIGN KEY(user_id) REFERENCES users(id),
                    CONSTRAINT fk_wishlist_dish
                        FOREIGN KEY(dish_id) REFERENCES dishes(id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            ''')
        else:
            c.execute('''
                CREATE TABLE IF NOT EXISTS wishlist_dishes(
                    user_id TEXT NOT NULL REFERENCES users(id),
                    dish_id TEXT NOT NULL REFERENCES dishes(id),
                    created TEXT NOT NULL,
                    PRIMARY KEY(user_id,dish_id)
                )
            ''')

        if c.mysql:
            c.execute('''
                CREATE TABLE IF NOT EXISTS agent_approval_claims(
                    approval_id CHAR(32) PRIMARY KEY,
                    user_id VARCHAR(64) NOT NULL,
                    conversation_id VARCHAR(64) NOT NULL,
                    decision VARCHAR(16) NOT NULL,
                    status VARCHAR(24) NOT NULL,
                    created VARCHAR(40) NOT NULL,
                    INDEX idx_agent_approval_owner(user_id,conversation_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            ''')

            c.execute('''
                CREATE TABLE IF NOT EXISTS agent_graph_checkpoints(
                    thread_id VARCHAR(160) PRIMARY KEY,
                    payload LONGBLOB NOT NULL,
                    updated DOUBLE NOT NULL
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            ''')
        else:
            c.execute('''
                CREATE TABLE IF NOT EXISTS agent_approval_claims(
                    approval_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    conversation_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created TEXT NOT NULL
                )
            ''')

            c.execute('''
                CREATE TABLE IF NOT EXISTS agent_graph_checkpoints(
                    thread_id TEXT PRIMARY KEY,
                    payload BLOB NOT NULL,
                    updated REAL NOT NULL
                )
            ''')

        _migrate_schema(c)

    return seed_data()


def _migrate_schema(c):
    columns={
        'orders':{'payment_method':"VARCHAR(24) DEFAULT 'COD'",'payment_status':"VARCHAR(24) DEFAULT 'PENDING_COD'",'address_id':'VARCHAR(64)','address_snapshot':'TEXT','delivery_partner':'VARCHAR(128)','delivery_phone':'VARCHAR(32)','tracking_step':'INTEGER DEFAULT 0','demo_paid_at':'VARCHAR(40)'},
        'user_addresses':{'full_name':'VARCHAR(128)','phone':'VARCHAR(32)','house':'VARCHAR(128)','street':'VARCHAR(255)','area':'VARCHAR(255)','landmark':'VARCHAR(255)','state':'VARCHAR(128)','pincode':'VARCHAR(12)','coordinate_source':"VARCHAR(32) DEFAULT 'city_fallback'"},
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
        partners=[]
        for city_index,city in enumerate(('Bengaluru','Mumbai','Delhi','Hyderabad','Chennai','Pune')):
            for slot in range(1,4):
                pid=f'DP-{city[:3].upper()}-{slot}'
                partners.append((pid,f'Demo Rider {city_index * 3 + slot}','+91 99999 000'+str(city_index * 3 + slot),city,1))
        if c.mysql:
            c.executemany('INSERT INTO delivery_partners(id,name,phone,city,available) VALUES(?,?,?,?,?) ON DUPLICATE KEY UPDATE name=VALUES(name),phone=VALUES(phone),city=VALUES(city)',partners)
        else:
            c.executemany('INSERT OR IGNORE INTO delivery_partners(id,name,phone,city,available) VALUES(?,?,?,?,?)',partners)
        c.execute('UPDATE delivery_partners SET available=1')
        assigned_names=[row['delivery_partner'] for row in c.execute("SELECT delivery_partner FROM orders WHERE status NOT IN ('DELIVERED','CANCELLED') AND delivery_partner IS NOT NULL").fetchall()]
        for name in assigned_names:c.execute('UPDATE delivery_partners SET available=0 WHERE name=?',(name,))
        c.execute("UPDATE order_delivery_assignments SET status='DELIVERED',release_at=COALESCE(release_at,assigned_at) WHERE order_id IN (SELECT id FROM orders WHERE status='DELIVERED')")
        c.execute("UPDATE order_delivery_assignments SET status='CANCELLED',release_at=COALESCE(release_at,assigned_at) WHERE order_id IN (SELECT id FROM orders WHERE status='CANCELLED')")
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
    if os.getenv('ORDER_SIMULATOR_ENABLED','true').lower()=='true':
        if _simulator_task is None or _simulator_task.done():
            _simulator_task=asyncio.get_running_loop().create_task(order_simulator())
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
class GroupCreateIn(BaseModel): restaurant_id:str=Field(min_length=1,max_length=16)
class GroupJoinIn(BaseModel): invite_token:str=Field(min_length=32,max_length=128)
class GroupItemIn(BaseModel): dish_id:str=Field(min_length=1,max_length=16); quantity:int=Field(default=1,ge=1,le=20); request_id:Optional[str]=Field(default=None,max_length=64)
class GroupQuantityIn(BaseModel): quantity:int=Field(ge=1,le=20)
class ConfirmOrder(BaseModel): confirmation_id:str
class Profile(BaseModel): name:Optional[str]=None; city:Optional[str]=None; diet:Optional[str]=None; allergens:Optional[list[str]]=None; budget:Optional[float]=None; phone:Optional[str]=None
class AddressIn(BaseModel): label:str='Home'; full_name:str; phone:str; house:str; street:str; area:str; landmark:Optional[str]=None; city:str; state:str; pincode:str; lat:Optional[float]=None; lng:Optional[float]=None; coordinate_source:Literal['confirmed_geolocation','city_fallback']='city_fallback'; is_default:bool=False
class PreviewOrderIn(BaseModel): address_id:Optional[str]=None; payment_method:str=Field(default='COD',pattern='^(COD|ONLINE|DEMO_QR)$'); group_id:Optional[str]=None
class DemoPaymentIn(BaseModel): amount:float=Field(gt=0)
class GenieChatIn(BaseModel): message:str=Field(min_length=1,max_length=4000); conversation_id:Optional[str]=Field(default=None,max_length=64); language:Optional[Literal['en-IN','ta-IN','hi-IN','hi-Latn-IN']]=None; city:Optional[Literal['Bengaluru','Mumbai','Delhi','Hyderabad','Chennai','Pune']]=None; approval_decision:Optional[Literal['approve','reject']]=None; approval_id:Optional[str]=Field(default=None,max_length=32,pattern=r'^[a-f0-9]{32}$')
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
    with conn() as c:return [dict(x) for x in c.execute('SELECT id,label,line1,city,lat,lng,is_default,full_name,phone,house,street,area,landmark,state,pincode,coordinate_source FROM user_addresses WHERE user_id=? ORDER BY is_default DESC',(u['id'],))]
@app.post('/api/profile/addresses')
def add_address(x:AddressIn,u=Depends(current)):
    validate_address(x)
    aid=str(uuid.uuid4())
    line1=', '.join(v for v in [x.house,x.street,x.area,x.landmark] if v)
    if x.coordinate_source=='confirmed_geolocation' and (x.lat is None or x.lng is None):
        raise HTTPException(422,'Confirmed geolocation requires both latitude and longitude')
    lat=x.lat if x.lat is not None else CITY_CENTERS[x.city][0]
    lng=x.lng if x.lng is not None else CITY_CENTERS[x.city][1]
    coordinate_source=x.coordinate_source
    with conn() as c:
        make_default=x.is_default or not c.execute('SELECT id FROM user_addresses WHERE user_id=?',(u['id'],)).fetchone()
        if make_default:c.execute('UPDATE user_addresses SET is_default=0 WHERE user_id=?',(u['id'],))
        c.execute('INSERT INTO user_addresses(id,user_id,label,line1,city,lat,lng,is_default,full_name,phone,house,street,area,landmark,state,pincode,coordinate_source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(aid,u['id'],x.label,line1,x.city,lat,lng,int(make_default),x.full_name.strip(),x.phone.strip(),x.house.strip(),x.street.strip(),x.area.strip(),x.landmark,x.state.strip(),x.pincode,coordinate_source))
        if make_default:c.execute('UPDATE users SET city=? WHERE id=?',(x.city,u['id']))
    return {'id':aid,**x.model_dump(),'lat':lat,'lng':lng,'coordinate_source':coordinate_source,'line1':line1,'is_default':make_default}
def validate_address(x):
    if x.city not in CITY_CENTERS:raise HTTPException(422,'Choose one of the supported delivery cities')
    if not re.fullmatch(r'\+?[0-9]{10,15}',x.phone.strip()):raise HTTPException(422,'Enter a valid phone number')
    if not re.fullmatch(r'[0-9]{6}',x.pincode.strip()):raise HTTPException(422,'Enter a six-digit PIN code')
    if not all(v.strip() for v in [x.full_name,x.house,x.street,x.area,x.state]):raise HTTPException(422,'Complete the name, house, street, area, and state fields')
    if x.lat is not None and not -90 <= x.lat <= 90:raise HTTPException(422,'Latitude is outside the valid range')
    if x.lng is not None and not -180 <= x.lng <= 180:raise HTTPException(422,'Longitude is outside the valid range')
    if x.coordinate_source=='confirmed_geolocation':
        bounds={
            'Bengaluru':(12.7,13.2,77.4,77.9),'Mumbai':(18.8,19.3,72.7,73.1),
            'Delhi':(28.4,28.9,76.9,77.5),'Hyderabad':(17.2,17.6,78.2,78.8),
            'Chennai':(12.8,13.3,80.0,80.5),'Pune':(18.3,18.7,73.6,74.1),
        }
        min_lat,max_lat,min_lng,max_lng=bounds[x.city]
        if x.lat is None or x.lng is None or not (min_lat<=x.lat<=max_lat and min_lng<=x.lng<=max_lng):
            raise HTTPException(422,'Confirmed geolocation does not match the selected delivery city')
@app.put('/api/profile/addresses/{aid}')
def edit_address(aid:str,x:AddressIn,u=Depends(current)):
    validate_address(x);line1=', '.join(v for v in [x.house,x.street,x.area,x.landmark] if v)
    if x.coordinate_source=='confirmed_geolocation' and (x.lat is None or x.lng is None):
        raise HTTPException(422,'Confirmed geolocation requires both latitude and longitude')
    lat=x.lat if x.lat is not None else CITY_CENTERS[x.city][0]
    lng=x.lng if x.lng is not None else CITY_CENTERS[x.city][1]
    with conn() as c:
        owned=c.execute('SELECT id FROM user_addresses WHERE id=? AND user_id=?',(aid,u['id'])).fetchone()
        if not owned:raise HTTPException(404,'Address not found')
        if x.is_default:c.execute('UPDATE user_addresses SET is_default=0 WHERE user_id=?',(u['id'],))
        c.execute('UPDATE user_addresses SET label=?,line1=?,city=?,lat=?,lng=?,is_default=?,full_name=?,phone=?,house=?,street=?,area=?,landmark=?,state=?,pincode=?,coordinate_source=? WHERE id=? AND user_id=?',(x.label,line1,x.city,lat,lng,int(x.is_default),x.full_name.strip(),x.phone.strip(),x.house.strip(),x.street.strip(),x.area.strip(),x.landmark,x.state.strip(),x.pincode,x.coordinate_source,aid,u['id']))
        if x.is_default:c.execute('UPDATE users SET city=? WHERE id=?',(x.city,u['id']))
    return {'id':aid,**x.model_dump(),'lat':lat,'lng':lng,'coordinate_source':x.coordinate_source,'line1':line1}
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
@app.get('/api/wishlist')
def get_wishlist(u=Depends(current)):
    with conn() as c:
        rows=c.execute('SELECT d.*,r.name restaurant_name,r.city,r.cuisine,w.created saved_at FROM wishlist_dishes w JOIN dishes d ON d.id=w.dish_id JOIN restaurants r ON r.id=d.restaurant_id WHERE w.user_id=? ORDER BY w.created DESC,d.id',(u['id'],)).fetchall()
    dishes=[rowdict(row) for row in rows]
    for item in dishes:item['image_path']=city_dish_image_path(item['city'],item['id'])
    return {'dishes':dishes}
@app.put('/api/wishlist/dishes/{did}')
def add_wishlist_dish(did:str,u=Depends(current)):
    with conn() as c:
        if not c.execute('SELECT id FROM dishes WHERE id=?',(did,)).fetchone():raise HTTPException(404,'Dish not found')
        insert='INSERT IGNORE INTO wishlist_dishes(user_id,dish_id,created) VALUES(?,?,?)' if c.mysql else 'INSERT OR IGNORE INTO wishlist_dishes(user_id,dish_id,created) VALUES(?,?,?)'
        c.execute(insert,(u['id'],did,datetime.now(timezone.utc).isoformat()))
    return {'ok':True,'dish_id':did}
@app.delete('/api/wishlist/dishes/{did}')
def remove_wishlist_dish(did:str,u=Depends(current)):
    with conn() as c:c.execute('DELETE FROM wishlist_dishes WHERE user_id=? AND dish_id=?',(u['id'],did))
    return {'ok':True,'dish_id':did}
@app.get('/api/restaurants')
def restaurants(city:Optional[str]=None,cuisine:Optional[str]=None,category:Optional[str]=None,q:Optional[str]=None,min_rating:float=0,available:Optional[bool]=None,limit:int=100,offset:int=0):
    if city is not None and city not in CITY_CENTERS:raise HTTPException(422,'Unsupported delivery city')
    if limit<1 or offset<0:raise HTTPException(422,'Invalid restaurant pagination')
    normalized_category=normalize_category(category) if category is not None else None
    if category is not None and not normalized_category:raise HTTPException(422,'Unsupported food category')
    sql='SELECT r.* FROM restaurants r WHERE r.rating>=?';args=[min_rating]
    for col,val in [('city',city),('cuisine',cuisine)]:
        if val:sql+=f' AND lower(r.{col})=lower(?)';args.append(val)
    if q:
        pattern='%'+q.lower()+'%'
        sql+=' AND (lower(r.name) LIKE ? OR lower(r.cuisine) LIKE ? OR EXISTS(SELECT 1 FROM dishes sd WHERE sd.restaurant_id=r.id AND lower(sd.name) LIKE ?))'
        args.extend([pattern,pattern,pattern])
    if normalized_category and normalized_category!='All Eats':
        predicate,category_args=category_sql(normalized_category)
        sql+=f' AND EXISTS(SELECT 1 FROM dishes d WHERE d.restaurant_id=r.id AND {predicate})'
        args.extend(category_args)
    if available is not None:sql+=' AND r.is_open=?';args.append(int(available))
    sql+=' ORDER BY r.rating DESC LIMIT ? OFFSET ?';args +=[min(limit,200),offset]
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
def menu(rid:str,q:Optional[str]=None,veg_type:Optional[str]=None,jain_friendly:Optional[bool]=None,max_price:Optional[float]=None,spice_level:Optional[int]=None,category:Optional[str]=None):
    with conn() as c:
        restaurant_row=c.execute('SELECT id,name,city,cuisine FROM restaurants WHERE id=?',(rid,)).fetchone()
        if not restaurant_row:raise HTTPException(404,'Restaurant not found')
        sql='SELECT * FROM dishes WHERE restaurant_id=?';a=[rid]
        for col,v in [('veg_type',veg_type),('jain_friendly',None if jain_friendly is None else int(jain_friendly)),('price',max_price),('spice_level',spice_level)]:
            if v is not None:sql+=f' AND {col}=?' if col!='price' else ' AND price<=?';a.append(v)
        if q:sql+=' AND lower(name) LIKE ?';a.append('%'+q.lower()+'%')
        items=[rowdict(x) for x in c.execute(sql+' ORDER BY rating DESC',a)]
        for item in items:
            item['restaurant_name']=restaurant_row['name']
            item['city']=restaurant_row['city']
            item['image_path']=city_dish_image_path(restaurant_row['city'],item['id'])
        if category is None:return items
        normalized_category=normalize_category(category)
        if not normalized_category:raise HTTPException(422,'Unsupported food category')
        return [item for item in items if matches_category(restaurant_row['cuisine'],item['name'],normalized_category)]
CITY_CENTERS={'Bengaluru':(12.9716,77.5946),'Mumbai':(19.0760,72.8777),'Delhi':(28.6139,77.2090),'Hyderabad':(17.3850,78.4867),'Chennai':(13.0827,80.2707),'Pune':(18.5204,73.8567)}
def haversine(lat1,lon1,lat2,lon2):
    r=6371; p1,p2=math.radians(lat1),math.radians(lat2); dp=math.radians(lat2-lat1); dl=math.radians(lon2-lon1)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*r*math.asin(math.sqrt(a))
def simulated_partner_position(origin, destination, status):
    progress={'PLACED':0.0,'ACCEPTED':0.0,'PREPARING':0.0,'FOOD_READY':0.05,'PARTNER_ASSIGNED':0.12,'PICKED_UP':0.32,'OUT_FOR_DELIVERY':0.68,'ARRIVING':0.90,'DELIVERED':1.0,'CANCELLED':0.0}.get(status,0.0)
    lat=origin[0]+(destination[0]-origin[0])*progress
    lng=origin[1]+(destination[1]-origin[1])*progress
    return {'lat':round(lat,6),'lng':round(lng,6),'progress':progress}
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
    for item in matched:item['image_path']=city_dish_image_path(item['city'],item['id'])
    safe=[d for d in matched if not viewer or validate_dish(d,viewer['diet'],viewer['allergens'])[0]]
    return {'items':safe[offset:offset+limit],'total':len(safe),'hidden_by_preferences':len(matched)-len(safe)}
@app.get('/api/dishes/featured')
def featured_dishes(city:str,limit:int=Query(default=12,ge=1,le=24),authorization:Optional[str]=Header(None)):
    viewer=current(authorization) if authorization else None
    with conn() as c:rows=c.execute('SELECT d.*,r.name restaurant_name,r.city,r.rating restaurant_rating,r.lat restaurant_lat,r.lng restaurant_lng FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE lower(r.city)=lower(?) AND r.is_open=1 ORDER BY d.rating DESC,r.rating DESC,d.id LIMIT 200',(city,)).fetchall()
    center=CITY_CENTERS.get(city)
    if center is None:raise HTTPException(422,'Unsupported delivery city')
    result=[]
    for raw in rows:
        d=rowdict(raw)
        if viewer and not validate_dish(d,viewer['diet'],viewer['allergens'])[0]:continue
        d['delivery_eta_minutes']=d['prep_minutes']+math.ceil(haversine(d['restaurant_lat'],d['restaurant_lng'],center[0],center[1])/float(os.getenv('DELIVERY_SPEED_KMH','24'))*60)
        d['image_path']=city_dish_image_path(d['city'],d['id'])
        d['allergen_assessment']='Recorded allergens: '+(', '.join(d['allergens']) if d['allergens'] else 'none listed')+'; cross-contamination information is unavailable.'
        result.append(d)
        if len(result)>=limit:break
    return result
@app.get('/api/search')
def search_catalog(q:str=Query(min_length=1,max_length=120),city:str='Bengaluru',category:str='All Eats',limit:int=Query(default=8,ge=1,le=20),authorization:Optional[str]=Header(None)):
    if not normalize_category(category):raise HTTPException(422,'Unsupported food category')
    viewer=current(authorization) if authorization else None
    pattern='%'+q.strip().lower()+'%'
    restaurants_found=restaurants(city=city,category=category,q=q,available=True,limit=limit)
    with conn() as c:rows=c.execute('SELECT d.*,r.name restaurant_name,r.city city,r.cuisine cuisine,r.rating restaurant_rating,r.lat restaurant_lat,r.lng restaurant_lng FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE lower(r.city)=lower(?) AND r.is_open=1 AND (lower(d.name) LIKE ? OR lower(r.cuisine) LIKE ?) ORDER BY d.rating DESC,r.rating DESC,d.id',(city,pattern,pattern)).fetchall()
    center=CITY_CENTERS.get(city)
    if center is None:raise HTTPException(422,'Unsupported delivery city')
    found=[]
    for raw in rows:
        d=rowdict(raw)
        if not matches_category(d['cuisine'],d['name'],category):continue
        if viewer and not validate_dish(d,viewer['diet'],viewer['allergens'])[0]:continue
        d['delivery_eta_minutes']=d['prep_minutes']+math.ceil(haversine(d['restaurant_lat'],d['restaurant_lng'],center[0],center[1])/float(os.getenv('DELIVERY_SPEED_KMH','24'))*60)
        d['image_path']=city_dish_image_path(d['city'],d['id'])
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
    with conn() as c:d=rowdict(c.execute('SELECT d.*,r.name restaurant_name,r.city,r.cuisine FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE d.id=?',(did,)).fetchone())
    if not d:raise HTTPException(404,'Dish not found')
    d['image_path']=city_dish_image_path(d['city'],d['id'])
    return d
def cart_view(uid):
    with conn() as c:
        rows=c.execute('SELECT d.*,ci.quantity,r.name restaurant_name,r.is_open,r.city restaurant_city,r.lat restaurant_lat,r.lng restaurant_lng FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id JOIN restaurants r ON r.id=d.restaurant_id WHERE ci.user_id=?',(uid,)).fetchall()
        user=c.execute('SELECT city FROM users WHERE id=?',(uid,)).fetchone()
    items=[];subtotal=Decimal('0.00');eta=0
    for raw in rows:
        d=rowdict(raw);d['image_path']=city_dish_image_path(d['restaurant_city'],d['id']);line_total=money(Decimal(str(d['price']))*d['quantity']);d['line_total']=float(line_total);subtotal+=line_total;center=CITY_CENTERS.get(user['city'] if user else d['restaurant_city'],CITY_CENTERS[d['restaurant_city']]);travel=math.ceil(haversine(d['restaurant_lat'],d['restaurant_lng'],center[0],center[1])/float(os.getenv('DELIVERY_SPEED_KMH','24'))*60);eta=max(eta,d['prep_minutes']+travel);items.append(d)
    fee=Decimal('30.00') if subtotal else Decimal('0.00')
    tax=money(subtotal*Decimal('0.05'))
    total=money(subtotal+fee+tax)
    return {'items':items,'subtotal':float(subtotal),'delivery_fee':float(fee),'tax':float(tax),'total':float(total),'delivery_eta_minutes':eta if items else None}
def money(value):
    return Decimal(str(value)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
def cart_total(subtotal):
    subtotal=money(subtotal)
    fee=Decimal('30.00') if subtotal else Decimal('0.00')
    return money(subtotal+fee+money(subtotal*Decimal('0.05')))

def _group_row(c,gid,uid,owner=False,open_only=False):
    suffix=' FOR UPDATE' if c.mysql else ''
    row=c.execute('SELECT * FROM group_orders WHERE id=?'+suffix,(gid,)).fetchone()
    if not row:raise HTTPException(404,'Group order not found')
    group=dict(row)
    if group['expires']<time.time() and group['status']=='OPEN':
        c.execute("UPDATE group_orders SET status='EXPIRED' WHERE id=? AND status='OPEN'",(gid,));group['status']='EXPIRED'
    if owner and group['owner_id']!=uid:raise HTTPException(403,'Only the group owner can do that')
    if not owner and not c.execute('SELECT 1 FROM group_participants WHERE group_id=? AND user_id=?',(gid,uid)).fetchone():raise HTTPException(403,'Join this group order first')
    if open_only and group['status']!='OPEN':raise HTTPException(409,'This group order is closed or expired')
    return group

def group_cart_view(gid):
    with conn() as c:
        g=c.execute('SELECT * FROM group_orders WHERE id=?',(gid,)).fetchone()
        if not g:raise HTTPException(404,'Group order not found')
        rows=c.execute('SELECT d.*,i.quantity,i.user_id participant_id,u.name participant_name,r.name restaurant_name,r.is_open,r.city restaurant_city,r.lat restaurant_lat,r.lng restaurant_lng FROM group_order_items i JOIN dishes d ON d.id=i.dish_id JOIN users u ON u.id=i.user_id JOIN restaurants r ON r.id=d.restaurant_id WHERE i.group_id=? ORDER BY u.name,d.name',(gid,)).fetchall()
        participants=c.execute('SELECT u.id,u.name,p.joined FROM group_participants p JOIN users u ON u.id=p.user_id WHERE p.group_id=? ORDER BY p.joined',(gid,)).fetchall()
    items=[];subtotal=Decimal('0.00');eta=0;contributions={p['id']:{'user_id':p['id'],'name':p['name'],'items':[],'subtotal':0.0} for p in participants}
    for raw in rows:
        d=rowdict(raw);d['image_path']=city_dish_image_path(d['restaurant_city'],d['id']);line=money(Decimal(str(d['price']))*d['quantity']);d['line_total']=float(line);subtotal+=line
        center=CITY_CENTERS.get(g['city'],CITY_CENTERS[d['restaurant_city']]);eta=max(eta,d['prep_minutes']+math.ceil(haversine(d['restaurant_lat'],d['restaurant_lng'],center[0],center[1])/float(os.getenv('DELIVERY_SPEED_KMH','24'))*60));items.append(d)
        contributions[d['participant_id']]['items'].append(d);contributions[d['participant_id']]['subtotal']=float(Decimal(str(contributions[d['participant_id']]['subtotal']))+line)
    fee=Decimal('30.00') if subtotal else Decimal('0.00');tax=money(subtotal*Decimal('0.05'))
    return {'group_id':gid,'status':g['status'],'owner_id':g['owner_id'],'restaurant_id':g['restaurant_id'],'city':g['city'],'participants':[dict(p) for p in participants],'participant_count':len(participants),'contributions':list(contributions.values()),'items':items,'subtotal':float(subtotal),'delivery_fee':float(fee),'tax':float(tax),'total':float(money(subtotal+fee+tax)),'delivery_eta_minutes':eta if items else None}

def _group_detail(gid,uid):
    with conn() as c:_group_row(c,gid,uid)
    return group_cart_view(gid)

@app.post('/api/groups')
def create_group(x:GroupCreateIn,u=Depends(current)):
    invite=secrets.token_urlsafe(32);digest=hashlib.sha256(invite.encode()).hexdigest();gid='G-'+uuid.uuid4().hex.upper();now=datetime.now(timezone.utc).isoformat()
    with conn() as c:
        r=c.execute('SELECT * FROM restaurants WHERE id=?',(x.restaurant_id,)).fetchone()
        if not r:raise HTTPException(404,'Restaurant not found')
        if not r['is_open']:raise HTTPException(409,'Restaurant is closed')
        if r['city']!=u['city']:raise HTTPException(409,'Restaurant must be in your delivery city')
        c.execute('INSERT INTO group_orders(id,owner_id,restaurant_id,city,invite_hash,status,created,expires) VALUES(?,?,?,?,?,?,?,?)',(gid,u['id'],r['id'],r['city'],digest,'OPEN',now,time.time()+4*60*60))
        c.execute('INSERT INTO group_participants(group_id,user_id,joined) VALUES(?,?,?)',(gid,u['id'],now))
    detail=_group_detail(gid,u['id']);detail.update({'invite_token':invite,'invite_url':'/?group='+invite,'expires_in_seconds':14400,'restaurant_name':r['name']});return detail

@app.post('/api/groups/join')
def join_group(x:GroupJoinIn,u=Depends(current)):
    digest=hashlib.sha256(x.invite_token.encode()).hexdigest();now=datetime.now(timezone.utc).isoformat()
    with conn() as c:
        if not c.mysql:c.execute('BEGIN IMMEDIATE')
        g=c.execute('SELECT * FROM group_orders WHERE invite_hash=?'+(' FOR UPDATE' if c.mysql else ''),(digest,)).fetchone()
        if not g:raise HTTPException(404,'Invitation link is invalid or expired')
        group=dict(g)
        if group['expires']<time.time() and group['status']=='OPEN':c.execute("UPDATE group_orders SET status='EXPIRED' WHERE id=? AND status='OPEN'",(group['id'],));group['status']='EXPIRED'
        if group['expires']<time.time() or group['status'] not in ('OPEN',):raise HTTPException(410,'This group order is closed or expired')
        if u['city']!=group['city']:raise HTTPException(409,'Your delivery city must match the group restaurant city')
        if not c.execute('SELECT 1 FROM group_participants WHERE group_id=? AND user_id=?',(group['id'],u['id'])).fetchone():c.execute('INSERT INTO group_participants(group_id,user_id,joined) VALUES(?,?,?)',(group['id'],u['id'],now))
        gid=group['id']
    return _group_detail(gid,u['id'])

@app.get('/api/groups/{gid}')
def get_group(gid:str,u=Depends(current)):return _group_detail(gid,u['id'])

@app.post('/api/groups/{gid}/items')
def add_group_item(gid:str,x:GroupItemIn,u=Depends(current)):
    duplicate=False
    with conn() as c:
        if not c.mysql:c.execute('BEGIN IMMEDIATE')
        group=_group_row(c,gid,u['id'],open_only=True)
        d=rowdict(c.execute('SELECT d.*,r.city,r.is_open FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id WHERE d.id=?',(x.dish_id,)).fetchone())
        if not d:raise HTTPException(404,'Dish not found')
        if d['restaurant_id']!=group['restaurant_id'] or d['city']!=group['city']:raise HTTPException(409,'Dish is not from this group restaurant')
        if not d['is_open']:raise HTTPException(409,'Restaurant is closed')
        ok,reason=validate_dish(d,u['diet'],u['allergens'])
        if not ok:raise HTTPException(422,reason)
        duplicate=bool(x.request_id and c.execute('SELECT 1 FROM group_action_requests WHERE group_id=? AND user_id=? AND request_id=?',(gid,u['id'],x.request_id)).fetchone())
        if not duplicate:
            existing=c.execute('SELECT quantity FROM group_order_items WHERE group_id=? AND user_id=? AND dish_id=?',(gid,u['id'],x.dish_id)).fetchone()
            if existing and int(existing['quantity'])+x.quantity>20:raise HTTPException(422,'A participant may contribute at most 20 of one dish')
            c.execute('INSERT INTO group_order_items(group_id,user_id,dish_id,quantity,updated) VALUES(?,?,?,?,?) ON CONFLICT(group_id,user_id,dish_id) DO UPDATE SET quantity=quantity+excluded.quantity,updated=excluded.updated',(gid,u['id'],x.dish_id,x.quantity,datetime.now(timezone.utc).isoformat()))
            if x.request_id:c.execute('INSERT INTO group_action_requests(group_id,user_id,request_id,created) VALUES(?,?,?,?)',(gid,u['id'],x.request_id,datetime.now(timezone.utc).isoformat()))
    return _group_detail(gid,u['id'])

@app.patch('/api/groups/{gid}/items/{did}')
def update_group_item(gid:str,did:str,x:GroupQuantityIn,u=Depends(current)):
    with conn() as c:
        if not c.mysql:c.execute('BEGIN IMMEDIATE')
        _group_row(c,gid,u['id'],open_only=True)
        cur=c.execute('UPDATE group_order_items SET quantity=?,updated=? WHERE group_id=? AND user_id=? AND dish_id=?',(x.quantity,datetime.now(timezone.utc).isoformat(),gid,u['id'],did))
        if not cur.rowcount:raise HTTPException(404,'Your contribution does not contain that dish')
    return _group_detail(gid,u['id'])

@app.delete('/api/groups/{gid}/items/{did}')
def remove_group_item(gid:str,did:str,u=Depends(current)):
    with conn() as c:
        if not c.mysql:c.execute('BEGIN IMMEDIATE')
        _group_row(c,gid,u['id'],open_only=True)
        cur=c.execute('DELETE FROM group_order_items WHERE group_id=? AND user_id=? AND dish_id=?',(gid,u['id'],did))
        if not cur.rowcount:raise HTTPException(404,'Your contribution does not contain that dish')
    return _group_detail(gid,u['id'])

@app.post('/api/groups/{gid}/close')
def close_group(gid:str,u=Depends(current)):
    with conn() as c:
        group=_group_row(c,gid,u['id'],owner=True)
        if group['status']=='OPEN':c.execute("UPDATE group_orders SET status='LOCKED' WHERE id=? AND owner_id=? AND status='OPEN'",(gid,u['id']))
        elif group['status']!='LOCKED':raise HTTPException(409,'This group can no longer be checked out')
    return _group_detail(gid,u['id'])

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
        total=cart_total(subtotal)
        if u['budget'] is not None and total>Decimal(str(u['budget'])):raise HTTPException(422,'Cart exceeds your saved budget; remove an item or update your budget.')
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
        total=cart_total(subtotal)
        if u['budget'] is not None and total>Decimal(str(u['budget'])):raise HTTPException(422,'Cart exceeds your saved budget; remove an item or update your budget.')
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
    group=None
    if x.group_id:
        with conn() as c:
            group=_group_row(c,x.group_id,u['id'],owner=True)
            if group['status']!='LOCKED':raise HTTPException(409,'Only a locked group order can be checked out')
            if group['expires']<time.time():raise HTTPException(410,'Group order expired')
        cv=group_cart_view(x.group_id)
    else:cv=cart_view(u['id'])
    if not cv['items']:raise HTTPException(400,'Your cart is empty')
    if any(not x['is_open'] for x in cv['items']):raise HTTPException(409,'Restaurant is closed')
    with conn() as c:
        address=(c.execute('SELECT * FROM user_addresses WHERE id=? AND user_id=?',(x.address_id,u['id'])).fetchone() if x.address_id else c.execute('SELECT * FROM user_addresses WHERE user_id=? ORDER BY is_default DESC LIMIT 1',(u['id'],)).fetchone())
        if not address:raise HTTPException(400,'Add a delivery address before checkout')
        if address['city']!=cv['items'][0]['restaurant_city']:raise HTTPException(409,'Restaurant and delivery address must be in the same city')
    if group:
        with conn() as c:profiles={r['id']:rowdict(r) for r in c.execute('SELECT u.id,u.diet,u.allergens FROM users u JOIN group_participants p ON p.user_id=u.id WHERE p.group_id=?',(group['id'],)).fetchall()}
    else:profiles={u['id']:u}
    for item in cv['items']:
        profile=profiles.get(item.get('participant_id'),u) if group else u
        if isinstance(profile.get('allergens'),str):profile['allergens']=json.loads(profile['allergens'])
        ok,msg=validate_dish(item,profile['diet'],profile['allergens'])
        if not ok:raise HTTPException(422,msg)
    if not group and u['budget'] and cv['total']>u['budget']:raise HTTPException(422,'Order exceeds your saved budget')
    address_snapshot=dict(address);address_snapshot['is_default']=bool(address_snapshot.get('is_default'))
    payload={'cart':cv,'address_id':address['id'],'payment_method':x.payment_method,'group_id':x.group_id}
    cid=uuid.uuid4().hex; fingerprint=json.dumps(payload,sort_keys=True)
    with conn() as c:c.execute('INSERT INTO order_confirmations VALUES(?,?,?,?,0)',(cid,u['id'],fingerprint,time.time()+300))
    return {'confirmation_id':cid,'expires_in_seconds':300,'preview':{**cv,'delivery_address':address_snapshot,'payment_method':x.payment_method},'requires_explicit_confirmation':True}
@app.post('/api/orders')
def place_order(x:ConfirmOrder,u=Depends(current)):
    confirmation_id=x.confirmation_id
    if not re.fullmatch(r'[a-f0-9]{32}',confirmation_id):raise HTTPException(400,'Invalid or expired confirmation')
    with conn() as c:
        pending=c.execute('SELECT fingerprint FROM order_confirmations WHERE id=? AND user_id=?',(confirmation_id,u['id'])).fetchone()
    if not pending:raise HTTPException(409,'Confirmation expired or reused; preview again')
    try:pending_payload=json.loads(pending['fingerprint'])
    except (TypeError,json.JSONDecodeError):raise HTTPException(409,'Confirmation is invalid; preview again')
    group_id=pending_payload.get('group_id')
    cv=group_cart_view(group_id) if group_id else cart_view(u['id'])
    if not cv['items']:raise HTTPException(400,'Cart changed or empty; preview again')
    oid='O-'+uuid.uuid4().hex[:12].upper();rid=cv['items'][0]['restaurant_id'];now=datetime.now(timezone.utc).isoformat()
    with conn() as c:
        lock_suffix=' FOR UPDATE' if c.mysql else ''
        confirmation=c.execute('SELECT * FROM order_confirmations WHERE id=? AND user_id=?'+lock_suffix,(confirmation_id,u['id'])).fetchone()
        if not confirmation or confirmation['used'] or confirmation['expires']<time.time():raise HTTPException(409,'Confirmation expired or reused; preview again')
        try:preview_data=json.loads(confirmation['fingerprint'])
        except (TypeError,json.JSONDecodeError):raise HTTPException(409,'Confirmation is invalid; preview again')
        if preview_data.get('group_id')!=group_id or preview_data.get('cart')!=cv:raise HTTPException(409,'Cart changed after preview; review it again')
        if group_id:
            group=_group_row(c,group_id,u['id'],owner=True)
            if group['status']!='LOCKED' or group['expires']<time.time():raise HTTPException(409,'Group order is no longer locked for checkout')
            current_items=c.execute('SELECT dish_id id,quantity FROM group_order_items WHERE group_id=? ORDER BY dish_id'+lock_suffix,(group_id,)).fetchall()
        else:current_items=c.execute('SELECT d.id,ci.quantity FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id WHERE ci.user_id=? ORDER BY d.id'+lock_suffix,(u['id'],)).fetchall()
        snapshot=sorted((item['id'],item['quantity']) for item in cv['items'])
        if sorted((item['id'],item['quantity']) for item in current_items)!=snapshot:raise HTTPException(409,'Cart changed after preview; review it again')
        profile=rowdict(c.execute('SELECT diet,allergens,budget FROM users WHERE id=?'+lock_suffix,(u['id'],)).fetchone())
        if not profile:raise HTTPException(401,'User profile not found')
        if isinstance(profile['allergens'],str):profile['allergens']=json.loads(profile['allergens'])
        group_profiles={}
        if group_id:
            group_profiles={r['id']:rowdict(r) for r in c.execute('SELECT u.id,u.diet,u.allergens FROM users u JOIN group_participants p ON p.user_id=u.id WHERE p.group_id=?'+lock_suffix,(group_id,)).fetchall()}
        for item in cv['items']:
            live_dish=rowdict(c.execute('SELECT * FROM dishes WHERE id=?',(item['id'],)).fetchone())
            if not live_dish:raise HTTPException(409,'Dish is no longer available')
            item_profile=group_profiles.get(item.get('participant_id'),profile) if group_id else profile
            if isinstance(item_profile.get('allergens'),str):item_profile['allergens']=json.loads(item_profile['allergens'])
            allowed,reason=validate_dish(live_dish,item_profile['diet'],item_profile['allergens'])
            if not allowed:raise HTTPException(422,reason)
        if not group_id and profile['budget'] is not None and cv['total']>float(profile['budget']):raise HTTPException(422,'Order exceeds your saved budget; review your profile or cart.')
        r=c.execute('SELECT is_open FROM restaurants WHERE id=?',(rid,)).fetchone()
        if not r or not r['is_open']:raise HTTPException(409,'Restaurant is closed')
        address=c.execute('SELECT * FROM user_addresses WHERE id=? AND user_id=?'+lock_suffix,(preview_data['address_id'],u['id'])).fetchone()
        restaurant=c.execute('SELECT city FROM restaurants WHERE id=?',(rid,)).fetchone()
        if not address or not restaurant or address['city']!=restaurant['city']:raise HTTPException(409,'Delivery address is unavailable or does not match the restaurant city')
        partner=c.execute('SELECT id,name,phone FROM delivery_partners WHERE city=? AND available=1 ORDER BY id'+lock_suffix,(restaurant['city'],)).fetchone()
        if not partner:
            raise HTTPException(409,'No simulated delivery partner is available in this city')
        active_conflict=c.execute("SELECT id FROM orders WHERE delivery_partner=? AND status NOT IN ('DELIVERED','CANCELLED') LIMIT 1",(partner['name'],)).fetchone()
        if active_conflict:
            raise HTTPException(409,'This delivery partner already has an active assignment')
        assigned=c.execute('UPDATE delivery_partners SET available=0 WHERE id=? AND available=1',(partner['id'],))
        if assigned.rowcount!=1:
            raise HTTPException(409,'A delivery partner was just assigned to another order; preview and retry')
        partner_name=partner['name'];partner_phone=partner['phone'];partner_id=partner['id']
        address_snapshot=json.dumps(dict(address),ensure_ascii=False)
        payment_method=preview_data.get('payment_method','COD')
        if payment_method=='ONLINE':
            raise HTTPException(409,'Online payment is pending gateway integration. No order was placed and the cart was preserved.')
        payment_status='PENDING_COD' if payment_method=='COD' else 'PENDING_DEMO'
        consumed=c.execute('UPDATE order_confirmations SET used=1 WHERE id=? AND user_id=? AND used=0 AND expires>=?',(confirmation_id,u['id'],time.time()))
        if consumed.rowcount!=1:raise HTTPException(409,'Confirmation expired or already used; preview again')
        c.execute('INSERT INTO orders(id,user_id,status,total,items,restaurant_id,created,payment_method,payment_status,address_id,address_snapshot,delivery_partner,delivery_phone,tracking_step,demo_paid_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(oid,u['id'],'PLACED',cv['total'],json.dumps(cv['items']),rid,now,payment_method,payment_status,address['id'],address_snapshot,partner_name,partner_phone,0,None))
        grouped_items={}
        for item in cv['items']:
            existing=grouped_items.get(item['id'])
            if existing:
                existing['quantity']+=item['quantity']
                existing['line_total']=round(existing['quantity']*float(item['price']),2)
            else:
                grouped_items[item['id']]={'name':item['name'],'quantity':item['quantity'],'price':item['price'],'line_total':item['line_total']}
        for dish_id,item in grouped_items.items():
            c.execute('INSERT INTO order_items(order_id,dish_id,name,quantity,unit_price,line_total) VALUES(?,?,?,?,?,?)',(oid,dish_id,item['name'],item['quantity'],item['price'],item['line_total']))
        c.execute('INSERT INTO order_status_history(order_id,status,created) VALUES(?,?,?)',(oid,'PLACED',now))
        if group_id:c.execute("UPDATE group_orders SET status='PLACED' WHERE id=? AND owner_id=? AND status='LOCKED'",(group_id,u['id']))
        else:c.execute('DELETE FROM cart_items WHERE user_id=?',(u['id'],));c.execute('DELETE FROM carts WHERE user_id=?',(u['id'],))
        c.execute('INSERT INTO order_delivery_assignments(id,order_id,partner_id,assigned_at,release_at,status) VALUES(?,?,?,?,?,?)',('DA-'+oid[2:],oid,partner_id,now,None,'ASSIGNED'))
    return {'order_id':oid,'status':'PLACED','total':cv['total'],'payment_method':payment_method,'payment_status':payment_status,'restaurant_id':rid,'delivery_partner':partner_name,'delivery_partner_id':partner_id,'delivery_phone':partner_phone,'confirmation_id':confirmation_id}
@app.get('/api/orders')
def orders(u=Depends(current)):
    with conn() as c:
        rows=[]
        for row in c.execute('SELECT o.id,o.status,o.total,o.created,o.payment_method,o.payment_status,o.delivery_partner,o.delivery_phone,o.items,r.name restaurant_name FROM orders o LEFT JOIN restaurants r ON r.id=o.restaurant_id WHERE o.user_id=? ORDER BY o.created DESC',(u['id'],)):
            item=dict(row)
            item['items']=json.loads(item['items']) if isinstance(item.get('items'),str) else (item.get('items') or [])
            rows.append(item)
        return rows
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
    with conn() as c:r=c.execute('SELECT name,city,lat,lng FROM restaurants WHERE id=?',(order['restaurant_id'],)).fetchone()
    address=order.get('address_snapshot') or {}
    city=(address.get('city') or r['city']) if address else r['city']
    coordinate_source=address.get('coordinate_source','city_fallback')
    fallback=coordinate_source=='city_fallback' or address.get('lat') is None or address.get('lng') is None
    destination=(address.get('lat'),address.get('lng')) if not (address.get('lat') is None or address.get('lng') is None) else CITY_CENTERS.get(city,CITY_CENTERS[r['city']])
    if fallback:destination=CITY_CENTERS.get(city,CITY_CENTERS[r['city']])
    origin=(r['lat'],r['lng'])
    distance=haversine(origin[0],origin[1],destination[0],destination[1])
    travel=math.ceil(distance/float(os.getenv('DELIVERY_SPEED_KMH','24'))*60)
    eta=max(0,(order['items'][0].get('delivery_eta_minutes',20+travel) if order['items'] else 20+travel)-current_step*4)
    partner_position=simulated_partner_position(origin,destination,order['status'])
    eta_accuracy='approximate' if fallback else 'simulated'
    eta_basis='City-centre approximation; no confirmed customer GPS route is available.' if fallback else 'Confirmed address coordinates with a straight-line simulated route.'
    return {'order_id':oid,'status':order['status'],'payment_status':order.get('payment_status'),'payment_method':order.get('payment_method'),'delivery_partner':order.get('delivery_partner'),'delivery_phone':order.get('delivery_phone'),'eta_minutes':eta,'eta_accuracy':eta_accuracy,'eta_basis':eta_basis,'restaurant':{'name':r['name'],'lat':r['lat'],'lng':r['lng']},'delivery_address':address,'route':{'type':'coordinate','origin':list(origin),'destination':list(destination),'fallback_used':fallback,'coordinate_source':coordinate_source,'distance_km':round(distance,2)},'partner_position':partner_position,'timeline':[{'label':label,'complete':i<=current_step,'current':i==current_step} for i,label in enumerate(labels)],'simulated':True,'location_note':'Simulated movement between the dataset restaurant coordinate and the confirmed address or clearly labelled city-centre fallback.'}
@app.post('/api/orders/{oid}/cancel')
async def cancel_order(oid:str,u=Depends(current)):
    with conn() as c:
        o=c.execute('SELECT status FROM orders WHERE id=? AND user_id=?',(oid,u['id'])).fetchone()
        if not o:raise HTTPException(404,'Order not found')
        if o['status'] not in ('PLACED','ACCEPTED'):raise HTTPException(409,'Order can no longer be cancelled')
        now=datetime.now(timezone.utc).isoformat()
        order=c.execute('SELECT delivery_partner FROM orders WHERE id=?',(oid,)).fetchone()
        c.execute("UPDATE orders SET status='CANCELLED' WHERE id=?",(oid,))
        c.execute("INSERT INTO order_status_history(order_id,status,created) VALUES(?,'CANCELLED',?)",(oid,now))
        c.execute("UPDATE order_delivery_assignments SET status='CANCELLED',release_at=? WHERE order_id=?",(now,oid))
        if order:c.execute('UPDATE delivery_partners SET available=1 WHERE name=?',(order['delivery_partner'],))
    await broadcast_order_event(oid,{'type':'order_status','status':'CANCELLED','created':now,'source':'backend'})
    return {'order_id':oid,'status':'CANCELLED'}

order_ws_connections:dict[str,set[WebSocket]]={}

async def broadcast_order_event(order_id:str,event:dict):
    payload=json.dumps(event,ensure_ascii=False)
    for socket in list(order_ws_connections.get(order_id,set())):
        try:await socket.send_text(payload)
        except Exception:
            order_ws_connections[order_id].discard(socket)
    if os.getenv('REDIS_URL'):
        try:
            from redis.asyncio import Redis
            redis_client=Redis.from_url(os.getenv('REDIS_URL'),decode_responses=True,socket_connect_timeout=2,socket_timeout=2)
            await redis_client.publish(f'twiggy:orders:{order_id}',payload)
            await redis_client.aclose()
        except Exception:
            pass

@app.websocket('/ws/orders/{oid}')
async def order_tracking_ws(websocket:WebSocket,oid:str):
    token=websocket.query_params.get('token','')
    if not token:
        await websocket.close(code=1008)
        return
    try:
        uid=jwt.decode(token,SECRET,algorithms=['HS256'])['sub']
        with conn() as c:
            owned=c.execute('SELECT id FROM orders WHERE id=? AND user_id=?',(oid,uid)).fetchone()
        if not owned:
            await websocket.close(code=1008)
            return
    except Exception:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    order_ws_connections.setdefault(oid,set()).add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        order_ws_connections[oid].discard(websocket)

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
                    if cur.rowcount:
                        c.execute('UPDATE orders SET tracking_step=? WHERE id=?',(states.index(next_status),order['id']))
                        c.execute('INSERT INTO order_status_history(order_id,status,created) VALUES(?,?,?)',(order['id'],next_status,now))
                        await broadcast_order_event(order['id'],{'type':'order_status','status':next_status,'created':now,'source':'backend'})
                        if next_status=='DELIVERED':
                            assigned=c.execute('SELECT delivery_partner FROM orders WHERE id=?',(order['id'],)).fetchone()
                            if assigned:c.execute('UPDATE delivery_partners SET available=1 WHERE name=?',(assigned['delivery_partner'],))
                            c.execute("UPDATE order_delivery_assignments SET status='DELIVERED',release_at=? WHERE order_id=?",(now,order['id']))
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
            if o:
                tracking=order_tracking(oid,u)
                yield 'event: location_update\ndata: '+json.dumps({'status':tracking['status'],'eta_minutes':tracking['eta_minutes'],'eta_accuracy':tracking['eta_accuracy'],'eta_basis':tracking['eta_basis'],'partner_position':tracking['partner_position'],'route':tracking['route'],'location_note':tracking['location_note']})+'\n\n'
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
    category_aliases={'Cafe':('cafe','cafes','café','cafés')}
    wanted=next((k for k in sorted(CATEGORIES[1:],key=len,reverse=True) if any(term in low for term in category_aliases.get(k,(k.lower(),k.lower().rstrip('s'))))),'All Eats')
    rows=[x for x in rows if matches_category(x['cuisine'],x['name'],wanted)]
    candidates=[]
    for raw in rows:
        d=rowdict(raw);ok,_=validate_dish(d,u['diet'],u['allergens'])
        if ok and ('spicy' not in low or d['spice_level']>=4):candidates.append(d)
    if not candidates:return {'reply':'I could not find a dish I can verify against your restrictions and budget in that category. Would you like to choose another category?','category':wanted,'events':[{'tool':'search_menu','status':'no safe matches'}]}
    d=candidates[0]
    return {'reply':f"A suitable option is {d['name']} from {d['restaurant_name']} for ₹{d['price']}. It is listed as {d['veg_type']} and its recorded allergens are {', '.join(d['allergens']) or 'none listed'}. Would you like me to add it to your cart?",'category':wanted,'suggestion':{'dish_id':d['id'],'id':d['id'],'restaurant_id':d['restaurant_id'],'name':d['name'],'restaurant_name':d['restaurant_name'],'city':d['city'],'image_path':city_dish_image_path(d['city'],d['id']),'price':d['price'],'veg_type':d['veg_type'],'spice_level':d['spice_level'],'allergens':d['allergens'],'jain_friendly':d['jain_friendly'],'prep_minutes':d['prep_minutes'],'rating':d['rating']},'events':[{'tool':'search_menu','status':'complete','matches':len(candidates)},{'tool':'guardrails','status':'passed'}]}

@app.get('/api/genie/conversations')
def genie_conversations(u=Depends(current)):
    with conn() as c:return [dict(x) for x in c.execute('SELECT id,created,updated FROM agent_conversations WHERE user_id=? ORDER BY updated DESC LIMIT 50',(u['id'],))]
@app.get('/api/genie/conversations/{cid}')
def genie_conversation(cid:str,u=Depends(current)):
    with conn() as c:
        conversation=c.execute('SELECT state FROM agent_conversations WHERE id=? AND user_id=?',(cid,u['id'])).fetchone()
        if not conversation:raise HTTPException(404,'Conversation not found')
        messages=[dict(x) for x in c.execute('SELECT role,content,tool_events,created FROM agent_messages WHERE conversation_id=? ORDER BY created',(cid,))]
    saved=json.loads(conversation['state']) if conversation['state'] else {}
    if messages and messages[-1]['role']=='assistant' and saved.get('approval'):
        messages[-1]['approval']=saved['approval']
    if messages and messages[-1]['role']=='assistant' and saved.get('recommended_dish'):
        messages[-1]['recommendations']=[saved['recommended_dish']]
    return messages

def _claim_genie_approval(approval_id:str,user_id:str,conversation_id:str,decision:str,created:str)->bool:
    """Atomically claim a one-shot approval action across workers."""
    try:
        with conn() as c:
            c.execute('INSERT INTO agent_approval_claims(approval_id,user_id,conversation_id,decision,status,created) VALUES(?,?,?,?,?,?)',(approval_id,user_id,conversation_id,decision,'PROCESSING',created))
        return True
    except Exception:
        return False

def _genie_recommendations(state:dict, fallback:dict|None=None)->list[dict]:
    candidates=state.get('dish_candidates') or []
    if candidates:
        unique=[];seen=set()
        for d in candidates:
            key=(d.get('id'),d.get('restaurant_id'))
            if not key[0] or key in seen:continue
            seen.add(key)
            unique.append({field:d.get(field) for field in ('id','name','restaurant_id','restaurant_name','city','image_path','price','veg_type','spice_level','allergens','jain_friendly','prep_minutes','rating','restaurant_rating','delivery_eta_minutes','recommendation_reason','allergen_assessment')})
            if len(unique)==5:break
        if unique:return unique
    for item in state.get('tool_results',[]):
        rows=item.get('result')
        if item.get('tool')=='search_dishes' and isinstance(rows,list):
            unique=[]
            seen=set()
            for d in rows:
                key=(d.get('id'),d.get('restaurant_id'))
                if key in seen:continue
                seen.add(key)
                unique.append({key:d.get(key) for key in ('id','name','restaurant_id','restaurant_name','city','image_path','price','veg_type','spice_level','allergens','jain_friendly','prep_minutes','rating','restaurant_rating','delivery_eta_minutes','recommendation_reason','allergen_assessment')})
            return unique[:5]
    recommended=state.get('recommended_dish')
    if recommended:return [recommended]
    if fallback and fallback.get('suggestion'):return [fallback['suggestion']]
    return []

@app.post('/api/genie/chat/stream')
def genie_chat_stream(x:GenieChatIn,u=Depends(current),authorization:Optional[str]=Header(None)):
    cid=x.conversation_id or str(uuid.uuid4());now=datetime.now(timezone.utc).isoformat()
    approval_resume=None;approval_claim_id=None
    with conn() as c:
        existing=c.execute('SELECT id,state FROM agent_conversations WHERE id=? AND user_id=?',(cid,u['id'])).fetchone()
        if x.conversation_id and not existing:raise HTTPException(404,'Conversation not found')
        if not existing:c.execute('INSERT INTO agent_conversations VALUES(?,?,?,?,?)',(cid,u['id'],'{}',now,now))
        saved=json.loads(existing['state']) if existing and isinstance(existing['state'],str) and existing['state'] else (existing['state'] or {} if existing else {})
        saved_approval=saved.get('approval') or {}
        if x.approval_decision:
            if not x.approval_id:raise HTTPException(422,'Approval ID is required.')
            if (saved_approval.get('status')!='WAITING_FOR_APPROVAL' or saved_approval.get('approval_id')!=x.approval_id or saved_approval.get('user_id')!=u['id'] or saved_approval.get('conversation_id')!=cid):
                raise HTTPException(409,'This order approval is stale, invalid, or belongs to another user.')
            approval_resume={'decision':x.approval_decision,'approval_id':x.approval_id,'user_id':u['id'],'conversation_id':cid,'payment_method':saved_approval.get('payment_method'),'total':saved_approval.get('preview',{}).get('total')}
            if not _claim_genie_approval(x.approval_id,u['id'],cid,x.approval_decision,now):
                raise HTTPException(409,'This approval has already been submitted.')
            approval_claim_id=x.approval_id
        elif saved_approval.get('status')=='WAITING_FOR_APPROVAL' or saved.get('pending_confirmation'):
            raise HTTPException(409,'Use the approve or reject action on the pending order summary.')
        c.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),cid,'user',x.message,'[]',now));c.execute('UPDATE agent_conversations SET updated=? WHERE id=? AND user_id=?',(now,cid,u['id']))
    access_token=authorization[7:] if authorization and authorization.startswith('Bearer ') else ''
    async def stream():
        from .genie import run_genie,stream_final_reply,detect_language
        genie_user={**u,'city':x.city or u['city']}
        language=detect_language(x.message,x.language or saved.get('language') or 'en-IN')
        state={'user':genie_user,'conversation_id':cid,'message':x.message,'token':access_token,'language':language}
        yield 'event: conversation\ndata: '+json.dumps({'conversation_id':cid})+'\n\n'
        try:
            state=await run_genie(state,resume=approval_resume) if approval_resume is not None else await run_genie(state)
            interrupt_items=state.get('__interrupt__') if isinstance(state,dict) else None
            if interrupt_items:
                interrupt_item=interrupt_items[0] if isinstance(interrupt_items,(list,tuple)) else interrupt_items
                approval_payload=getattr(interrupt_item,'value',interrupt_item)
                if isinstance(approval_payload,dict) and approval_payload.get('type')=='order_approval':
                    state['approval']={
                        'status':'WAITING_FOR_APPROVAL',
                        'approval_id':approval_payload.get('approval_id'),
                        'user_id':approval_payload.get('user_id'),
                        'conversation_id':approval_payload.get('conversation_id'),
                        'payment_method':approval_payload.get('payment_method'),
                        'preview':approval_payload.get('preview'),
                        'expires_at':time.time()+300,
                    }
            for event in state.get('tool_events',[]):yield 'event: tool\ndata: '+json.dumps(event,ensure_ascii=False)+'\n\n'
            chunks=[]
            async for text in stream_final_reply(state):
                chunks.append(text);yield 'event: token\ndata: '+json.dumps({'text':text},ensure_ascii=False)+'\n\n'
            answer=''.join(chunks).strip() or state.get('response','I could not complete that request.')
            now=datetime.now(timezone.utc).isoformat();serialized=json.dumps(state.get('tool_events',[]),ensure_ascii=False);                        saved_state=json.dumps({'pending_confirmation':state.get('pending_confirmation'),'constraints':state.get('constraints',{}),'approval':state.get('approval'),'pending_payment_selection':state.get('pending_payment_selection',False),'recommended_dish':state.get('recommended_dish'),'dish_candidates':state.get('dish_candidates',[]),'pending_dish_choice':state.get('pending_dish_choice',[]),'pending_dish_quantity':state.get('pending_dish_quantity'),'language':language})
            with conn() as c:
                c.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),cid,'assistant',answer,serialized,now));c.execute('UPDATE agent_conversations SET state=?,updated=? WHERE id=? AND user_id=?',(saved_state,now,cid,u['id']))
                if approval_claim_id:c.execute('UPDATE agent_approval_claims SET status=? WHERE approval_id=? AND user_id=?',(state.get('approval',{}).get('status','COMPLETED'),approval_claim_id,u['id']))
            yield 'event: done\ndata: '+json.dumps({'conversation_id':cid,'response':answer,'recommendations':_genie_recommendations(state),'category':state.get('constraints',{}).get('category'),'approval':state.get('approval')},ensure_ascii=False)+'\n\n'
        except Exception as exc:
            # Provider errors can contain request fragments, addresses, or echoed
            # credentials. Record only the exception class, never raw error text.
            logger.warning("Genie AI request failed (%s)",type(exc).__name__)
            fallback_used=True
            # Keep Genie useful when the provider is unavailable or its key/model is
            # rejected. Commerce actions still require the normal backend guards.
            rejected=any(event.get('tool')=='preview_order' and event.get('status')=='rejected' for event in state.get('tool_events',[])) if 'state' in locals() else False
            if rejected:
                answer=state.get('response','I will not place the order. Your cart is unchanged.')
                events=state.get('tool_events',[])
                fallback_used=False
            elif 'state' in locals() and state.get('tool_results') and any(item.get('tool') in ('add_to_cart','update_cart_quantity','get_menu','recommend_contextual_dishes') for item in state.get('tool_results',[])):
                answer=state.get('response') or ('I found catalogue recommendations for you.' if any(item.get('tool')=='recommend_contextual_dishes' for item in state.get('tool_results',[])) else 'Your verified cart operation was completed.')
                events=state.get('tool_events',[])
                fallback_used=False
            elif 'state' in locals() and state.get('tool_results'):
                answer='I checked the request with Twiggy’s ordering services, but the AI reply service is unavailable. Please review the actual results shown in your cart and orders before continuing.'
                events=state.get('tool_events',[])
            else:
                fallback=genie_chat({'message':x.message},genie_user)
                answer=f"{fallback['reply']} Verified menu fallback used because the AI reply service is unavailable."
                events=fallback.get('events',[])
                if fallback.get('suggestion') and 'state' in locals():
                    state['recommended_dish']=fallback['suggestion']
            now=datetime.now(timezone.utc).isoformat();serialized=json.dumps(events,ensure_ascii=False)
            saved_state=json.dumps({'pending_confirmation':state.get('pending_confirmation'),'constraints':state.get('constraints',{}),'approval':state.get('approval'),'pending_payment_selection':state.get('pending_payment_selection',False),'recommended_dish':state.get('recommended_dish'),'dish_candidates':state.get('dish_candidates',[]),'pending_dish_choice':state.get('pending_dish_choice',[]),'pending_dish_quantity':state.get('pending_dish_quantity'),'language':language}) if 'state' in locals() else '{}'
            with conn() as c:
                c.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),cid,'assistant',answer,serialized,now));c.execute('UPDATE agent_conversations SET state=?,updated=? WHERE id=? AND user_id=?',(saved_state,now,cid,u['id']))
                if approval_claim_id:c.execute('UPDATE agent_approval_claims SET status=? WHERE approval_id=? AND user_id=?',('FAILED',approval_claim_id,u['id']))
            if fallback_used:
                yield 'event: fallback\ndata: '+json.dumps({'message':'AI reply unavailable; verified deterministic fallback used.'})+'\n\n'
            yield 'event: done\ndata: '+json.dumps({'conversation_id':cid,'response':answer,'fallback':fallback_used,'recommendations':_genie_recommendations(state if 'state' in locals() else {},fallback if 'fallback' in locals() else None),'category':fallback.get('category') if 'fallback' in locals() else None,'approval':state.get('approval') if 'state' in locals() else None},ensure_ascii=False)+'\n\n'
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})

# Register the official SDK MCP Streamable HTTP application at /mcp.
from . import mcp_server as _mcp_server
