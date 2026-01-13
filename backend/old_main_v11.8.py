# добавили синхронную обработку с motor, стало страннр, откатываю тесты на версию с mongoClient
# добавлен refresh токен, он передается в теле запроса, а не через cookie

# новые схемы валидации, разделенные и дополненные
# починили токен пользователя
# можно сделать декодирование jwt на фронте вместо local storage
# добавлен эндпоинт для регистрации разработчиков
# добавлен механизм автоматического обновления JWT токена

from fastapi import FastAPI, HTTPException, Depends, Body
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.middleware.cors import CORSMiddleware
from passlib.context import CryptContext
from datetime import datetime, timedelta
from jose import JWTError, jwt
from typing import Dict, List, Optional, Union, Any
from pydantic import BaseModel, Field
from bson import ObjectId
import json
import re
import logging
import jsonschema
from pymongo.errors import DuplicateKeyError
import uuid
from motor.motor_asyncio import AsyncIOMotorClient

# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Подключение к MongoDB
client = AsyncIOMotorClient("mongodb://localhost:27017/")
db = client['games_db']

# Коллекции в MongoDB
games_collection = db['games']
sessions_collection = db['sessions']
developers_collection = db['developers']
users_collection = db['users']
analysis_collection = db['analysis_types']
refresh_tokens_collection = db['refresh_tokens']

# JWT настройки
SECRET_KEY = "mysecretkey"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 3
REFRESH_TOKEN_EXPIRE_DAYS = 7

# Хеширование паролей
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

# Глобальные переменные для путей поиска
game_name_paths = ["Game.GameName", "game.gameName", "Game.gameName", "game.GameName",
                   "gameName", "game_name", "GameName", "Game_Name"]
game_version_paths = ["Game.GameVersion", "game.gameVersion", "Game.gameVersion", "game.GameVersion",
                      "gameVersion", "game_version", "GameVersion", "Game_Version"]
user_id_paths = ["Player.UserID", "player.userId", "Player.userId", "player.UserID",
                 "userId", "user_id", "UserID", "User_Id"]

# Инициализация FastAPI
app = FastAPI(title="Game Analytics API", description="API для универсального анализа игровых данных")

origins = ["http://localhost:5173"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Модели данных
class AnalysisConfig(BaseModel):
    id: str
    name: str
    description: str
    parameters: List[str]
    input_fields: List[str] = []
    field_type: str = "numeric"

class AllAnalysesRequest(BaseModel):
    game_name: str
    game_version: str
    target_field: str
    group_by_field: str
    filter_conditions: Optional[Dict[str, Any]] = None
    limit: Optional[int] = 100000

class UserAnalysisRequest(BaseModel):
    game_name: str
    game_version: str
    user_id: int
    limit: Optional[int] = 1000

class RegisterUserRequest(BaseModel):
    username: str
    password: str
    user_id: int

class RegisterDeveloperRequest(BaseModel):
    username: str
    password: str

class RefreshTokenRequest(BaseModel):
    refresh_token: str

def create_access_token(data: dict, expires_delta: timedelta = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def create_refresh_token(data: dict, expires_delta: timedelta = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS))
    to_encode.update({"exp": expire, "jti": str(uuid.uuid4())})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

async def store_refresh_token(token: str, username: str, user_id: Optional[int] = None, role: str = "user"):
    await refresh_tokens_collection.insert_one({
        "token": token,
        "username": username,
        "user_id": user_id,
        "role": role,
        "created_at": datetime.utcnow(),
        "expires_at": datetime.utcnow() + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    })

async def revoke_refresh_token(token: str):
    await refresh_tokens_collection.delete_one({"token": token})

async def verify_refresh_token(token: str):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        jti = payload.get("jti")
        if not username or not jti:
            return None
        token_data = await refresh_tokens_collection.find_one({"token": token, "username": username})
        if not token_data:
            return None
        if token_data["expires_at"] < datetime.utcnow():
            await revoke_refresh_token(token)
            return None
        return payload
    except JWTError:
        return None

def flatten_dict(d, parent_key='', sep='.'):
    items = []
    for k, v in d.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k
        if isinstance(v, dict):
            items.extend(flatten_dict(v, new_key, sep=sep).items())
        elif isinstance(v, list):
            pass
        else:
            items.append((new_key, v))
    return dict(items)

def is_datetime_like(value):
    if not isinstance(value, str):
        return False
    iso_pattern = r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?([+-]\d{2}:\d{2}|Z)?$'
    return bool(re.match(iso_pattern, value))

def find_datetime_fields(flat_session, target_fields):
    datetime_fields = {}
    datetime_target_fields = set()
    for field in target_fields:
        if field in flat_session and is_datetime_like(flat_session[field]):
            datetime_fields[field] = flat_session[field]
            datetime_target_fields.add(field)
    return datetime_fields, datetime_target_fields

def analyze_session_timing(datetime_fields):
    if not datetime_fields:
        return {"start_field": None, "end_field": None}
    start_keywords = ["start", "begin", "init", "open", "login", "create"]
    end_keywords = ["end", "finish", "complete", "close", "logout", "exit"]
    start_field = None
    for key in datetime_fields:
        key_lower = key.lower()
        if any(keyword in key_lower for keyword in start_keywords):
            start_field = key
            break
    end_field = None
    for key in datetime_fields:
        key_lower = key.lower()
        if any(keyword in key_lower for keyword in end_keywords):
            end_field = key
            break
    if not start_field or not end_field:
        datetime_values = [(key, datetime.fromisoformat(datetime_fields[key].replace("Z", "+00:00")))
                           for key in datetime_fields]
        if datetime_values:
            datetime_values.sort(key=lambda x: x[1])
            if not start_field:
                start_field = datetime_values[0][0]
            if not end_field and len(datetime_values) > 1:
                end_field = datetime_values[-1][0]
    return {"start_field": start_field, "end_field": end_field}


async def extract_field_info(game_name: str, version: str):
    logger.info(f"Извлечение полей для игры {game_name} версии {version}")

    pipeline = [
        {"$match": {
            "game_id": {"$in": await games_collection.distinct("_id", {
                "game_name": game_name,
                "versions.version": version
            })},
            "game_version": version
        }},
        {"$sample": {"size": 100}},  # Восстанавливаем выборку 100 сессий
        {"$project": {"data": 1, "_id": 1}}  # Проецируем data целиком
    ]

    sessions = await sessions_collection.aggregate(pipeline).to_list(None)
    if not sessions:
        logger.warning(f"Сессии для игры {game_name} версии {version} не найдены")
        return {"target_fields": [], "group_by_fields": [], "has_session_duration": False}

    target_fields = []
    group_by_fields = []
    any_session_has_timing = False

    for session in sessions:
        if "data" not in session:
            logger.warning(f"Сессия {session['_id']}: поле data отсутствует")
            continue

        flat_session = flatten_dict(session["data"])
        all_fields = list(flat_session.keys())

        for key, value in flat_session.items():
            key_lower = key.lower()
            if 'results' in key_lower and key not in target_fields:
                target_fields.append(key)
            if ('player' in key_lower or 'device' in key_lower) and key not in group_by_fields:
                if not any(substring in key_lower for substring in ['userid', 'name']):
                    group_by_fields.append(key)

        if not any_session_has_timing:
            datetime_fields, _ = find_datetime_fields(flat_session, all_fields)
            if datetime_fields:
                timing = analyze_session_timing(datetime_fields)
                if timing["start_field"] and timing["end_field"]:
                    any_session_has_timing = True
                    logger.debug(f"Найдены временные метки: start={timing['start_field']}, end={timing['end_field']}")

    if any_session_has_timing:
        target_fields.append("SessionDuration")

    logger.info(f"Результат extract_field_info: target_fields={target_fields}, "
                f"group_by_fields={group_by_fields}, has_session_duration={any_session_has_timing}")
    return {
        "target_fields": sorted(target_fields),
        "group_by_fields": sorted(group_by_fields),
        "has_session_duration": any_session_has_timing
    }

class DSLQuery:
    def __init__(self, analysis_type: str, target_field: str, group_by: str = None):
        self.analysis_type = analysis_type
        self.target_field = target_field
        self.group_by = group_by
        self.filters = {}
        self.pipeline = []
        self.is_duration_field = target_field == "SessionDuration"

    def filter(self, field: str, operator: str, value: Any):
        if operator not in ["eq", "gt", "gte", "lt", "lte", "ne"]:
            raise ValueError(f"Unsupported operator: {operator}")

        operator_map = {
            "eq": "$eq", "gt": "$gt", "gte": "$gte",
            "lt": "$lt", "lte": "$lte", "ne": "$ne"
        }
        if field not in self.filters:
            self.filters[field] = {}
        self.filters[field][operator_map[operator]] = value

    async def is_numeric_field(self):
        pipeline = [
            {"$match": {**self.filters, f"data.{self.group_by}": {"$exists": True}}},
            {"$project": {"is_numeric": {"$in": [{"$type": f"$data.{self.group_by}"}, ["double", "int", "long"]]}}},
            {"$match": {"is_numeric": False}},
            {"$limit": 1}
        ]
        result = await sessions_collection.aggregate(pipeline).to_list(None)
        return len(result) == 0

    async def prepare_for_duration_analysis(self):
        try:
            self.pipeline.append({
                "$addFields": {
                    "duration_minutes": {
                        "$divide": [
                            {"$subtract": [
                                {"$toDate": "$data.Session.SessionEndTime"},
                                {"$toDate": "$data.Session.SessionStartTime"}
                            ]},
                            60000
                        ]
                    }
                }
            })
            return True
        except Exception as e:
            logger.error(f"Ошибка при подготовке анализа длительности сессии: {e}")
            return False

    async def build(self, limit: Optional[int] = None):
        if self.filters:
            updated_filters = {f"data.{k}" if k not in ["game_id", "game_version", "user_id"] else k: v
                              for k, v in self.filters.items()}
            self.pipeline.append({"$match": updated_filters})

        if limit is not None:
            self.pipeline.append({"$sample": {"size": limit}})

        if self.is_duration_field:
            if not await self.prepare_for_duration_analysis():
                return [{"$match": {"_id": None}}]
            actual_target_field = "duration_minutes"
        else:
            actual_target_field = f"data.{self.target_field}"

        if self.group_by:
            is_numeric = await self.is_numeric_field()
            if is_numeric:
                unique_count_pipeline = [
                    {"$match": self.filters},
                    {"$group": {"_id": f"$data.{self.group_by}"}},
                    {"$counts": "unique_count"}
                ]
                unique_count_result = await sessions_collection.aggregate(unique_count_pipeline).to_list(None)
                unique_count = unique_count_result[0]["unique_count"] if unique_count_result else 0

                if unique_count <= 5:
                    self.pipeline.append({
                        "$addFields": {
                            "group": {"$toString": f"$data.{self.group_by}"}
                        }
                    })
                else:
                    min_max_pipeline = [
                        {"$match": self.filters},
                        {"$group": {"_id": None, "min_value": {"$min": f"$data.{self.group_by}"},
                                    "max_value": {"$max": f"$data.{self.group_by}"}}}
                    ]
                    min_max = await sessions_collection.aggregate(min_max_pipeline).to_list(None)
                    if min_max and 'min_value' in min_max[0] and 'max_value' in min_max[0]:
                        min_val = min_max[0]['min_value']
                        max_val = min_max[0]['max_value']
                        if min_val == max_val:
                            self.pipeline.append({"$addFields": {"group": f"{int(min_val)}-{int(max_val)}"}})
                        else:
                            step = (max_val - min_val) / 5
                            boundaries = [int(min_val + i * step) for i in range(5)]
                            boundaries.append(int(max_val + 0.999))
                            boundaries[0] = int(min_val)
                            cases = [
                                {"case": {"$and": [{"$gte": [f"$data.{self.group_by}", boundaries[i]]},
                                                   {"$lt": [f"$data.{self.group_by}", boundaries[i + 1]]}]},
                                 "then": f"{boundaries[i]}-{boundaries[i + 1] - 1}"}
                                for i in range(4)
                            ] + [
                                {"case": {"$and": [{"$gte": [f"$data.{self.group_by}", boundaries[4]]},
                                                   {"$lte": [f"$data.{self.group_by}", boundaries[5]]}]},
                                 "then": f"{boundaries[4]}-{boundaries[5]}"}
                            ]
                            self.pipeline.append({
                                "$addFields": {
                                    "group": {"$switch": {"branches": cases}}
                                }
                            })
                    else:
                        self.pipeline.append({"$addFields": {"group": "No data"}})
            else:
                top_values_pipeline = [
                    {"$match": self.filters},
                    {"$group": {"_id": f"$data.{self.group_by}", "counts": {"$sum": 1}}},
                    {"$sort": {"counts": -1}},
                    {"$limit": 5}
                ]
                top_values = [doc['_id'] for doc in await sessions_collection.aggregate(top_values_pipeline).to_list(None)]
                self.pipeline.append({
                    "$addFields": {
                        "group": {
                            "$cond": {
                                "if": {"$in": [f"$data.{self.group_by}", top_values]},
                                "then": f"$data.{self.group_by}",
                                "else": "Others"
                            }
                        }
                    }
                })

        if self.analysis_type == "max_value":
            self.pipeline.append({"$group": {"_id": "$group", "result": {"$max": f"${actual_target_field}"}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "min_value":
            self.pipeline.append({"$group": {"_id": "$group", "result": {"$min": f"${actual_target_field}"}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "average_value":
            self.pipeline.append(
                {"$group": {"_id": "$group", "sum": {"$sum": f"${actual_target_field}"}, "counts": {"$sum": 1}}})
            self.pipeline.append({"$project": {"_id": 1, "result": {"$divide": ["$sum", "$counts"]}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "median_value":
            self.pipeline.extend([
                {"$group": {"_id": "$group", "values": {"$push": f"${actual_target_field}"}}},
                {"$project": {"_id": 1, "sortedValues": {"$sortArray": {"input": "$values", "sortBy": 1}},
                              "counts": {"$size": "$values"}}},
                {"$project": {
                    "_id": 1,
                    "result": {
                        "$cond": [
                            {"$eq": [{"$mod": ["$counts", 2]}, 0]},
                            {"$avg": [
                                {"$arrayElemAt": ["$sortedValues", {"$subtract": [{"$divide": ["$counts", 2]}, 1]}]},
                                {"$arrayElemAt": ["$sortedValues", {"$divide": ["$counts", 2]}]}
                            ]},
                            {"$arrayElemAt": ["$sortedValues", {"$floor": {"$divide": ["$counts", 2]}}]}
                        ]
                    }
                }}
            ])
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "mode_value":
            self.pipeline.extend([
                {"$group": {"_id": {"group": "$group", "value": f"${actual_target_field}"}, "counts": {"$sum": 1}}},
                {"$sort": {"_id.group": 1, "counts": -1}},
                {"$group": {"_id": "$_id.group", "modeValue": {"$first": "$_id.value"},
                            "modeCount": {"$first": "$counts"}}},
                {"$project": {"_id": 1, "result": "$modeValue", "counts": "$modeCount"}}
            ])
            self.pipeline.append({"$sort": {"_id": 1}})

        return self.pipeline

def create_access_token(data: dict, expires_delta: timedelta = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

async def get_developer(username: str):
    return await developers_collection.find_one({"username": username})

async def authenticate_developer(username: str, password: str):
    developer = await developers_collection.find_one({"username": username})
    if developer and verify_password(password, developer["hashed_password"]):
        return developer
    return None

async def get_user(username: str):
    return await users_collection.find_one({"username": username})

async def authenticate_user(username: str, password: str):
    user = await users_collection.find_one({"username": username})
    if user and verify_password(password, user["hashed_password"]):
        return user
    return None

async def get_current_developer(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Неверный токен")
        developer = await developers_collection.find_one({"username": username})
        if developer is None:
            raise HTTPException(status_code=401, detail="Разработчик не найден")
        return developer
    except JWTError:
        raise HTTPException(status_code=401, detail="Неверный токен")

async def get_current_user(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Неверный токен")
        user = await users_collection.find_one({"username": username})
        if user is None:
            raise HTTPException(status_code=401, detail="Пользователь не найден")
        return user
    except JWTError:
        raise HTTPException(status_code=401, detail="Неверный токен")

async def get_current_user_or_developer(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Неверный токен")

        developer = await get_developer(username)
        if developer:
            return {"type": "developer", "data": developer}

        user = await get_user(username)
        if user:
            return {"type": "user", "data": user}

        raise HTTPException(status_code=401, detail="Пользователь или разработчик не найден")
    except JWTError:
        raise HTTPException(status_code=401, detail="Неверный токен")


@app.post("/token")
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    developer = await authenticate_developer(form_data.username, form_data.password)
    if developer:
        access_token = create_access_token(data={"sub": developer["username"]})
        refresh_token = create_refresh_token(data={"sub": developer["username"]})
        await store_refresh_token(refresh_token, developer["username"], role="developer")
        logger.info(f"Токены созданы для разработчика: {form_data.username}")
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "role": "developer"
        }

    user = await authenticate_user(form_data.username, form_data.password)
    if user:
        user_id = user.get("user_id")
        if user_id is None:
            logger.error(f"У пользователя {form_data.username} отсутствует user_id")
            raise HTTPException(status_code=500, detail="У пользователя отсутствует user_id")
        access_token = create_access_token(data={"sub": user["username"], "user_id": user_id})
        refresh_token = create_refresh_token(data={"sub": user["username"], "user_id": user_id})
        await store_refresh_token(refresh_token, user["username"], user_id=user_id, role="user")
        logger.info(f"Токены созданы для пользователя: {form_data.username}, user_id: {user_id}")
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "role": "user",
            "user_id": user_id
        }

    logger.warning(f"Неудачная попытка авторизации: username={form_data.username}")
    raise HTTPException(status_code=401, detail="Неверное имя пользователя или пароль")

@app.post("/refresh-token/")
async def refresh_token(request: RefreshTokenRequest):
    payload = await verify_refresh_token(request.refresh_token)
    if not payload:
        logger.warning("Неверный или истёкший refresh-токен")
        raise HTTPException(status_code=401, detail="Неверный или истёкший refresh-токен")

    username = payload.get("sub")
    user_id = payload.get("user_id")
    role = (await refresh_tokens_collection.find_one({"token": request.refresh_token}))["role"]

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    if role == "user" and user_id:
        new_access_token = create_access_token(data={"sub": username, "user_id": user_id}, expires_delta=access_token_expires)
    else:
        new_access_token = create_access_token(data={"sub": username}, expires_delta=access_token_expires)

    await revoke_refresh_token(request.refresh_token)
    new_refresh_token = create_refresh_token(data={"sub": username, "user_id": user_id} if user_id else {"sub": username})
    await store_refresh_token(new_refresh_token, username, user_id=user_id, role=role)

    logger.info(f"Токены обновлены для {role}: {username}")
    return {
        "access_token": new_access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer",
        "role": role,
        "user_id": user_id if user_id else None
    }

@app.post("/register-developer/")
async def register_developer(request: RegisterDeveloperRequest = Body(...)):
    # Проверка уникальности username
    if await developers_collection.find_one({"username": request.username}):
        raise HTTPException(status_code=400, detail="Разработчик с таким именем уже существует")

    # Хеширование пароля
    hashed_password = pwd_context.hash(request.password)

    # Сохранение разработчика
    developer_data = {
        "username": request.username,
        "hashed_password": hashed_password
    }
    try:
        result = await developers_collection.insert_one(developer_data)
        developer_id = str(result.inserted_id)
    except DuplicateKeyError:
        raise HTTPException(status_code=400, detail="Ошибка при регистрации разработчика")

    logger.info(f"Зарегистрирован разработчик: {request.username}, id: {developer_id}")
    return {
        "message": "Разработчик успешно зарегистрирован",
        "username": request.username,
        "developer_id": developer_id
    }

@app.post("/register-user/")
async def register_user(request: RegisterUserRequest = Body(...)):
    # Проверка уникальности username
    if await users_collection.find_one({"username": request.username}):
        raise HTTPException(status_code=400, detail="Пользователь с таким именем уже существует")

    # Проверка user_id <= 0
    if request.user_id <= 0:
        raise HTTPException(status_code=400, detail="UserID должен быть положительным числом")

    # Хеширование пароля
    hashed_password = pwd_context.hash(request.password)

    # Сохранение пользователя
    user_data = {
        "username": request.username,
        "hashed_password": hashed_password,
        "user_id": request.user_id
    }
    try:
        await users_collection.insert_one(user_data)
    except DuplicateKeyError:
        raise HTTPException(status_code=400, detail="Этот UserID уже используется")

    # Проверка наличия сессий
    session_count = await sessions_collection.count_documents({"user_id": request.user_id})

    logger.info(
        f"Зарегистрирован пользователь: {request.username}, user_id: {request.user_id}, найдено сессий: {session_count}")
    return {
        "message": "Пользователь успешно зарегистрирован",
        "username": request.username,
        "user_id": request.user_id,
        "sessions_found": session_count
    }

def check_required_fields(schema: Dict[str, Any], required_paths: List[str], field_name: str) -> str:
    """Проверяет наличие хотя бы одного поля из списка required_paths в схеме."""
    properties = schema.get("properties", {})

    def find_field(path: str) -> bool:
        parts = path.split(".")
        current = properties
        for i, part in enumerate(parts):
            if i == len(parts) - 1:
                # Последняя часть пути должна быть в properties текущего уровня
                if isinstance(current, dict) and "properties" in current:
                    return part in current["properties"]
                return False
            current = current.get(part, {}) if isinstance(current, dict) else {}
            if not current:
                return False
        return False

    for path in required_paths:
        if find_field(path):
            return path

    raise HTTPException(
        status_code=400,
        detail=f"Поле для {field_name} отсутствует. Допустимые названия: {', '.join(required_paths)}"
    )

def check_datetime_fields(schema: Dict[str, Any]) -> List[str]:
    """Проверяет наличие полей типа date-time в Session.SessionResults."""
    flat_schema = flatten_dict(schema.get("properties", {}))
    datetime_fields = [
        path for path, prop in flat_schema.items()
        if isinstance(prop, dict) and prop.get("type") == "string" and prop.get("format") == "date-time"
        and path.startswith("Session.SessionResults")
    ]
    return datetime_fields

@app.get("/validation-requirements/")
async def get_validation_requirements():
    """Возвращает требования к минимальной общей схеме."""
    logger.info("Запрос требований к общей схеме")
    return {
        "general_validation_template": {
            "required_objects": ["Game", "Player", "Session", "Session.SessionResults"],
            "required_fields": {
                "game_name": {
                    "description": "Одно поле для имени игры (type: string)",
                    "allowed_names": game_name_paths
                },
                "game_version": {
                    "description": "Одно поле для версии игры (type: string)",
                    "allowed_names": game_version_paths
                },
                "user_id": {
                    "description": "Одно поле для ID пользователя (type: integer, minimum: 1)",
                    "allowed_names": user_id_paths
                }
            },
            "recommended_fields": {
                "datetime_fields": {
                    "description": (
                        "Два поля типа string (format: date-time) в Session.SessionResults. "
                        "Без них анализ продолжительности сессии и пользовательский анализ не будут доступны."
                    ),
                    "recommended_names": ["TimeStart", "TimeEnd", "StartTime", "EndTime"]
                }
            },
            "example_schema": {
                "$schema": "http://json-schema.org/draft-07/schema#",
                "type": "object",
                "properties": {
                    "Game": {
                        "type": "object",
                        "properties": {
                            "GameName": { "type": "string" },
                            "GameVersion": { "type": "string" }
                        }
                    },
                    "Player": {
                        "type": "object",
                        "properties": {
                            "UserID": { "type": "integer", "minimum": 1 }
                        }
                    },
                    "Session": {
                        "type": "object",
                        "properties": {
                            "SessionResults": {
                                "type": "object",
                                "properties": {
                                    "TimeStart": { "type": "string", "format": "date-time" },
                                    "TimeEnd": { "type": "string", "format": "date-time" }
                                }
                            }
                        },
                        "required": ["SessionResults"]
                    }
                },
                "required": ["Game", "Player", "Session"]
            }
        }
    }

@app.post("/register-game/")
async def register_game(
    game_name: str = Body(...),
    general_validation_template: Optional[Dict[str, Any]] = Body(None),
    version: Optional[str] = Body(None),
    version_validation_template: Optional[Dict[str, Any]] = Body(None),
    developer: dict = Depends(get_current_developer)
):
    """Регистрирует игру и, опционально, её версию."""
    logger.info(f"Регистрация игры: game_name={game_name}, version={version}, developer_id={developer['_id']}")
    if not game_name:
        logger.error("Отсутствует game_name")
        raise HTTPException(status_code=400, detail="Необходимо указать game_name")
    if version and not version_validation_template:
        logger.error("Указана версия, но отсутствует version_validation_template")
        raise HTTPException(
            status_code=400,
            detail="Необходимо указать version_validation_template для указанной версии"
        )
    if version_validation_template and not version:
        logger.error("Указан version_validation_template, но отсутствует версия")
        raise HTTPException(status_code=400, detail="Необходимо указать version")

    # Проверка существующей игры
    existing_game = await games_collection.find_one({"game_name": game_name, "developer_id": developer["_id"]})

    # Если игра новая, general_validation_template обязателен
    if not existing_game and not general_validation_template:
        logger.error("Для новой игры отсутствует general_validation_template")
        raise HTTPException(
            status_code=400,
            detail="Необходимо указать general_validation_template для новой игры"
        )

    # Проверка general_validation_template, если предоставлен
    warnings = []
    if general_validation_template:
        schema_props = general_validation_template.get("properties", {})
        required_objects = ["Game", "Player", "Session"]
        missing_objects = [obj for obj in required_objects if obj not in schema_props]
        if missing_objects:
            logger.error(f"Отсутствуют обязательные объекты: {missing_objects}")
            raise HTTPException(
                status_code=400,
                detail=f"Отсутствуют обязательные объекты в general_validation_template: {', '.join(missing_objects)}"
            )
        if "Session" in schema_props and "SessionResults" not in schema_props.get("Session", {}).get("properties", {}):
            logger.error("Отсутствует Session.SessionResults")
            raise HTTPException(
                status_code=400,
                detail="Объект Session.SessionResults обязателен в general_validation_template"
            )

        # Проверка обязательных полей
        game_name_field = check_required_fields(general_validation_template, game_name_paths, "имени игры")
        game_version_field = check_required_fields(general_validation_template, game_version_paths, "версии игры")
        user_id_field = check_required_fields(general_validation_template, user_id_paths, "ID пользователя")

        # Проверка временных меток
        datetime_fields = check_datetime_fields(general_validation_template)
        if len(datetime_fields) < 2:
            warning_msg = (
                "В Session.SessionResults не найдены два поля типа date-time. "
                "Анализ продолжительности сессии и пользовательский анализ не будут доступны. "
                "Рекомендуемые названия: TimeStart, TimeEnd, StartTime, EndTime, и т.д."
            )
            warnings.append(warning_msg)
            logger.warning(warning_msg)

    # Регистрация или обновление
    if existing_game:
        if version:
            # Проверка, что версия не существует
            if any(v["version"] == version for v in existing_game["versions"]):
                logger.error(f"Версия {version} уже существует для игры {game_name}")
                raise HTTPException(status_code=400, detail="Версия уже существует")
            # Добавление новой версии
            update_data = {
                "$push": {
                    "versions": {
                        "version": version,
                        "version_validation_template": version_validation_template
                    }
                }
            }
            # Обновление general_validation_template, если предоставлен
            if general_validation_template:
                update_data["$set"] = {"general_validation_template": general_validation_template}
            await games_collection.update_one({"_id": existing_game["_id"]}, update_data)
            logger.info(f"Добавлена версия {version} для игры {game_name}")
        elif general_validation_template:
            # Обновление только general_validation_template
            await games_collection.update_one(
                {"_id": existing_game["_id"]},
                {"$set": {"general_validation_template": general_validation_template}}
            )
            logger.info(f"Обновлена общая схема для игры {game_name}")
        else:
            logger.error("Не указаны ни версия, ни general_validation_template")
            raise HTTPException(
                status_code=400,
                detail="Необходимо указать version и version_validation_template или general_validation_template"
            )
    else:
        # Создание новой игры
        game_data = {
            "game_name": game_name,
            "developer_id": developer["_id"],
            "general_validation_template": general_validation_template,
            "versions": []
        }
        if version:
            game_data["versions"].append({
                "version": version,
                "version_validation_template": version_validation_template
            })
        await games_collection.insert_one(game_data)
        logger.info(f"Создана новая игра {game_name} с версией {version if version else 'без версии'}")

    # Формирование ответа
    response = {
        "message": "Игра успешно зарегистрирована или обновлена",
        "required_structure": {
            "required_objects": ["Game", "Player", "Session", "Session.SessionResults"],
            "game_name_field": f"Одно из: {', '.join(game_name_paths)}",
            "game_version_field": f"Одно из: {', '.join(game_version_paths)}",
            "user_id_field": f"Одно из: {', '.join(user_id_paths)}",
            "datetime_fields": (
                "Два поля типа string (format: date-time) в Session.SessionResults. "
                "Рекомендуемые названия: TimeStart, TimeEnd, StartTime, EndTime, и т.д."
            )
        },
        "warnings": warnings
    }
    return response

@app.get("/games/")
async def list_games(current: dict = Depends(get_current_user_or_developer)):
    if current["type"] == "developer":
        # Для разработчиков: возвращаем только их игры
        developer = current["data"]
        games = await games_collection.find(
            {"developer_id": developer["_id"]},
            {"_id": 0, "game_name": 1, "versions.version": 1}
        ).to_list(length=None)
        logger.info(f"Разработчик {developer['username']} запросил список игр: {len(games)} игр найдено")
    else:
        # Для пользователей: возвращаем игры, для которых есть сессии
        user = current["data"]
        # Извлекаем user_id из users_collection
        user_id = user.get("user_id")
        if user_id is None:
            logger.error(f"У пользователя {user['username']} отсутствует user_id")
            raise HTTPException(status_code=500, detail="У пользователя отсутствует user_id")

        # Находим game_id из сессий пользователя
        session_games = await sessions_collection.distinct(
            "game_id",
            {"user_id": user_id}
        )
        logger.debug(f"Найдено {len(session_games)} game_id для user_id={user_id}: {session_games}")

        # Находим игры по game_id
        games = await games_collection.find(
            {"_id": {"$in": session_games}},
            {"_id": 0, "game_name": 1, "versions.version": 1}
        ).to_list(length=None)
        logger.info(f"Пользователь {user['username']} запросил список игр: {len(games)} игр найдено")

    return {
        "games": [
            {"game_name": g["game_name"], "versions": [v["version"] for v in g["versions"]]}
            for g in games
        ]
    }

async def process_session_submission(data: dict, role: str, username: str = None, developer_id: ObjectId = None, user_id: int = None):
    try:
        game_name = extract_field(data, game_name_paths)
        game_version = extract_field(data, game_version_paths)
        session_user_id = extract_field(data, user_id_paths)
    except ValueError as e:
        logger.error(f"Ошибка извлечения полей: {str(e)}")
        raise HTTPException(status_code=400, detail=str(e))

    game = await games_collection.find_one(
        {"game_name": game_name, "versions.version": game_version,
         "developer_id": developer_id if role == "developer" else {"$exists": True}},
        {"_id": 1, "general_validation_template": 1, "versions": 1}
    )
    if not game:
        msg = "Игра не найдена. Сначала зарегистрируйте игру через /register-game/." if role == "developer" else "Игра не найдена"
        logger.error(msg)
        raise HTTPException(status_code=404, detail=msg)

    if role == "user" and session_user_id != user_id:
        logger.error(f"Несоответствие user_id: сессия={session_user_id}, пользователь={user_id}")
        raise HTTPException(status_code=403, detail="Вы можете отправлять сессии только для своего user_id")

    # Валидация по схемам
    try:
        if game.get("general_validation_template"):
            jsonschema.validate(instance=data, schema=game["general_validation_template"])
        version_data = next((v for v in game["versions"] if v["version"] == game_version), None)
        if version_data and version_data.get("version_validation_template"):
            jsonschema.validate(instance=data, schema=version_data["version_validation_template"])
    except jsonschema.exceptions.ValidationError as e:
        logger.error(f"Ошибка валидации сессии: {str(e)}")
        raise HTTPException(status_code=400, detail=f"Некорректные данные сессии: {str(e)}")

    session_data = {
        "game_id": game["_id"],
        "game_version": game_version,
        "user_id": session_user_id,
        "data": data
    }
    logger.info(f"Сохранение сессии: game_name={game_name}, game_version={game_version}, user_id={session_user_id}")
    await sessions_collection.insert_one(session_data)
    return {"message": "Сессия успешно сохранена!"}

def extract_field(data: Dict[str, Any], paths: List[str]) -> Any:
    flat_data = flatten_dict(data)
    for path in paths:
        if path in flat_data:
            return flat_data[path]
    raise ValueError(f"Поле не найдено в {paths}")

@app.get("/game-versions/{game_name}")
async def get_game_versions(game_name: str, current: dict = Depends(get_current_user_or_developer)):
    if current["type"] == "developer":
        # Для разработчиков: возвращаем версии их игр
        developer = current["data"]
        game = await games_collection.find_one(
            {"game_name": game_name, "developer_id": developer["_id"]},
            {"_id": 0, "versions.version": 1}
        )
        if not game:
            logger.warning(f"Игра {game_name} не найдена для developer_id={developer['_id']}")
            raise HTTPException(status_code=404, detail="Игра не найдена")
        logger.info(f"Разработчик {developer['username']} запросил версии игры {game_name}")
    else:
        # Для пользователей: возвращаем версии игры, если есть связанные сессии
        user = current["data"]
        user_id = user.get("user_id")
        if user_id is None:
            logger.error(f"У пользователя {user['username']} отсутствует user_id")
            raise HTTPException(status_code=500, detail="У пользователя отсутствует user_id")

        # Проверяем, есть ли сессии для этой игры и пользователя
        game = await games_collection.find_one(
            {"game_name": game_name},
            {"_id": 1, "versions.version": 1}
        )
        if not game:
            logger.warning(f"Игра {game_name} не найдена")
            raise HTTPException(status_code=404, detail="Игра не найдена")

        # Проверка наличия сессий
        session_exists = await sessions_collection.find_one(
            {"game_id": game["_id"], "user_id": user_id}
        )
        if not session_exists:
            logger.warning(f"Сессии для игры {game_name} и user_id={user_id} не найдены")
            raise HTTPException(status_code=403, detail="У вас нет сессий для этой игры")

        logger.info(f"Пользователь {user['username']} запросил версии игры {game_name}")

    return {"game_name": game_name, "versions": [v["version"] for v in game["versions"]]}

@app.post("/submit-developer-session/")
async def submit_developer_session(data: dict = Body(...), current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "developer":
        logger.error(f"Доступ запрещён: {current['type']} {current['data']['username']}")
        raise HTTPException(status_code=403, detail="Только разработчики могут отправлять сессии от имени разработчика")
    developer = current["data"]
    return process_session_submission(data, role="developer", username=developer["username"],
                                      developer_id=developer["_id"])

@app.post("/submit-user-session/")
async def submit_user_session(data: dict = Body(...), current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "user":
        logger.error(f"Доступ запрещён: {current['type']} {current['data']['username']}")
        raise HTTPException(status_code=403, detail="Только пользователи могут отправлять пользовательские сессии")
    user = current["data"]
    user_id = user.get("user_id")
    if user_id is None:
        logger.error(f"У пользователя {user['username']} отсутствует user_id")
        raise HTTPException(status_code=500, detail="У пользователя отсутствует user_id")
    return process_session_submission(data, role="user", username=user["username"], user_id=user_id)

@app.post("/register-analysis/")
async def register_analysis(analysis: AnalysisConfig = Body(...), developer: dict = Depends(get_current_developer)):
    existing = analysis_collection.find_one({"id": analysis.id})
    if existing:
        raise HTTPException(status_code=400, detail="Такой анализ уже существует")
    analysis_collection.insert_one(analysis.dict())
    return {"message": "Анализ успешно зарегистрирован"}

@app.get("/analysis-types/")
async def list_analysis(developer: dict = Depends(get_current_developer)):
    analyses = list(analysis_collection.find({}, {"_id": 0}))
    return {"analysis_types": analyses}

@app.get("/game-fields/{game_name}/{version}")
async def get_game_fields(game_name: str, version: str, developer: dict = Depends(get_current_developer)):
    logger.info(f"Запрос полей для игры {game_name} версии {version}, developer_id={developer['_id']}")
    game = await games_collection.find_one(
        {"game_name": game_name, "versions.version": version, "developer_id": developer["_id"]})
    if not game:
        logger.warning(f"Игра {game_name} версии {version} не найдена для developer_id={developer['_id']}")
        raise HTTPException(status_code=404, detail="Игра не найдена")
    fields_info = extract_field_info(game_name, version)
    logger.info(f"Поля игры: {fields_info}")
    return fields_info


@app.post("/run-user-analysis/")
async def run_user_analysis(
        request: UserAnalysisRequest = Body(...),
        developer: dict = Depends(get_current_developer)
):
    logger.info(
        f"Запуск анализа для user_id={request.user_id}, game_name={request.game_name}, version={request.game_version}")

    game = await games_collection.find_one(
        {"game_name": request.game_name, "versions.version": request.game_version, "developer_id": developer["_id"]}
    )
    if not game:
        logger.warning(f"Игра {request.game_name} версии {request.game_version} не найдена")
        raise HTTPException(status_code=404, detail="Игра не найдена")

    pipeline = [
        {"$match": {
            "game_id": game["_id"],
            "game_version": request.game_version,
            "user_id": request.user_id
        }},
        {"$project": {"data": 1, "_id": 1, "user_id": 1}},
        {"$limit": request.limit}
    ]

    sessions = await sessions_collection.aggregate(pipeline).to_list(None)
    if not sessions:
        logger.warning(
            f"Сессии не найдены для user_id={request.user_id}, game_id={game['_id']}, version={request.game_version}")
        raise HTTPException(status_code=404, detail=f"Пользователь с UserID {request.user_id} не найден")

    fields_info = await extract_field_info(request.game_name, request.game_version)
    target_fields = fields_info["target_fields"]

    results = {}
    session_time_analysis = {
        "status": "success",
        "message": "",
        "sessions_with_full_timing": 0,
        "sessions_with_partial_timing": 0,
        "sessions_without_timing": 0
    }
    has_any_start_time = False

    for session in sessions:
        if "data" not in session:
            logger.warning(f"Сессия {session['_id']}: поле data отсутствует")
            session_time_analysis["sessions_without_timing"] += 1
            results[str(session["_id"])] = {"has_timing": False, "targets": {}}
            continue

        flat_session = flatten_dict(session["data"])
        session_id = str(session["_id"])
        all_fields = list(flat_session.keys())

        datetime_fields, datetime_target_fields = find_datetime_fields(flat_session, all_fields)
        non_datetime_target_fields = [field for field in target_fields if field not in datetime_target_fields]
        target_values = {field: flat_session[field] for field in non_datetime_target_fields if field in flat_session}

        if not datetime_fields:
            session_time_analysis["sessions_without_timing"] += 1
            results[session_id] = {"has_timing": False, "targets": target_values}
            continue

        timing = analyze_session_timing(datetime_fields)
        start_field = timing["start_field"]
        end_field = timing["end_field"]

        if start_field:
            has_any_start_time = True
            start_time = flat_session[start_field]
            if end_field:
                end_time = flat_session[end_field]
                try:
                    start_dt = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                    end_dt = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
                    duration = (end_dt - start_dt).total_seconds() / 60
                    results[session_id] = {
                        "has_timing": True,
                        "start_time": start_time,
                        "end_time": end_time,
                        "duration_minutes": duration,
                        "targets": target_values
                    }
                    session_time_analysis["sessions_with_full_timing"] += 1
                except Exception as e:
                    logger.error(f"Сессия {session_id}: ошибка обработки времени: {str(e)}")
                    results[session_id] = {
                        "has_timing": True,
                        "start_time": start_time,
                        "end_time": end_time,
                        "duration_minutes": None,
                        "targets": target_values
                    }
                    session_time_analysis["sessions_with_partial_timing"] += 1
            else:
                results[session_id] = {
                    "has_timing": True,
                    "start_time": start_time,
                    "targets": target_values
                }
                session_time_analysis["sessions_with_partial_timing"] += 1
        else:
            session_time_analysis["sessions_without_timing"] += 1
            results[session_id] = {"has_timing": False, "targets": target_values}

    if not has_any_start_time:
        return {
            "game_name": request.game_name,
            "game_version": request.game_version,
            "user_id": request.user_id,
            "sessions": {},
            "time_analysis": {
                "status": "no_timing",
                "message": "Анализ по времени невозможен, так как не найдены временные метки",
                "sessions_with_full_timing": 0,
                "sessions_with_partial_timing": 0,
                "sessions_without_timing": len(sessions)
            }
        }
    elif session_time_analysis["sessions_with_full_timing"] == 0:
        session_time_analysis["status"] = "partial_timing"
        session_time_analysis["message"]: (
            "Анализ продолжительности сессии невозможен, так как не найдено время окончания сессии"
        )

    return {
        "game_name": request.game_name,
        "game_version": request.game_version,
        "user_id": request.user_id,
        "sessions": results,
        "time_analysis": session_time_analysis
    }

@app.post("/run-current-user-analysis/")
async def run_current_user_analysis(
        request: UserAnalysisRequest = Body(...),
        current: dict = Depends(get_current_user_or_developer)
):
    logger.info(f"Запрос анализа от {current['type']} {current['data']['username']}: {request.dict()}")

    if current["type"] != "user":
        logger.warning(f"Доступ запрещен: {current['type']} {current['data']['username']}")
        raise HTTPException(status_code=403, detail="Только пользователи могут запускать анализ")

    user = current["data"]
    token_user_id = user.get("user_id")
    if token_user_id is None:
        logger.error(f"У пользователя {user['username']} отсутствует user_id")
        raise HTTPException(status_code=500, detail="У пользователя отсутствует user_id")

    # Проверка соответствия user_id из токена и запроса
    if token_user_id != request.user_id:
        logger.warning(f"Несоответствие user_id: токен={token_user_id}, запрос={request.user_id}")
        raise HTTPException(status_code=403, detail="Недопустимый user_id")

    logger.info(f"Запуск анализа: user_id={request.user_id}, game_name={request.game_name}, game_version={request.game_version}")

    # Проверка игры
    game = games_collection.find_one(
        {"game_name": request.game_name, "versions.version": request.game_version}
    )
    if not game:
        logger.warning(f"Игра {request.game_name} версии {request.game_version} не найдена")
        raise HTTPException(status_code=404, detail="Игра не найдена")

    # Проверка сессий
    pipeline = [
        {"$match": {
            "game_id": game["_id"],
            "game_version": request.game_version,
            "user_id": request.user_id
        }},
        {"$project": {"data": 1, "_id": 1, "user_id": 1}},
        {"$limit": request.limit}  # Добавляем ограничение
    ]
    sessions = list(sessions_collection.aggregate(pipeline))
    if not sessions:
        logger.warning(f"Сессии не найдены для user_id={request.user_id}, game_id={game['_id']}, version={request.game_version}")
        raise HTTPException(status_code=404, detail="Сессии для вашего пользователя не найдены")

    # Полная логика анализа
    fields_info = extract_field_info(request.game_name, request.game_version)
    target_fields = fields_info["target_fields"]

    results = {}
    session_time_analysis = {
        "status": "success",
        "message": "",
        "sessions_with_full_timing": 0,
        "sessions_with_partial_timing": 0,
        "sessions_without_timing": 0
    }
    has_any_start_time = False

    for session in sessions:
        if "data" not in session:
            logger.warning(f"Сессия {session['_id']}: поле data отсутствует")
            session_time_analysis["sessions_without_timing"] += 1
            results[str(session["_id"])] = {"has_timing": False, "targets": {}}
            continue

        flat_session = flatten_dict(session["data"])
        session_id = str(session["_id"])
        all_fields = list(flat_session.keys())

        datetime_fields, datetime_target_fields = find_datetime_fields(flat_session, all_fields)
        non_datetime_target_fields = [field for field in target_fields if field not in datetime_target_fields]
        target_values = {field: flat_session[field] for field in non_datetime_target_fields if field in flat_session}

        if not datetime_fields:
            session_time_analysis["sessions_without_timing"] += 1
            results[session_id] = {"has_timing": False, "targets": target_values}
            continue

        timing = analyze_session_timing(datetime_fields)
        start_field = timing["start_field"]
        end_field = timing["end_field"]

        if start_field:
            has_any_start_time = True
            start_time = flat_session[start_field]
            if end_field:
                end_time = flat_session[end_field]
                try:
                    start_dt = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                    end_dt = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
                    duration = (end_dt - start_dt).total_seconds() / 60
                    results[session_id] = {
                        "has_timing": True,
                        "start_time": start_time,
                        "end_time": end_time,
                        "duration_minutes": duration,
                        "targets": target_values
                    }
                    session_time_analysis["sessions_with_full_timing"] += 1
                except Exception as e:
                    logger.error(f"Сессия {session_id}: ошибка обработки времени: {str(e)}")
                    results[session_id] = {
                        "has_timing": True,
                        "start_time": start_time,
                        "end_time": end_time,
                        "duration_minutes": None,
                        "targets": target_values
                    }
                    session_time_analysis["sessions_with_partial_timing"] += 1
            else:
                results[session_id] = {
                    "has_timing": True,
                    "start_time": start_time,
                    "targets": target_values
                }
                session_time_analysis["sessions_with_partial_timing"] += 1
        else:
            session_time_analysis["sessions_without_timing"] += 1
            results[session_id] = {"has_timing": False, "targets": target_values}

    if not has_any_start_time:
        return {
            "game_name": request.game_name,
            "game_version": request.game_version,
            "user_id": request.user_id,
            "sessions": {},
            "time_analysis": {
                "status": "no_timing",
                "message": "Анализ по времени невозможен, так как не найдены временные метки",
                "sessions_with_full_timing": 0,
                "sessions_with_partial_timing": 0,
                "sessions_without_timing": len(sessions)
            }
        }
    elif session_time_analysis["sessions_with_full_timing"] == 0:
        session_time_analysis["status"] = "partial_timing"
        session_time_analysis["message"] = "Анализ продолжительности сессии невозможен, так как не найдено время окончания сессии"

    return {
        "game_name": request.game_name,
        "game_version": request.game_version,
        "user_id": request.user_id,
        "sessions": results,
        "time_analysis": session_time_analysis
    }


@app.post("/run-all-analyses/")
async def run_all_analyses(
        request: AllAnalysesRequest = Body(...),
        developer: dict = Depends(get_current_developer)
):
    logger.info(f"Запуск общего анализа: game_name={request.game_name}, version={request.game_version}, "
                f"target_field={request.target_field}, group_by_field={request.group_by_field}")

    game = await games_collection.find_one(
        {"game_name": request.game_name, "versions.version": request.game_version, "developer_id": developer["_id"]}
    )
    if not game:
        logger.warning(f"Игра {request.game_name} версии {request.game_version} не найдена")
        raise HTTPException(status_code=404, detail="Игра не найдена")

    all_analyses = await analysis_collection.find({}, {"_id": 0}).to_list(None)
    if not all_analyses:
        logger.warning("Типы анализа не найдены")
        raise HTTPException(status_code=404, detail="Типы анализа не найдены")

    if request.target_field == "SessionDuration":
        fields_info = await extract_field_info(request.game_name, request.game_version)
        if not fields_info.get("has_session_duration", False):
            logger.warning(
                f"Поле SessionDuration недоступно для игры {request.game_name} версии {request.game_version}")
            raise HTTPException(status_code=400, detail="Поле SessionDuration недоступно для этой игры")

    results = {}
    for analysis in all_analyses:
        query = DSLQuery(
            analysis_type=analysis["id"],
            target_field=request.target_field,
            group_by=request.group_by_field
        )
        if request.filter_conditions:
            for field, conditions in request.filter_conditions.items():
                for op, value in conditions.items():
                    query.filter(field, op, value)
        query.filter("game_id", "eq", game["_id"])
        query.filter("game_version", "eq", request.game_version)
        pipeline = await query.build(limit=request.limit)
        result = await sessions_collection.aggregate(pipeline).to_list(None)
        if not result:
            logger.warning(
                f"Результат анализа {analysis['id']} пуст для игры {request.game_name} версии {request.game_version}")
        results[analysis["id"]] = {
            "name": analysis["name"],
            "result": result
        }
    logger.info(f"Результаты общего анализа: {len(results)} анализов выполнено")
    return {
        "game_name": request.game_name,
        "game_version": request.game_version,
        "target_field": request.target_field,
        "group_by": request.group_by_field,
        "analyses": results
    }

def initialize_analysis_collection():
    base_analyses = [
        {"id": "max_value", "name": "Максимальное значение",
         "description": "Находит максимальное значение указанного поля по группам.",
         "parameters": ["target_field", "group_by_field"], "field_type": "numeric"},
        {"id": "min_value", "name": "Минимальное значение",
         "description": "Находит минимальное значение указанного поля по группам.",
         "parameters": ["target_field", "group_by_field"], "field_type": "numeric"},
        {"id": "average_value", "name": "Среднее значение",
         "description": "Вычисляет среднее значение указанного поля по группам.",
         "parameters": ["target_field", "group_by_field"], "field_type": "numeric"},
        {"id": "median_value", "name": "Медиана",
         "description": "Находит медианное значение указанного поля по группам.",
         "parameters": ["target_field", "group_by_field"], "field_type": "numeric"},
        {"id": "mode_value", "name": "Мода",
         "description": "Определяет наиболее часто встречающееся значение поля по группам.",
         "parameters": ["target_field", "group_by_field"], "field_type": "any"}
    ]
    for analysis in base_analyses:
        if not analysis_collection.find_one({"id": analysis["id"]}):
            analysis_collection.insert_one(analysis)

@app.on_event("startup")
async def startup_event():
    initialize_analysis_collection()

    # Индексы для games_collection
    games_collection.create_index([("game_name", 1), ("developer_id", 1)], unique=True)
    games_collection.create_index([("game_name", 1), ("versions.version", 1)])

    # Индексы для sessions_collection
    sessions_collection.create_index([("game_id", 1), ("game_version", 1), ("user_id", 1)])
    sessions_collection.create_index([("game_id", 1), ("game_version", 1)])
    sessions_collection.create_index([("user_id", 1)])

    # Индексы для developers_collection
    developers_collection.create_index([("username", 1)], unique=True)

    # Индексы для users_collection
    users_collection.create_index([("username", 1)], unique=True)
    users_collection.create_index([("user_id", 1)], unique=True)

    # Индексы для analysis_collection
    analysis_collection.create_index([("id", 1)], unique=True)

    # Индекс для refresh_tokens_collection
    refresh_tokens_collection.create_index([("token", 1)], unique=True)
    refresh_tokens_collection.create_index([("expires_at", 1)], expireAfterSeconds=0)  # Автоматическое удаление истёкших токенов

    # Инициализация тестовых данных
    if not developers_collection.find_one({"username": "developer1"}):
        developers_collection.insert_one({
            "username": "developer1",
            "hashed_password": pwd_context.hash("password123")
        })
    # if not users_collection.find_one({"username": "user1"}):
    #     users_collection.insert_one({
    #         "username": "user1",
    #         "hashed_password": pwd_context.hash("password123"),
    #         "user_id": 1  # Добавляем user_id для тестового пользователя
    #     })

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)