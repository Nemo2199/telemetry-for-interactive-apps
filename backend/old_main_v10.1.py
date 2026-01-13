from fastapi import FastAPI, HTTPException, Depends, Body
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.middleware.cors import CORSMiddleware
from passlib.context import CryptContext
from pymongo import MongoClient
from datetime import datetime, timedelta
from jose import JWTError, jwt
from typing import Dict, List, Optional, Union, Any
from pydantic import BaseModel, Field
from bson import ObjectId
import json
import re
import logging
import uuid

# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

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
ACCESS_TOKEN_EXPIRE_MINUTES = 60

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


class UserAnalysisRequest(BaseModel):
    game_name: str
    game_version: str


class GameRegistrationRequest(BaseModel):
    game_name: str
    version: str
    validation_template: Dict[str, Any]


def flatten_dict(d, parent_key='', sep='.'):
    """Преобразует вложенные словари в плоскую структуру"""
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
    """Проверяет, является ли значение строкой в формате даты-времени"""
    if not isinstance(value, str):
        return False
    iso_pattern = r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?([+-]\d{2}:\d{2}|Z)?$'
    return bool(re.match(iso_pattern, value))


def find_datetime_fields(flat_session, target_fields):
    """Находит поля с датой-временем из целевых полей сессии"""
    datetime_fields = {}
    datetime_target_fields = set()
    for field in target_fields:
        if field in flat_session and is_datetime_like(flat_session[field]):
            datetime_fields[field] = flat_session[field]
            datetime_target_fields.add(field)
    return datetime_fields, datetime_target_fields


def analyze_session_timing(datetime_fields):
    """Определяет start_time и end_time из полей даты-времени"""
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


def extract_field_info(game_name: str, version: str):
    """Извлекает информацию о полях из существующих сессий игры"""
    pipeline = [
        {"$match": {
            "game_id": {"$in": games_collection.distinct("_id", {
                "game_name": game_name,
                "versions.version": version
            })},
            "game_version": version
        }},
        {"$project": {"data": 1, "_id": 1}},
        {"$limit": 1000}
    ]

    sessions = list(sessions_collection.aggregate(pipeline))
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
    """Класс DSL для построения аналитических запросов"""

    def __init__(self, analysis_type: str, target_field: str, group_by: str):
        self.analysis_type = analysis_type
        self.target_field = target_field
        self.group_by = group_by
        self.filters = {}
        self.pipeline = []
        self.is_duration_field = (target_field == "SessionDuration")

    def is_numeric_field(self):
        pipeline = [
            {"$match": {**self.filters, f"data.{self.group_by}": {"$exists": True}}},
            {"$project": {"is_numeric": {"$in": [{"$type": f"$data.{self.group_by}"}, ["double", "int", "long"]]}}},
            {"$match": {"is_numeric": False}},
            {"$limit": 1}
        ]
        result = list(sessions_collection.aggregate(pipeline))
        return len(result) == 0

    def prepare_for_duration_analysis(self):
        sample_docs = list(sessions_collection.find({"data": {"$exists": True}}, {"data": 1}).limit(5))
        if not sample_docs:
            logger.warning("Нет данных для анализа длительности сессии")
            return False

        flat_session = flatten_dict(sample_docs[0]["data"])
        all_fields = list(flat_session.keys())
        datetime_fields, _ = find_datetime_fields(flat_session, all_fields)

        if not datetime_fields:
            logger.warning(f"Временные метки не найдены в данных: {all_fields}")
            return False

        timing = analyze_session_timing(datetime_fields)
        start_field = timing["start_field"]
        end_field = timing["end_field"]

        if not start_field or not end_field:
            logger.warning(f"Не удалось определить start_field или end_field: {timing}")
            return False

        logger.info(f"Используются временные поля: start={start_field}, end={end_field}")
        self.pipeline.append({
            "$addFields": {
                "duration_minutes": {
                    "$divide": [
                        {"$subtract": [
                            {"$dateFromString": {"dateString": f"$data.{end_field}"}},
                            {"$dateFromString": {"dateString": f"$data.{start_field}"}}
                        ]},
                        60000
                    ]
                }
            }
        })
        return True

    def filter(self, field: str, operator: str, value: Any):
        if operator not in ["eq", "gt", "lt", "gte", "lte", "ne", "in", "nin"]:
            raise ValueError(f"Неподдерживаемый оператор: {operator}")
        mongo_op = f"${operator}"
        if field not in self.filters:
            self.filters[field] = {}
        self.filters[field][mongo_op] = value
        return self

    def build(self):
        if self.filters:
            updated_filters = {f"data.{k}" if k not in ["game_id", "game_version", "user_id"] else k: v
                               for k, v in self.filters.items()}
            self.pipeline.append({"$match": updated_filters})

        if self.is_duration_field:
            if not self.prepare_for_duration_analysis():
                return [{"$match": {"_id": None}}]
            actual_target_field = "duration_minutes"
        else:
            actual_target_field = f"data.{self.target_field}"

        is_numeric = self.is_numeric_field()
        if is_numeric:
            unique_count_pipeline = [
                {"$match": self.filters},
                {"$group": {"_id": f"$data.{self.group_by}"}},
                {"$counts": "unique_count"}
            ]
            unique_count_result = list(sessions_collection.aggregate(unique_count_pipeline))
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
                min_max = list(sessions_collection.aggregate(min_max_pipeline))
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
            top_values = [doc['_id'] for doc in sessions_collection.aggregate(top_values_pipeline)]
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


def get_developer(username: str):
    return developers_collection.find_one({"username": username})


def get_user(username: str):
    return users_collection.find_one({"username": username})


def authenticate_user_or_developer(username: str, password: str):
    user = get_user(username)
    if user and verify_password(password, user["hashed_password"]):
        return {"type": "user", "data": user}
    developer = get_developer(username)
    if developer and verify_password(password, developer["hashed_password"]):
        return {"type": "developer", "data": developer}
    return None


async def get_current_user_or_developer(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        user_id: str = payload.get("user_id")
        role: str = payload.get("role")
        if username is None or role not in ["user", "developer"]:
            raise HTTPException(status_code=401, detail="Неверный токен")
        if role == "user":
            user = get_user(username)
            if user is None:
                raise HTTPException(status_code=401, detail="Пользователь не найден")
            return {"type": "user", "data": user, "user_id": user_id}
        else:
            developer = get_developer(username)
            if developer is None:
                raise HTTPException(status_code=401, detail="Разработчик не найден")
            return {"type": "developer", "data": developer}
    except JWTError:
        raise HTTPException(status_code=401, detail="Неверный токен")


@app.post("/token")
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    auth_result = authenticate_user_or_developer(form_data.username, form_data.password)
    if not auth_result:
        raise HTTPException(status_code=401, detail="Неверное имя пользователя или пароль")

    role = auth_result["type"]
    entity = auth_result["data"]

    token_data = {
        "sub": entity["username"],
        "role": role
    }

    # Для пользователя добавляем user_id в токен
    if role == "user":
        session = sessions_collection.find_one({"user_id": {"$exists": True}}, {"user_id": 1})
        if session and "user_id" in session:
            token_data["user_id"] = str(session["user_id"])
        else:
            token_data["user_id"] = str(entity["_id"])  # Используем _id как запасной вариант

    access_token = create_access_token(data=token_data)
    return {"access_token": access_token, "token_type": "bearer", "role": role}


@app.post("/register-user/")
async def register_user(username: str = Body(...), password: str = Body(...)):
    if get_user(username):
        raise HTTPException(status_code=400, detail="Пользователь уже существует")
    hashed_password = pwd_context.hash(password)
    users_collection.insert_one({"username": username, "hashed_password": hashed_password})
    return {"message": "Пользователь зарегистрирован"}


@app.post("/register-game/")
async def register_game(request: GameRegistrationRequest = Body(...),
                        current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут регистрировать игры")
    developer = current["data"]

    if not request.game_name or not request.version or not request.validation_template:
        raise HTTPException(status_code=400, detail="Необходимо указать 'game_name', 'version' и 'validation_template'")

    existing_game = games_collection.find_one({"game_name": request.game_name, "developer_id": developer["_id"]})
    if existing_game:
        if any(v["version"] == request.version for v in existing_game["versions"]):
            raise HTTPException(status_code=400, detail="Версия уже существует")
        games_collection.update_one(
            {"_id": existing_game["_id"]},
            {"$push": {"versions": {"version": request.version, "validation_template": request.validation_template}}}
        )
        message = "Новая версия игры успешно зарегистрирована"
    else:
        games_collection.insert_one({
            "game_name": request.game_name,
            "developer_id": developer["_id"],
            "versions": [{"version": request.version, "validation_template": request.validation_template}]
        })
        message = "Новая игра успешно зарегистрирована"
    return {"message": message}


@app.get("/games/")
async def list_games(current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут просматривать список игр")
    developer = current["data"]

    games = list(games_collection.find(
        {"developer_id": developer["_id"]},
        {"_id": 0, "game_name": 1, "versions.version": 1}
    ))
    return {"games": [{"game_name": g["game_name"], "versions": [v["version"] for v in g["versions"]]} for g in games]}


def process_session_submission(data: dict, role: str, username: str = None, developer_id: ObjectId = None,
                               user_id: str = None):
    try:
        game_name = extract_field(data, game_name_paths)
        game_version = extract_field(data, game_version_paths)
        session_user_id = extract_field(data, user_id_paths)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    game = games_collection.find_one(
        {"game_name": game_name, "versions.version": game_version,
         "developer_id": developer_id if role == "developer" else {"$exists": True}},
        {"_id": 1}
    )
    if not game:
        msg = "Игра не найдена. Сначала зарегистрируйте игру через /register-game/." if role == "developer" else "Игра не найдена"
        raise HTTPException(status_code=404, detail=msg)

    # Для пользователя проверяем, что user_id из данных совпадает с user_id из токена
    if role == "user" and str(session_user_id) != str(user_id):
        raise HTTPException(status_code=403, detail="Вы можете отправлять сессии только для своего user_id")

    session_data = {
        "game_id": game["_id"],
        "game_version": game_version,
        "user_id": session_user_id,
        "data": data
    }
    sessions_collection.insert_one(session_data)
    return {"message": "Сессия успешно сохранена!"}


def extract_field(data: Dict[str, Any], paths: List[str]) -> Any:
    flat_data = flatten_dict(data)
    for path in paths:
        if path in flat_data:
            return flat_data[path]
    raise ValueError(f"Поле не найдено в {paths}")


@app.get("/game-versions/{game_name}")
async def get_game_versions(game_name: str, current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут просматривать версии игр")
    developer = current["data"]

    game = games_collection.find_one(
        {"game_name": game_name, "developer_id": developer["_id"]},
        {"_id": 0, "versions.version": 1}
    )
    if not game:
        logger.warning(f"Игра {game_name} не найдена для developer_id={developer['_id']}")
        raise HTTPException(status_code=404, detail="Игра не найдена")
    return {"game_name": game_name, "versions": [v["version"] for v in game["versions"]]}


@app.post("/submit-developer-session/")
async def submit_developer_session(data: dict = Body(...), current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут отправлять сессии от имени разработчика")
    developer = current["data"]

    return process_session_submission(data, role="developer", username=developer["username"],
                                      developer_id=developer["_id"])


@app.post("/submit-user-session/")
async def submit_user_session(data: dict = Body(...), current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "user":
        raise HTTPException(status_code=403, detail="Только пользователи могут отправлять пользовательские сессии")
    user = current["data"]
    user_id = current.get("user_id")

    return process_session_submission(data, role="user", username=user["username"], user_id=user_id)


@app.post("/register-analysis/")
async def register_analysis(analysis: AnalysisConfig = Body(...),
                            current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут регистрировать анализы")
    developer = current["data"]

    existing = analysis_collection.find_one({"id": analysis.id})
    if existing:
        raise HTTPException(status_code=400, detail="Такой анализ уже существует")
    analysis_collection.insert_one(analysis.dict())
    return {"message": "Анализ успешно зарегистрирован"}


@app.get("/analysis-types/")
async def list_analysis(current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут просматривать типы анализов")
    analyses = list(analysis_collection.find({}, {"_id": 0}))
    return {"analysis_types": analyses}


@app.get("/game-fields/{game_name}/{version}")
async def get_game_fields(game_name: str, version: str, current: dict = Depends(get_current_user_or_developer)):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут просматривать поля игры")
    developer = current["data"]

    game = games_collection.find_one(
        {"game_name": game_name, "versions.version": version, "developer_id": developer["_id"]})
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")
    return extract_field_info(game_name, version)


@app.post("/run-user-analysis/")
async def run_user_analysis(
        request: UserAnalysisRequest = Body(...),
        current: dict = Depends(get_current_user_or_developer)
):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут запускать анализ по любому пользователю")
    developer = current["data"]

    game = games_collection.find_one(
        {"game_name": request.game_name, "versions.version": request.game_version, "developer_id": developer["_id"]}
    )
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    pipeline = [
        {"$match": {
            "game_id": game["_id"],
            "game_version": request.game_version,
            "user_id": request.user_id
        }},
        {"$project": {"data": 1, "_id": 1}}
    ]

    sessions = list(sessions_collection.aggregate(pipeline))
    if not sessions:
        raise HTTPException(status_code=404, detail="Пользователь с таким UserID не найден")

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
                "message": "Анализ конкретного пользователя по времени невозможен, т.к. не найдены временные метки",
                "sessions_with_full_timing": 0,
                "sessions_with_partial_timing": 0,
                "sessions_without_timing": len(sessions)
            }
        }
    elif session_time_analysis["sessions_with_full_timing"] == 0:
        session_time_analysis["status"] = "partial_timing"
        session_time_analysis["message"] = (
            "Анализ продолжительности сессии пользователя невозможен, т.к. не найдено время окончания сессии"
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
    if current["type"] != "user":
        raise HTTPException(status_code=403, detail="Только пользователи могут запускать анализ своих данных")

    user = current["data"]
    user_id = current.get("user_id")

    game = games_collection.find_one(
        {"game_name": request.game_name, "versions.version": request.game_version}
    )
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    pipeline = [
        {"$match": {
            "game_id": game["_id"],
            "game_version": request.game_version,
            "user_id": user_id
        }},
        {"$project": {"data": 1, "_id": 1}}
    ]

    sessions = list(sessions_collection.aggregate(pipeline))
    if not sessions:
        raise HTTPException(status_code=404, detail="Сессии для вашего пользователя не найдены")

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
            "user_id": user_id,
            "sessions": {},
            "time_analysis": {
                "status": "no_timing",
                "message": "Анализ по времени невозможен, т.к. не найдены временные метки",
                "sessions_with_full_timing": 0,
                "sessions_with_partial_timing": 0,
                "sessions_without_timing": len(sessions)
            }
        }
    elif session_time_analysis["sessions_with_full_timing"] == 0:
        session_time_analysis["status"] = "partial_timing"
        session_time_analysis["message"] = (
            "Анализ продолжительности сессии невозможен, т.к. не найдено время окончания сессии"
        )

    return {
        "game_name": request.game_name,
        "game_version": request.game_version,
        "user_id": user_id,
        "sessions": results,
        "time_analysis": session_time_analysis
    }


@app.post("/run-all-analyses/")
async def run_all_analyses(
        request: AllAnalysesRequest = Body(...),
        current: dict = Depends(get_current_user_or_developer)
):
    if current["type"] != "developer":
        raise HTTPException(status_code=403, detail="Только разработчики могут запускать все анализы")
    developer = current["data"]

    game = games_collection.find_one(
        {"game_name": request.game_name, "versions.version": request.game_version, "developer_id": developer["_id"]}
    )
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    all_analyses = list(analysis_collection.find({}, {"_id": 0}))
    if not all_analyses:
        raise HTTPException(status_code=404, detail="Типы анализа не найдены")

    if request.target_field == "SessionDuration":
        fields_info = extract_field_info(request.game_name, request.game_version)
        if not fields_info.get("has_session_duration", False):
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
    if not developers_collection.find_one({"username": "developer1"}):
        developers_collection.insert_one({
            "username": "developer1",
            "hashed_password": pwd_context.hash("password123")
        })


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)