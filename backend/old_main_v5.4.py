# анализ конкретного пользователя по времени с доп обработкой
# и с попыткой SessionDuration в общем анализе
# ХУЙНЯ

from fastapi import FastAPI, HTTPException, Depends, Body
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.middleware.cors import CORSMiddleware
from passlib.context import CryptContext
from pymongo import MongoClient
from datetime import datetime, timedelta
from jose import JWTError, jwt
from typing import Dict, List, Optional, Union, Any
import json
from pydantic import BaseModel, Field
from datetime import datetime
import re

# For production
from fastapi.staticfiles import StaticFiles
import os

# Подключение к MongoDB
client = MongoClient("mongodb://localhost:27017/")
db = client['games_db']

# Коллекции в MongoDB
games_collection = db['games']
sessions_collection = db['sessions']
developers_collection = db['developers']
users_collection = db['users']
analysis_collection = db['analysis_types']

# JWT настройки
SECRET_KEY = "mysecretkey"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

# Хеширование паролей
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

# Общие пути для поиска полей
FIELD_PATHS = {
    "game_name": [
        "Game.GameName", "game.gameName", "Game.gameName", "game.GameName",
        "gameName", "game_name", "GameName", "Game_Name"
    ],
    "game_version": [
        "Game.GameVersion", "game.gameVersion", "Game.gameVersion", "game.GameVersion",
        "gameVersion", "game_version", "GameVersion", "Game_Version"
    ],
    "user_id": [
        "Player.UserID", "player.userId", "Player.userId", "player.UserID",
        "userId", "user_id", "UserID", "User_Id"
    ]
}

def find_field_path(flat_session: dict, paths: list, value: Any) -> Optional[str]:
    """Находит первый путь из списка, значение которого совпадает с предоставленным."""
    for path in paths:
        if path in flat_session and flat_session[path] == value:
            return path
    return None

# Инициализация FastAPI
app = FastAPI(title="Game Analytics API",
              description="API для универсального анализа игровых данных")

origins = [
    "http://localhost:5173",
]

# Добавляем CORS для фронтенда
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,  # В продакшене заменить на конкретные домены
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
    field_type: str = "numeric"  # "numeric" или "categorical"


# class AnalysisRequest(BaseModel):
#     game_name: str
#     game_version: str
#     analysis_id: str
#     target_field: str
#     group_by_field: str
#     filter_conditions: Optional[Dict[str, Any]] = None

class AllAnalysesRequest(BaseModel):
    game_name: str
    game_version: str
    target_field: str
    group_by_field: str
    filter_conditions: Optional[Dict[str, Any]] = None

# Класс для запроса анализа конкретного пользователя
class UserAnalysisRequest(BaseModel):
    game_name: str
    game_version: str
    user_id: int

class DSLQuery:
    """Класс DSL для построения аналитических запросов"""

    def __init__(self, analysis_type: str, target_field: str, group_by: str, collection=None):
        self.analysis_type = analysis_type
        self.target_field = target_field
        self.group_by = group_by
        self.filters = {}
        self.pipeline = []
        # Правильная проверка на None
        self.collection = sessions_collection if collection is None else collection

    def is_numeric_field(self):
        pipeline = [
            {"$match": {**self.filters, self.group_by: {"$exists": True}}},
            {"$project": {"is_numeric": {"$in": [{"$type": f"${self.group_by}"}, ["double", "int", "long"]]}}},
            {"$match": {"is_numeric": False}},
            {"$limit": 1}
        ]
        result = list(self.collection.aggregate(pipeline))
        return len(result) == 0  # True, если все значения числовые

    def filter(self, field: str, operator: str, value: Any):
        """Добавить фильтр для запроса"""
        if operator not in ["eq", "gt", "lt", "gte", "lte", "ne", "in", "nin"]:
            raise ValueError(f"Неподдерживаемый оператор: {operator}")

        mongo_op = f"${operator}"
        if field not in self.filters:
            self.filters[field] = {}
        self.filters[field][mongo_op] = value
        return self

    def build(self):
        if self.filters:
            self.pipeline.append({"$match": self.filters})

        # Определяем тип поля
        is_numeric = self.is_numeric_field()

        if is_numeric:
            # Числовое поле: проверка количества уникальных значений
            unique_count_pipeline = [
                {"$match": self.filters},
                {"$group": {"_id": f"${self.group_by}"}},
                {"$counts": "unique_count"}
            ]
            unique_count_result = list(self.collection.aggregate(unique_count_pipeline))
            unique_count = unique_count_result[0]["unique_count"] if unique_count_result else 0

            if unique_count <= 5:
                # Если уникальных значений <= 5, используем их как группы
                self.pipeline.append({
                    "$addFields": {
                        "group": {"$toString": f"${self.group_by}"}
                    }
                })
            else:
                # Группировка по квинтилям
                min_max_pipeline = [
                    {"$match": self.filters},
                    {"$group": {"_id": None, "min_value": {"$min": f"${self.group_by}"},
                                "max_value": {"$max": f"${self.group_by}"}}}
                ]
                min_max = list(self.collection.aggregate(min_max_pipeline))

                if min_max and 'min_value' in min_max[0] and 'max_value' in min_max[0]:
                    min_val = min_max[0]['min_value']
                    max_val = min_max[0]['max_value']
                    if min_val == max_val:
                        # Если все значения одинаковы, одна группа
                        self.pipeline.append({"$addFields": {"group": f"{int(min_val)}-{int(max_val)}"}})
                    else:
                        # Создаем 5 целочисленных интервалов
                        step = (max_val - min_val) / 5
                        boundaries = [int(min_val + i * step) for i in range(5)]
                        boundaries.append(int(max_val + 0.999))  # Округляем верхнюю границу вверх
                        boundaries[0] = int(min_val)  # Убеждаемся, что первая граница точная

                        cases = [
                                    {"case": {"$and": [{"$gte": [f"${self.group_by}", boundaries[i]]},
                                                       {"$lt": [f"${self.group_by}", boundaries[i + 1]]}]},
                                     "then": f"{boundaries[i]}-{boundaries[i + 1] - 1}"}
                                    for i in range(4)
                                ] + [
                                    {"case": {"$and": [{"$gte": [f"${self.group_by}", boundaries[4]]},
                                                       {"$lte": [f"${self.group_by}", boundaries[5]]}]},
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
            # Категориальное поле: частотный подход
            top_values_pipeline = [
                {"$match": self.filters},
                {"$group": {"_id": f"${self.group_by}", "counts": {"$sum": 1}}},
                {"$sort": {"counts": -1}},
                {"$limit": 5}
            ]
            top_values = [doc['_id'] for doc in self.collection.aggregate(top_values_pipeline)]

            # Если уникальных значений ≤ 5, "Others" не появится автоматически
            self.pipeline.append({
                "$addFields": {
                    "group": {
                        "$cond": {
                            "if": {"$in": [f"${self.group_by}", top_values]},
                            "then": f"${self.group_by}",
                            "else": "Others"
                        }
                    }
                }
            })

        # Анализ по группам
        if self.analysis_type == "max_value":
            self.pipeline.append({"$group": {"_id": "$group", "result": {"$max": f"${self.target_field}"}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "min_value":
            self.pipeline.append({"$group": {"_id": "$group", "result": {"$min": f"${self.target_field}"}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "average_value":
            self.pipeline.append(
                {"$group": {"_id": "$group", "sum": {"$sum": f"${self.target_field}"}, "counts": {"$sum": 1}}})
            self.pipeline.append({"$project": {"_id": 1, "result": {"$divide": ["$sum", "$counts"]}}})
            self.pipeline.append({"$sort": {"_id": 1}})
        elif self.analysis_type == "median_value":
            self.pipeline.extend([
                {"$group": {"_id": "$group", "values": {"$push": f"${self.target_field}"}}},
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
                {"$group": {"_id": {"group": "$group", "value": f"${self.target_field}"}, "counts": {"$sum": 1}}},
                {"$sort": {"_id.group": 1, "counts": -1}},
                {"$group": {"_id": "$_id.group", "modeValue": {"$first": "$_id.value"},
                            "modeCount": {"$first": "$counts"}}},
                {"$project": {"_id": 1, "result": "$modeValue", "counts": "$modeCount"}}
            ])
            self.pipeline.append({"$sort": {"_id": 1}})

        return self.pipeline

def is_datetime_like(value):
    """Проверяет, является ли значение строкой в формате даты-времени (например, ISO 8601)"""
    if not isinstance(value, str):
        return False
    # Простая проверка на ISO-подобный формат (гггг-мм-ддTчч:мм:сс)
    iso_pattern = r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?([+-]\d{2}:\d{2}|Z)?$'
    return bool(re.match(iso_pattern, value))

def create_access_token(data: dict, expires_delta: timedelta = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)


def get_developer(username: str):
    return developers_collection.find_one({"username": username})


def authenticate_developer(username: str, password: str):
    developer = get_developer(username)
    if developer and verify_password(password, developer["hashed_password"]):
        return developer
    return None


def get_user(username: str):
    return users_collection.find_one({"username": username})


def authenticate_user(username: str, password: str):
    user = get_user(username)
    if user and verify_password(password, user["hashed_password"]):
        return user
    return None


# Получение полей из сессий
def extract_field_info(game_name: str, version: str):
    """Извлекает информацию о полях из существующих сессий игры."""
    pipeline = [
        {"$match": {
            "$and": [
                {"$or": [{path: game_name} for path in FIELD_PATHS["game_name"]]},
                {"$or": [{path: version} for path in FIELD_PATHS["game_version"]]}
            ]
        }},
        {"$limit": 1000}
    ]

    sessions = list(sessions_collection.aggregate(pipeline))
    if not sessions:
        return {"target_fields": [], "group_by_fields": []}

    target_fields = []
    group_by_fields = []

    for session in sessions:
        flat_session = flatten_dict(session)
        for key, value in flat_session.items():
            key_lower = key.lower()

            if 'results' in key_lower and key not in target_fields:
                target_fields.append(key)

            if ('player' in key_lower or 'device' in key_lower) and key not in group_by_fields:
                if not any(substring in key_lower for substring in ['userid', 'name']):
                    group_by_fields.append(key)

    return {
        "target_fields": sorted(target_fields),
        "group_by_fields": sorted(group_by_fields)
    }

# Обработка временных полей
def analyze_session_timing(sessions, target_fields, include_messages=True):
    """Анализирует временные метки в сессиях и возвращает результаты."""
    start_keywords = ["start", "begin", "init", "open", "login", "create"]
    end_keywords = ["end", "finish", "complete", "close", "logout", "exit"]

    results = {}
    time_analysis = {
        "status": "success",
        "message": "",
        "sessions_with_full_timing": 0,
        "sessions_with_partial_timing": 0,
        "sessions_without_timing": 0
    }
    has_any_start_time = False
    has_full_timing_data = False

    for session in sessions:
        flat_session = flatten_dict(session)
        session_id = str(session["_id"])

        datetime_fields = {}
        datetime_target_fields = set()

        for field in target_fields:
            if field in flat_session and is_datetime_like(flat_session[field]):
                datetime_fields[field] = flat_session[field]
                datetime_target_fields.add(field)

        non_datetime_target_fields = [field for field in target_fields if field not in datetime_target_fields]
        target_values = {field: flat_session[field] for field in non_datetime_target_fields if field in flat_session}

        if not datetime_fields:
            time_analysis["sessions_without_timing"] += 1
            results[session_id] = {"has_timing": False, "targets": target_values}
            continue

        start_field = next((key for key in datetime_fields if any(kw in key.lower() for kw in start_keywords)), None)
        end_field = next((key for key in datetime_fields if any(kw in key.lower() for kw in end_keywords)), None)

        if not start_field or not end_field:
            datetime_values = [(key, datetime.fromisoformat(datetime_fields[key].replace("Z", "+00:00")))
                               for key in datetime_fields]
            if datetime_values:
                datetime_values.sort(key=lambda x: x[1])
                if not start_field:
                    start_field = datetime_values[0][0]
                if not end_field and len(datetime_values) > 1:
                    end_field = datetime_values[-1][0]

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
                    time_analysis["sessions_with_full_timing"] += 1
                    has_full_timing_data = True
                except Exception:
                    results[session_id] = {
                        "has_timing": True,
                        "start_time": start_time,
                        "end_time": end_time,
                        "duration_minutes": None,
                        "targets": target_values
                    }
                    time_analysis["sessions_with_partial_timing"] += 1
            else:
                results[session_id] = {
                    "has_timing": True,
                    "start_time": start_time,
                    "targets": target_values
                }
                time_analysis["sessions_with_partial_timing"] += 1
        else:
            time_analysis["sessions_without_timing"] += 1
            results[session_id] = {"has_timing": False, "targets": target_values}

    if include_messages and has_any_start_time and time_analysis["sessions_with_full_timing"] == 0:
        time_analysis["status"] = "partial_timing"
        time_analysis["message"] = "Анализ продолжительности сессии невозможен, т.к. не найдено время окончания сессии"
    elif include_messages and not has_any_start_time:
        time_analysis["status"] = "no_timing"
        time_analysis["message"] = "Анализ по времени невозможен, т.к. не найдены временные метки"
        results = {}

    return results, time_analysis, has_full_timing_data


def flatten_dict(d, parent_key='', sep='.'):
    """Преобразует вложенные словари в плоскую структуру"""
    items = []
    for k, v in d.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k

        if isinstance(v, dict):
            items.extend(flatten_dict(v, new_key, sep=sep).items())
        elif isinstance(v, list):
            # Упрощенная обработка списков - игнорируем их пока что
            pass
        else:
            items.append((new_key, v))
    return dict(items)


# Middleware для проверки токена разработчика
async def get_current_developer(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Неверный токен")
        developer = get_developer(username)
        if developer is None:
            raise HTTPException(status_code=401, detail="Разработчик не найден")
        return developer
    except JWTError:
        raise HTTPException(status_code=401, detail="Неверный токен")


# Middleware для проверки токена пользователя
async def get_current_user(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Неверный токен")
        user = get_user(username)
        if user is None:
            raise HTTPException(status_code=401, detail="Пользователь не найден")
        return user
    except JWTError:
        raise HTTPException(status_code=401, detail="Неверный токен")


# Эндпоинты авторизации
@app.post("/token-developer")
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    developer = authenticate_developer(form_data.username, form_data.password)
    if not developer:
        raise HTTPException(status_code=401, detail="Неверное имя пользователя или пароль")
    access_token = create_access_token(data={"sub": developer["username"]})
    return {"access_token": access_token, "token_type": "bearer"}


# Эндпоинт для регистрации пользователей
@app.post("/register-user/")
async def register_user(username: str = Body(...), password: str = Body(...)):
    if get_user(username):
        raise HTTPException(status_code=400, detail="Пользователь уже существует")
    hashed_password = pwd_context.hash(password)
    users_collection.insert_one({"username": username, "hashed_password": hashed_password})
    return {"message": "Пользователь зарегистрирован"}


# Эндпоинт для авторизации пользователей
@app.post("/token-user")
async def login_for_user_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    user = authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(status_code=401, detail="Неверное имя пользователя или пароль")
    access_token = create_access_token(data={"sub": user["username"]})
    return {"access_token": access_token, "token_type": "bearer"}


# Эндпоинт для регистрации игры с шаблоном валидации и аналитическими опциями
@app.post("/register-game/")
async def register_game(
        data: dict = Body(...),
        developer: dict = Depends(get_current_developer)
):
    game_name = data.get("game_name")
    version = data.get("version")
    template = data.get("validation_template")
    if not game_name or not version or not template:
        raise HTTPException(status_code=400,
                            detail="Необходимо указать 'game_name', 'version' и 'validation_template'.")
    if games_collection.find_one({"game_name": game_name, "version": version}):
        raise HTTPException(status_code=400, detail="Игра уже зарегистрирована.")

    games_collection.insert_one({
        "game_name": game_name,
        "version": version,
        "validation_template": template,
        "developer": developer["username"]
    })
    return {"message": "Игра успешно зарегистрирована."}


# Получение списка игр
@app.get("/games/")
async def list_games(developer: dict = Depends(get_current_developer)):
    games = list(games_collection.find({"developer": developer["username"]},
                                       {"_id": 0, "game_name": 1, "version": 1}))  # Убираем created_at из проекции
    return {"games": games}


# Функция для отправки игровой сессии с валидацией через JSON Schema и разделением ролей
def process_session_submission(data: dict, role: str, username: str = None):
    game_info = data.get("Game")
    if not game_info:
        raise HTTPException(status_code=400, detail="Отсутствуют данные об игре ('Game').")

    game_name = game_info.get("GameName")
    game_version = game_info.get("GameVersion")
    if not game_name or not game_version:
        raise HTTPException(status_code=400, detail="В 'Game' должны быть указаны 'GameName' и 'GameVersion'.")

    # Ищем игру в БД
    game = games_collection.find_one({"game_name": game_name, "version": game_version})
    if not game:
        msg = "Игра не найдена. Сначала зарегистрируйте игру через /register-game/." if role == "developer" else "Игра не найдена"
        raise HTTPException(status_code=404, detail=msg)

    session_data = data.copy()

    sessions_collection.insert_one(session_data)
    return {"message": "Сессия успешно сохранена!"}


# Эндпоинт для отправки игровой сессии разработчиком
@app.post("/submit-developer-session/")
async def submit_developer_session(
        data: dict = Body(...),
        developer: dict = Depends(get_current_developer)
):
    return process_session_submission(data, role="developer", username=developer["username"])


# Эндпоинт для отправки игровой сессии пользователем
@app.post("/submit-user-session/")
async def submit_user_session(
        data: dict = Body(...),
        user: dict = Depends(get_current_user)
):
    return process_session_submission(data, role="user", username=user["username"])


# ============АНАЛИТИКА===============
# Эндпоинт для регистрации нового анализа
@app.post("/register-analysis/")
async def register_analysis(
        analysis: AnalysisConfig = Body(...),
        developer: dict = Depends(get_current_developer)
):
    existing = analysis_collection.find_one({"id": analysis.id})
    if existing:
        raise HTTPException(status_code=400, detail="Такой анализ уже существует")

    analysis_collection.insert_one(analysis.dict())
    return {"message": "Анализ успешно зарегистрирован"}


# Эндпоинт для просмотра доступных анализов
@app.get("/analysis-types/")
async def list_analysis(developer: dict = Depends(get_current_developer)):
    analyses = list(analysis_collection.find({}, {"_id": 0}))
    return {"analysis_types": analyses}


# Эндпоинт для получения доступных полей для игры
@app.get("/game-fields/{game_name}/{version}")
async def get_game_fields(
        game_name: str,
        version: str,
        developer: dict = Depends(get_current_developer)
):
    game = games_collection.find_one({"game_name": game_name, "version": version})
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    fields_info = extract_field_info(game_name, version)
    target_fields = fields_info["target_fields"]

    # Проверяем наличие данных для SessionDuration
    pipeline = [
        {"$match": {"Game.GameName": game_name, "Game.GameVersion": version}}
    ]
    sessions = list(sessions_collection.aggregate(pipeline))
    if sessions:
        _, _, has_full_timing_data = analyze_session_timing(sessions, target_fields, include_messages=False)
        if has_full_timing_data:
            target_fields.append("SessionDuration")

    return {
        "target_fields": sorted(target_fields),
        "group_by_fields": fields_info["group_by_fields"]
    }


# Эндпоинт для анализа конкретного пользователя
@app.post("/run-user-analysis/")
async def run_user_analysis(
        request: UserAnalysisRequest = Body(...),
        developer: dict = Depends(get_current_developer)
):
    game = games_collection.find_one({"game_name": request.game_name, "version": request.game_version})
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    if game["developer"] != developer["username"]:
        raise HTTPException(status_code=403, detail="У вас нет доступа к этой игре")

    pipeline = [
        {"$match": {
            "$and": [
                {"$or": [{path: request.game_name} for path in FIELD_PATHS["game_name"]]},
                {"$or": [{path: request.game_version} for path in FIELD_PATHS["game_version"]]},
                {"$or": [{path: request.user_id} for path in FIELD_PATHS["user_id"]]}
            ]
        }}
    ]

    sessions = list(sessions_collection.aggregate(pipeline))
    if not sessions:
        raise HTTPException(status_code=404, detail="Пользователь с таким UserID не найден")

    fields_info = extract_field_info(request.game_name, request.game_version)
    target_fields = fields_info["target_fields"]

    results, time_analysis, _ = analyze_session_timing(sessions, target_fields, include_messages=True)

    return {
        "game_name": request.game_name,
        "game_version": request.game_version,
        "user_id": request.user_id,
        "sessions": results,
        "time_analysis": time_analysis
    }

@app.post("/run-all-analyses/")
async def run_all_analyses(
    request: AllAnalysesRequest = Body(...),
    developer: dict = Depends(get_current_developer)
):
    all_analyses = list(analysis_collection.find({}, {"_id": 0}))
    if not all_analyses:
        raise HTTPException(status_code=404, detail="Типы анализа не найдены")

    game = games_collection.find_one({"game_name": request.game_name, "version": request.game_version})
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    if game["developer"] != developer["username"]:
        raise HTTPException(status_code=403, detail="У вас нет доступа к этой игре")

    # Получаем сессии для анализа
    pipeline = [
        {"$match": {
            "$and": [
                {"$or": [{path: request.game_name} for path in FIELD_PATHS["game_name"]]},
                {"$or": [{path: request.game_version} for path in FIELD_PATHS["game_version"]]}
            ]
        }}
    ]

    if request.filter_conditions:
        pipeline.append({"$match": request.filter_conditions})

    sessions = list(sessions_collection.aggregate(pipeline))
    if not sessions:
        raise HTTPException(status_code=404, detail="Сессии для этой игры не найдены")

    # Определяем, какие поля реально используются
    used_game_name_field = None
    used_game_version_field = None
    for session in sessions[:1]:
        flat_session = flatten_dict(session)
        used_game_name_field = find_field_path(flat_session, FIELD_PATHS["game_name"], request.game_name)
        used_game_version_field = find_field_path(flat_session, FIELD_PATHS["game_version"], request.game_version)
        if used_game_name_field and used_game_version_field:
            break

    if not used_game_name_field or not used_game_version_field:
        raise HTTPException(status_code=500, detail="Не удалось определить поля для имени игры или версии")

    fields_info = extract_field_info(request.game_name, request.game_version)
    target_fields = fields_info["target_fields"]

    # Обработка SessionDuration
    if request.target_field == "SessionDuration":
        session_results, time_analysis, has_full_timing_data = analyze_session_timing(sessions, target_fields, include_messages=False)
        if not has_full_timing_data:
            raise HTTPException(
                status_code=400,
                detail=f"Невозможно рассчитать SessionDuration: отсутствуют корректные временные метки. Анализ времени: {time_analysis}"
            )

        # Создаём временную коллекцию
        temp_collection = db["temp_sessions"]
        temp_collection.drop()
        temp_sessions = []
        for session in sessions:
            flat_session = flatten_dict(session)
            session_id = str(session["_id"])
            temp_session = flat_session.copy()
            if session_id in session_results and "duration_minutes" in session_results[session_id]:
                duration = session_results[session_id]["duration_minutes"]
                temp_session["SessionDuration"] = duration if duration is not None else 0
            else:
                temp_session["SessionDuration"] = 0
            temp_sessions.append(temp_session)
        temp_collection.insert_many(temp_sessions)

        # После создания временной коллекции
        count = temp_collection.count_documents({})
        print(f"Временная коллекция создана: {count} записей")

        # Проверяем наличие необходимых полей
        has_duration = temp_collection.count_documents({"SessionDuration": {"$exists": True}})
        # В temp_collection все поля сглажены, проверяем напрямую
        has_group_field = sum(1 for doc in temp_collection.find() if request.group_by_field in doc)
        print(f"Записей с SessionDuration: {has_duration}, с {request.group_by_field}: {has_group_field}")

        # Выборка первых документов для анализа
        sample_docs = list(temp_collection.find().limit(3))
        for doc in sample_docs:
            print(
                f"Пример документа: SessionDuration={doc.get('SessionDuration')}, {request.group_by_field}={doc.get(request.group_by_field)}")

        # Выполняем анализы
        results = {}
        for analysis in all_analyses:
            query = DSLQuery(
                analysis_type=analysis["id"],
                target_field="SessionDuration",
                group_by=request.group_by_field,
                collection=temp_collection
            )
            if request.filter_conditions:
                for field, conditions in request.filter_conditions.items():
                    for op, value in conditions.items():
                        query.filter(field, op, value)
            query.filter(used_game_name_field, "eq", request.game_name)
            query.filter(used_game_version_field, "eq", request.game_version)
            pipeline = query.build()
            result = list(temp_collection.aggregate(pipeline))
            results[analysis["id"]] = {
                "name": analysis["name"],
                "result": result
            }

        temp_collection.drop()
    else:
        # Обработка других target_field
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
            query.filter(used_game_name_field, "eq", request.game_name)
            query.filter(used_game_version_field, "eq", request.game_version)
            pipeline = query.build()
            result = list(sessions_collection.aggregate(pipeline))
            results[analysis["id"]] = {
                "name": analysis["name"],
                "result": result
            }

    return {
        "game_name": request.game_name,
        "game_version": request.game_version,
        "target_field": request.target_field,
        "group_by": request.group_by_field,
        "analyses": results
    }

# Базовые типы анализа
def initialize_analysis_collection():
    base_analyses = [
        {
            "id": "max_value",
            "name": "Максимальное значение",
            "description": "Находит максимальное значение указанного поля по группам.",
            "parameters": ["target_field", "group_by_field"],
            "field_type": "numeric"
        },
        {
            "id": "min_value",
            "name": "Минимальное значение",
            "description": "Находит минимальное значение указанного поля по группам.",
            "parameters": ["target_field", "group_by_field"],
            "field_type": "numeric"
        },
        {
            "id": "average_value",
            "name": "Среднее значение",
            "description": "Вычисляет среднее значение указанного поля по группам.",
            "parameters": ["target_field", "group_by_field"],
            "field_type": "numeric"
        },
        {
            "id": "median_value",
            "name": "Медиана",
            "description": "Находит медианное значение указанного поля по группам.",
            "parameters": ["target_field", "group_by_field"],
            "field_type": "numeric"
        },
        {
            "id": "mode_value",
            "name": "Мода",
            "description": "Определяет наиболее часто встречающееся значение поля по группам.",
            "parameters": ["target_field", "group_by_field"],
            "field_type": "any"
        }
    ]

    for analysis in base_analyses:
        if not analysis_collection.find_one({"id": analysis["id"]}):
            analysis_collection.insert_one(analysis)


# При старте приложения заполняем БД тестовыми данными
@app.on_event("startup")
async def startup_event():
    # Инициализируем базовые типы анализа
    initialize_analysis_collection()

    # Если разработчик не существует — создаём его
    if not developers_collection.find_one({"username": "developer1"}):
        developers_collection.insert_one({
            "username": "developer1",
            "hashed_password": pwd_context.hash("password123")
        })


# # For production: Mount React build folder as static files
# if os.path.exists("../frontend/build"):
#     app.mount("/", StaticFiles(directory="../frontend/build", html=True), name="static")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)