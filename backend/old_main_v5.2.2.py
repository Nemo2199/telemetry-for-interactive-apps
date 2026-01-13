# анализ конкретного пользователя по времени с доп обработкой
# работает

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

# Глобальные переменные для путей поиска
game_name_paths = ["Game.GameName", "game.gameName", "Game.gameName", "game.GameName",
                   "gameName", "game_name", "GameName", "Game_Name"]
game_version_paths = ["Game.GameVersion", "game.gameVersion", "Game.gameVersion", "game.GameVersion",
                      "gameVersion", "game_version", "GameVersion", "Game_Version"]
user_id_paths = ["Player.UserID", "player.userId", "Player.userId", "player.UserID",
                 "userId", "user_id", "UserID", "User_Id"]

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

    def __init__(self, analysis_type: str, target_field: str, group_by: str):
        self.analysis_type = analysis_type
        self.target_field = target_field
        self.group_by = group_by
        self.filters = {}
        self.pipeline = []
        self.is_duration_field = (target_field == "SessionDuration")

    def is_numeric_field(self):
        if self.is_duration_field:
            return True  # Поле длительности сессии всегда числовое

        pipeline = [
            {"$match": {**self.filters, self.group_by: {"$exists": True}}},
            {"$project": {"is_numeric": {"$in": [{"$type": f"${self.group_by}"}, ["double", "int", "long"]]}}},
            {"$match": {"is_numeric": False}},
            {"$limit": 1}
        ]
        result = list(sessions_collection.aggregate(pipeline))
        return len(result) == 0  # True, если все значения числовые

    def prepare_for_duration_analysis(self):
        """Подготовка пайплайна для анализа длительности сессии"""
        # Сначала создаем плоскую структуру документа со всеми полями
        self.pipeline.append({"$addFields": {"flattened": "$$ROOT"}})

        # Находим поля с датой-временем
        sample_docs = list(sessions_collection.find(self.filters, {"_id": 0}).limit(5))
        if not sample_docs:
            return False

        # Анализируем первый документ для получения имен полей даты-времени
        flat_session = flatten_dict(sample_docs[0])
        all_fields = list(flat_session.keys())
        datetime_fields, _ = find_datetime_fields(flat_session, all_fields)

        if not datetime_fields:
            return False

        # Получаем поля для начала и конца сессии
        timing = analyze_session_timing(datetime_fields)
        start_field = timing["start_field"]
        end_field = timing["end_field"]

        if not start_field or not end_field:
            return False

        # Добавляем шаг для расчета длительности в минутах
        self.pipeline.append({
            "$addFields": {
                "duration_minutes": {
                    "$divide": [
                        {"$subtract": [
                            {"$dateFromString": {"dateString": f"${end_field}", "format": "%Y-%m-%dT%H:%M:%S.%LZ"}},
                            {"$dateFromString": {"dateString": f"${start_field}", "format": "%Y-%m-%dT%H:%M:%S.%LZ"}}
                        ]},
                        60000  # переводим миллисекунды в минуты
                    ]
                }
            }
        })

        return True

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

        # Если целевое поле - SessionDuration, подготавливаем данные
        if self.is_duration_field:
            if not self.prepare_for_duration_analysis():
                return [{"$match": {"_id": None}}]  # Возвращаем пустой результат если нет полей времени
            actual_target_field = "duration_minutes"  # Используем посчитанное поле
        else:
            actual_target_field = self.target_field

        # Определяем тип поля для группировки
        is_numeric = self.is_numeric_field()

        if is_numeric:
            # Числовое поле: проверка количества уникальных значений
            unique_count_pipeline = [
                {"$match": self.filters},
                {"$group": {"_id": f"${self.group_by}"}},
                {"$counts": "unique_count"}
            ]
            unique_count_result = list(sessions_collection.aggregate(unique_count_pipeline))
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
                min_max = list(sessions_collection.aggregate(min_max_pipeline))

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
            top_values = [doc['_id'] for doc in sessions_collection.aggregate(top_values_pipeline)]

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
    """Извлекает информацию о полях из существующих сессий игры включая возможность SessionDuration"""
    pipeline = [
        {"$match": {
            "$or": [{path: game_name} for path in game_name_paths],
            "$or": [{path: version} for path in game_version_paths]
        }},
        {"$limit": 1000}  # Проверяем только 1000 последних сессий
    ]

    sessions = list(sessions_collection.aggregate(pipeline))
    if not sessions:
        return {"target_fields": [], "group_by_fields": [], "has_session_duration": False}

    # Анализируем структуру
    target_fields = []
    group_by_fields = []

    # Проверяем наличие полей времени для всех сессий
    any_session_has_timing = False

    for session in sessions:
        flat_session = flatten_dict(session)
        for key, value in flat_session.items():
            key_lower = key.lower()

            # Для целевых полей: ищем ключи, содержащие "results"
            if 'results' in key_lower and key not in target_fields:
                target_fields.append(key)

            # Для полей группировки: ищем ключи, относящиеся к Player или Device
            # и исключаем те, что содержат "id", "name" или "screen"
            if ('player' in key_lower or 'device' in key_lower) and key not in group_by_fields:
                if not any(substring in key_lower for substring in ['userid', 'name']):
                    group_by_fields.append(key)

        # Поиск полей даты-времени в первой сессии
        if not any_session_has_timing:
            target_fields_date_check = []
            # Сначала собираем все поля для проверки даты-времени
            for key, value in flat_session.items():
                target_fields_date_check.append(key)

            # Ищем поля даты-времени
            datetime_fields, _ = find_datetime_fields(flat_session, target_fields_date_check)

            # Если нашли поля даты-времени, проверяем наличие start и end
            if datetime_fields:
                timing = analyze_session_timing(datetime_fields)
                if timing["start_field"] and timing["end_field"]:
                    any_session_has_timing = True

    # Добавляем виртуальное поле SessionDuration, если есть и начало, и конец сессии
    if any_session_has_timing:
        target_fields.append("SessionDuration")

    return {
        "target_fields": sorted(target_fields),  # Поля для целевого анализа (содержат "results")
        "group_by_fields": sorted(group_by_fields),
        # Поля для группировки (содержат "player" или "device", без "id", "name", "screen")
        "has_session_duration": any_session_has_timing  # Флаг наличия данных продолжительности сессии
    }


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


def find_datetime_fields(flat_session, target_fields):
    """
    Находит поля с датой-временем из целевых полей сессии.

    Args:
        flat_session (dict): Сессия в плоском формате
        target_fields (list): Список целевых полей для анализа

    Returns:
        tuple: (datetime_fields, datetime_target_fields)
            datetime_fields: Словарь {field: value} с полями даты-времени
            datetime_target_fields: Множество полей даты-времени
    """
    datetime_fields = {}
    datetime_target_fields = set()

    for field in target_fields:
        if field in flat_session and is_datetime_like(flat_session[field]):
            datetime_fields[field] = flat_session[field]
            datetime_target_fields.add(field)

    return datetime_fields, datetime_target_fields


def analyze_session_timing(datetime_fields):
    """
    Определяет start_time и end_time из полей даты-времени.

    Args:
        datetime_fields (dict): Словарь полей даты-времени

    Returns:
        dict: Словарь с ключами start_field, end_field,
              содержащими имена полей для начала и конца сессии
    """
    if not datetime_fields:
        return {"start_field": None, "end_field": None}

    # Ключевые слова для поиска
    start_keywords = ["start", "begin", "init", "open", "login", "create"]
    end_keywords = ["end", "finish", "complete", "close", "logout", "exit"]

    # Поиск времени начала по ключевым словам
    start_field = None
    for key in datetime_fields:
        key_lower = key.lower()
        if any(keyword in key_lower for keyword in start_keywords):
            start_field = key
            break

    # Поиск времени конца по ключевым словам
    end_field = None
    for key in datetime_fields:
        key_lower = key.lower()
        if any(keyword in key_lower for keyword in end_keywords):
            end_field = key
            break

    # Если не нашли по ключевым словам, используем самое раннее и самое позднее время
    if not start_field or not end_field:
        datetime_values = [(key, datetime.fromisoformat(datetime_fields[key].replace("Z", "+00:00")))
                           for key in datetime_fields]

        if datetime_values:
            # Сортировка по времени
            datetime_values.sort(key=lambda x: x[1])

            # Самое раннее время как время начала (если не нашли по ключевым словам)
            if not start_field:
                start_field = datetime_values[0][0]

            # Самое позднее время как время конца (если не нашли по ключевым словам)
            if not end_field and len(datetime_values) > 1:
                end_field = datetime_values[-1][0]

    return {"start_field": start_field, "end_field": end_field}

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
    return fields_info


# Эндпоинт для анализа конкретного пользователя
@app.post("/run-user-analysis/")
async def run_user_analysis(
        request: UserAnalysisRequest = Body(...),
        developer: dict = Depends(get_current_developer)
):
    # Проверяем игру
    game = games_collection.find_one({"game_name": request.game_name, "version": request.game_version})
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    if game["developer"] != developer["username"]:
        raise HTTPException(status_code=403, detail="У вас нет доступа к этой игре")

    # Создаем запрос с использованием оператора $or для гибкого поиска
    pipeline = [
        {"$match": {
            "$and": [
                {"$or": [{path: request.game_name} for path in game_name_paths]},
                {"$or": [{path: request.game_version} for path in game_version_paths]},
                {"$or": [{path: request.user_id} for path in user_id_paths]}
            ]
        }}
    ]

    sessions = list(sessions_collection.aggregate(pipeline))

    if not sessions:
        raise HTTPException(status_code=404, detail="Пользователь с таким UserID не найден")

    # Получаем целевые поля для анализа из extract_field_info
    fields_info = extract_field_info(request.game_name, request.game_version)
    target_fields = fields_info["target_fields"]

    # Собираем данные для анализа
    results = {}
    session_time_analysis = {
        "status": "success",
        "message": "",
        "sessions_with_full_timing": 0,
        "sessions_with_partial_timing": 0,
        "sessions_without_timing": 0
    }

    has_any_start_time = False  # Флаг для проверки наличия хотя бы одного start_time

    for session in sessions:
        flat_session = flatten_dict(session)
        session_id = str(session["_id"])

        # Поиск полей даты-времени
        datetime_fields, datetime_target_fields = find_datetime_fields(flat_session, target_fields)

        # Исключаем поля даты-времени из целевых полей
        non_datetime_target_fields = [field for field in target_fields if field not in datetime_target_fields]

        # Собираем значения целевых полей (исключая поля даты-времени)
        target_values = {}
        for field in non_datetime_target_fields:
            if field in flat_session:
                target_values[field] = flat_session[field]

        # Проверка на наличие полей даты-времени
        if not datetime_fields:
            session_time_analysis["sessions_without_timing"] += 1
            results[session_id] = {
                "has_timing": False,
                "targets": target_values
            }
            continue

        # Анализ времени сессии
        timing = analyze_session_timing(datetime_fields)
        start_field = timing["start_field"]
        end_field = timing["end_field"]

        # Обработка разных сценариев с временными метками
        if start_field:
            has_any_start_time = True  # Отмечаем, что нашли хотя бы один start_time
            start_time = flat_session[start_field]

            if end_field:
                # Нашли оба поля времени
                end_time = flat_session[end_field]
                try:
                    start_dt = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                    end_dt = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
                    duration = (end_dt - start_dt).total_seconds() / 60  # в минутах

                    results[session_id] = {
                        "has_timing": True,
                        "start_time": start_time,
                        "end_time": end_time,
                        "duration_minutes": duration,
                        "targets": target_values
                    }
                    session_time_analysis["sessions_with_full_timing"] += 1
                except Exception:
                    results[session_id] = {
                        "has_timing": True,
                        "start_time": start_time,
                        "end_time": end_time,
                        "duration_minutes": None,
                        "targets": target_values
                    }
                    session_time_analysis["sessions_with_partial_timing"] += 1
            else:
                # Нашли только время начала
                results[session_id] = {
                    "has_timing": True,
                    "start_time": start_time,
                    "targets": target_values
                }
                session_time_analysis["sessions_with_partial_timing"] += 1
        else:
            # Нет start_time, добавляем сессию без временных данных
            session_time_analysis["sessions_without_timing"] += 1
            results[session_id] = {
                "has_timing": False,
                "targets": target_values
            }

    # Установка общего статуса анализа времени
    if not has_any_start_time:
        return {
            "game_name": request.game_name,
            "game_version": request.game_version,
            "user_id": request.user_id,
            "sessions": {},
            "time_analysis": {
                "status": "no_timing",
                "message": "Анализ конкретного пользователя по времени невозможен, т.к. не найдены временные метки",
                "sessions_with_full_timing": 0,
                "sessions_with_partial_timing": 0,
                "sessions_without_timing": len(sessions)
            }
        }
    elif session_time_analysis["sessions_with_full_timing"] == 0:
        session_time_analysis["status"] = "partial_timing"
        session_time_analysis[
            "message"] = "Анализ продолжительности сессии пользователя невозможен, т.к. не найдено время окончания сессии"
    else:
        session_time_analysis["status"] = "success"
        session_time_analysis["message"] = ""  # Нет сообщения при успехе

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
    # Получаем все доступные типы анализа
    all_analyses = list(analysis_collection.find({}, {"_id": 0}))
    if not all_analyses:
        raise HTTPException(status_code=404, detail="Типы анализа не найдены")

    # Ищем игру
    game = games_collection.find_one({"game_name": request.game_name, "version": request.game_version})
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    # Проверяем права доступа
    if game["developer"] != developer["username"]:
        raise HTTPException(status_code=403, detail="У вас нет доступа к этой игре")

    # Проверяем, доступно ли поле SessionDuration, если оно запрошено
    if request.target_field == "SessionDuration":
        fields_info = extract_field_info(request.game_name, request.game_version)
        if not fields_info.get("has_session_duration", False):
            raise HTTPException(status_code=400, detail="Поле SessionDuration недоступно для этой игры")

    # Выполняем все анализы
    results = {}
    for analysis in all_analyses:
        query = DSLQuery(
            analysis_type=analysis["id"],
            target_field=request.target_field,
            group_by=request.group_by_field
        )

        # Добавляем фильтры, если есть
        if request.filter_conditions:
            for field, conditions in request.filter_conditions.items():
                for op, value in conditions.items():
                    query.filter(field, op, value)

        # Фильтр по игре
        query.filter("Game.GameName", "eq", request.game_name)
        query.filter("Game.GameVersion", "eq", request.game_version)

        # Выполняем запрос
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