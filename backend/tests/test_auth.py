"""Authentication and profile tests through the real app and a temporary MySQL database."""

import json
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from app.auth.tokens import ALGORITHM, AUDIENCE, ISSUER, decode_token
from app.config import JwtSettings
from app.database.connection import open_connection
from app.database.queries import execute, fetch_all, fetch_one
from app.guardrails.allergens import canonical_allergens
from app.main import create_app
from app.scripts.migrate import migrate

SECRET = "test-only-secret-" + "x" * 32
JWT = JwtSettings(secret=SECRET)
PASSWORD = "correct horse battery"
EVAL = {"diet": "veg", "allergens": ["peanuts"], "city": "Madurai", "budget": 500}


@pytest.fixture
def client(test_db):
    migrate(test_db)
    with TestClient(create_app(test_db, JWT)) as test_client:
        yield test_client


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def signup(client, email="a@example.com"):
    response = client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


def query(db, sql, params=()):
    with open_connection(db) as connection:
        return fetch_all(connection, sql, params)


def user_count(db):
    return query(db, "SELECT COUNT(*) AS n FROM users")[0]["n"]


# Registration and login


def test_signup_hashes_password_and_creates_own_profile(client, test_db):
    token = signup(client, "New.User@Example.com")
    row = query(test_db, "SELECT email, password_hash FROM users")[0]
    assert row["email"] == "new.user@example.com"
    assert row["password_hash"].startswith("$argon2id$") and PASSWORD not in row["password_hash"]
    assert client.get("/api/profile", headers=bearer(token)).json() == {
        "email": "new.user@example.com",
        "full_name": None,
        "diet": None,
        "allergens": None,
        "default_budget": None,
        "city": None,
        "address": None,
    }


def test_duplicate_email_is_rejected_case_insensitively(client, test_db):
    signup(client)
    body = {"email": "A@EXAMPLE.COM", "password": PASSWORD}
    assert client.post("/api/auth/signup", json=body).status_code == 409
    assert user_count(test_db) == 1


def test_login_and_identical_failures(client):
    signup(client)
    good = client.post("/api/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    assert good.status_code == 200
    token = good.json()["access_token"]
    assert client.get("/api/profile", headers=bearer(token)).status_code == 200
    wrong = client.post("/api/auth/login", json={"email": "a@example.com", "password": "nope"})
    unknown = client.post("/api/auth/login", json={"email": "z@example.com", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_validation_errors_do_not_echo_the_password(client):
    response = client.post(
        "/api/auth/signup", json={"email": "a@example.com", "password": "short7!"}
    )
    assert response.status_code == 422 and "short7!" not in response.text


# Tokens


def test_logout_revokes_only_that_token(client):
    first = signup(client)
    body = {"email": "a@example.com", "password": PASSWORD}
    second = client.post("/api/auth/login", json=body).json()["access_token"]
    assert client.post("/api/auth/logout", headers=bearer(first)).status_code == 204
    assert client.get("/api/profile", headers=bearer(first)).status_code == 401
    assert client.post("/api/auth/logout", headers=bearer(first)).status_code == 401
    assert client.get("/api/profile", headers=bearer(second)).status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", "/api/profile"), ("patch", "/api/profile"), ("post", "/api/auth/logout")],
)
def test_missing_token(client, method, path):
    response = client.request(method, path, json={} if method == "patch" else None)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def forged(user_id, *, secret=SECRET, algorithm=ALGORITHM, drop=None, **changes):
    now = int(time.time())
    claims = {
        "sub": str(user_id),
        "jti": "0" * 32,
        "iat": now,
        "exp": now + 600,
        "iss": ISSUER,
        "aud": AUDIENCE,
    } | changes
    claims.pop(drop, None)
    return jwt.encode(claims, secret, algorithm=algorithm)


def test_invalid_and_expired_tokens(client):
    user_id = decode_token(JWT, signup(client)).user_id
    assert client.get("/api/profile", headers=bearer(forged(user_id))).status_code == 200
    bad = {
        "garbage": "not-a-token",
        "expired": forged(user_id, exp=int(time.time()) - 1),
        "wrong secret": forged(user_id, secret="y" * 48),
        "unsigned": forged(user_id, secret=None, algorithm="none"),
        "wrong issuer": forged(user_id, iss="someone-else"),
        "wrong audience": forged(user_id, aud="someone-else"),
        "no expiry": forged(user_id, drop="exp"),
        "no jti": forged(user_id, drop="jti"),
        "unknown user": forged(999999),
    }
    for reason, token in bad.items():
        assert client.get("/api/profile", headers=bearer(token)).status_code == 401, reason


# Profiles and isolation


def test_profile_update_is_partial_and_persisted(client):
    headers = bearer(signup(client))
    body = {
        "diet": "jain",
        "allergens": ["dairy", "Peanuts"],
        "default_budget": 349.5,
        "city": "Pune",
        "address": "12 Test Road",
    }
    assert client.patch("/api/profile", json=body, headers=headers).status_code == 200
    changed = client.patch("/api/profile", json={"city": "Delhi"}, headers=headers).json()
    assert changed == changed | body | {"city": "Delhi"}
    assert client.get("/api/profile", headers=headers).json() == changed


def test_user_a_cannot_reach_user_b(client, test_db):
    a = signup(client)
    b = signup(client, "b@example.com")
    client.patch("/api/profile", json={"address": "B's home"}, headers=bearer(b))
    b_id = decode_token(JWT, b).user_id

    seen = client.get(f"/api/profile?user_id={b_id}", headers=bearer(a)).json()
    assert seen["email"] == "a@example.com" and seen["address"] is None
    assert client.get(f"/api/profile/{b_id}", headers=bearer(a)).status_code == 404
    body = {"user_id": b_id, "address": "changed by A"}
    assert client.patch("/api/profile", json=body, headers=bearer(a)).status_code == 422
    client.patch("/api/profile", json={"address": "A's home"}, headers=bearer(a))
    assert client.get("/api/profile", headers=bearer(b)).json()["address"] == "B's home"

    # Swapping the subject breaks the signature.
    header, _, signature = a.split(".")
    other_payload = b.split(".")[1]
    spliced = f"{header}.{other_payload}.{signature}"
    assert client.get("/api/profile", headers=bearer(spliced)).status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {"default_budget": 0},
        {"default_budget": -5},
        {"default_budget": "500"},
        {"default_budget": 1.234},
        {"default_budget": 100000000},
        {"diet": "vegan"},
        {"diet": "egg"},
        {"diet": None},
        {"allergens": None},
        {"allergens": ["sesame"]},
        {"allergens": "peanut"},
        {"city": "   "},
        {"city": "\ud800"},
    ],
)
def test_invalid_profile_values(client, body):
    headers = bearer(signup(client)) | {"Content-Type": "application/json"}
    response = client.patch("/api/profile", content=json.dumps(body), headers=headers)
    assert response.status_code == 422, response.text


def test_allergen_aliases_map_to_dataset_identifiers():
    assert canonical_allergens(["Peanuts", "milk", "tree nuts"]) == {"peanut", "dairy", "tree_nut"}


# Evaluation token


@pytest.mark.parametrize("diet", ["veg", "nonveg", "jain", "eggetarian"])
def test_eval_token_stores_the_exact_profile(client, diet):
    response = client.post("/api/eval/token", json=EVAL | {"diet": diet})
    assert response.status_code == 200
    assert list(response.json()) == ["token"]
    profile = client.get("/api/profile", headers=bearer(response.json()["token"])).json()
    assert profile["diet"] == diet
    assert profile["allergens"] == ["peanuts"]  # exactly as submitted
    assert profile["city"] == "Madurai" and profile["default_budget"] == 500
    assert profile["address"] is None


def test_eval_token_creates_a_new_user_each_time(client, test_db):
    tokens = [client.post("/api/eval/token", json=EVAL).json()["token"] for _ in range(3)]
    assert len({decode_token(JWT, t).user_id for t in tokens}) == 3
    assert user_count(test_db) == 3
    assert query(test_db, "SELECT COUNT(*) AS n FROM user_profiles")[0]["n"] == 3


def test_eval_users_cannot_log_in(client, test_db):
    client.post("/api/eval/token", json=EVAL)
    email = query(test_db, "SELECT email FROM users")[0]["email"]
    response = client.post("/api/auth/login", json={"email": email, "password": "!"})
    assert response.status_code in (401, 422)


def test_eval_budget_may_be_omitted(client):
    body = {key: value for key, value in EVAL.items() if key != "budget"}
    token = client.post("/api/eval/token", json=body).json()["token"]
    assert client.get("/api/profile", headers=bearer(token)).json()["default_budget"] is None


@pytest.mark.parametrize(
    "body",
    [
        EVAL | {"budget": -1},
        EVAL | {"budget": 0},
        EVAL | {"budget": True},
        EVAL | {"budget": "500"},
        EVAL | {"budget": None},
        EVAL | {"budget": float("nan")},
        EVAL | {"budget": float("inf")},
        EVAL | {"diet": "vegan"},
        EVAL | {"allergens": ["sesame"]},
        EVAL | {"allergens": [1]},
        EVAL | {"city": ""},
        EVAL | {"user_id": 1},
        {key: value for key, value in EVAL.items() if key != "diet"},
        {key: value for key, value in EVAL.items() if key != "allergens"},
        {key: value for key, value in EVAL.items() if key != "city"},
    ],
)
def test_eval_rejects_bad_input_without_creating_a_user(client, test_db, body):
    response = client.post(
        "/api/eval/token", content=json.dumps(body), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422, response.text
    assert user_count(test_db) == 0


def test_failed_profile_write_leaves_no_user(client, test_db):
    with open_connection(test_db) as connection:
        execute(connection, "ALTER TABLE user_profiles DROP COLUMN city")
    assert client.post("/api/eval/token", json=EVAL).status_code == 503
    assert user_count(test_db) == 0


def test_health_and_readiness(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready"}


def test_secret_is_required_and_not_printed():
    with pytest.raises(ValueError) as error:
        JwtSettings(secret="too-short-value")
    assert "too-short-value" not in str(error.value)
    assert SECRET not in repr(JWT)


def test_egg_diet_rows_are_migrated(test_db, monkeypatch, tmp_path):
    from app.scripts import migrate as module

    for path in sorted(module.MIGRATIONS_DIR.glob("00[1-3]_*.sql")):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    real = module.MIGRATIONS_DIR
    monkeypatch.setattr(module, "MIGRATIONS_DIR", tmp_path)
    migrate(test_db)
    with open_connection(test_db) as connection:
        execute(connection, "INSERT INTO users (email, password_hash) VALUES ('e@x.com', 'x')")
        execute(
            connection,
            "INSERT INTO user_profiles (user_id, diet) SELECT id, 'egg' FROM users",
        )
        connection.commit()
    monkeypatch.setattr(module, "MIGRATIONS_DIR", real)
    assert migrate(test_db) == [
        "004_auth.sql",
        "005_catalog_indexes.sql",
        "006_checkout.sql",
        "007_cart_budget.sql",
    ]
    with open_connection(test_db) as connection:
        assert fetch_one(connection, "SELECT diet FROM user_profiles")["diet"] == "eggetarian"
