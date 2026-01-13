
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
from contextlib import asynccontextmanager
import json
import re
import logging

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


# Lifespan Events
@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_analysis_collection()
    create_indexes()
    if not developers_collection.find_one({"username": "developer1"}):
        developers_collection.insert_one({
            "username": "developer1",
            "hashed_password": pwd_context.hash("password123")
        })
    yield
    print("Приложение останавливается")


# Инициализация FastAPI с lifespan
app = FastAPI(title="Game Analytics API", description="API для универсального анализа игровых данных",
              lifespan=lifespan)

origins = ["http://localhost:5173"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def create_indexes():
    try:
        games_collection.create_index([("game_name", 1), ("developer_id", 1)], unique=True)
        games_collection.create_index([("versions.version", 1)])
        sessions_collection.create_index([("game_id", 1), ("game_version", 1), ("user_id", 1)])
        sessions_collection.create_index([("user_id", 1)])
        print("Индексы созданы успешно")
    except Exception as e:
        print(f"Ошибка при создании индексов: {str(e)}")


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
    user_id: int


def flatten_dict(d, parent_key='', sep='.'):
    """Преобразует вложенные словари и списки в плоскую структуру"""
    items = []
    for k, v in d.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k
        if isinstance(v, dict):
            items.extend(flatten_dict(v, new_key, sep=sep).items())
        elif isinstance(v, list):
            for i, item in enumerate(v):
                if isinstance(item, dict):
                    items.extend(flatten_dict(item, f"{new_key}.{i}", sep=sep).items())
                else:
                    items.append((f"{new_key}.{i}", item))
        else:
            items.append((new_key, v))
    return dict(items)


def extract_field(data: Dict[str, Any], paths: List[str]) -> Any:
    flat_data = flatten_dict(data)
    for path in paths:
        if path in flat_data:
            return flat_data[path]
    raise ValueError(f"Поле не найдено в {paths}")


# def is_datetime_like(value):
#     """Проверяет, является ли значение строкой в формате даты-времени"""
#     if not isinstance(value, str):
#         logger.debug(f"is_datetime_like: значение {value} не строка")
#         return False
#     try:
#         # Удаляем дублированный часовой пояс или некорректные суффиксы
#         cleaned_value = re.sub(r'(\+\d{2}:\d{2})(\+\d{2}:\d{2})$', r'\1', value)
#         cleaned_value = cleaned_value.replace("+00:00Z", "+00:00")
#         datetime.fromisoformat(cleaned_value)
#         logger.debug(f"is_datetime_like: значение {value} распознано как ISO 8601")
#         return True
#     except ValueError as e:
#         logger.debug(f"is_datetime_like: ошибка парсинга {value}: {str(e)}")
#         return False

def is_datetime_like(value):
    """Проверяет, является ли значение строкой в формате даты-времени"""
    if not isinstance(value, str):
        logger.debug(f"is_datetime_like: значение {value} не строка")
        return False
    try:
        # Удаляем дублированный часовой пояс и некорректные суффиксы
        cleaned_value = re.sub(r'(\+\d{2}:\d{2})(\+\d{2}:\d{2})$', r'\1', value)  # Удаляем второй +00:00
        cleaned_value = cleaned_value.replace("+00:00Z", "+00:00")  # Для старого формата
        cleaned_value = re.sub(r'Z$', '+00:00', cleaned_value)  # Заменяем Z в конце
        datetime.fromisoformat(cleaned_value)
        logger.debug(f"is_datetime_like: значение {value} распознано как ISO 8601")
        return True
    except ValueError as e:
        logger.debug(f"is_datetime_like: ошибка парсинга {value}: {str(e)}")
        return False

# def find_datetime_fields(flat_session, target_fields):
#     datetime_fields = {}
#     datetime_target_fields = set()
#     for field in target_fields:
#         if field in flat_session and is_datetime_like(flat_session[field]):
#             datetime_fields[field] = flat_session[field]
#             datetime_target_fields.add(field)
#     return datetime_fields, datetime_target_fields

# def find_datetime_fields(flat_session, target_fields):
#     """
#     Находит поля с датой-временем из целевых полей сессии.
#     """
#     datetime_fields = {}
#     datetime_target_fields = set()
#
#     for field in target_fields:
#         if field in flat_session and is_datetime_like(flat_session[field]):
#             datetime_fields[field] = flat_session[field]
#             datetime_target_fields.add(field)
#             logger.debug(f"Обнаружено временное поле: {field} = {flat_session[field]}")
#
#     logger.debug(f"Найденные временные поля: {datetime_fields}")
#     return datetime_fields, datetime_target_fields

def find_datetime_fields(flat_session, target_fields):
    """
    Находит поля с датой-временем из целевых полей сессии.
    """
    datetime_fields = {}
    datetime_target_fields = set()

    for field in target_fields:
        if field in flat_session and is_datetime_like(flat_session[field]):
            datetime_fields[field] = flat_session[field]
            datetime_target_fields.add(field)
            logger.debug(f"Обнаружено временное поле: {field} = {flat_session[field]}")

    logger.debug(f"Найденные временные поля: {datetime_fields}")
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


class DSLQuery:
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

    # def prepare_for_duration_analysis(self):
    #     """Подготовка пайплайна для анализа длительности сессии"""
    #     sample_docs = list(sessions_collection.find({"data": {"$exists": True}}, {"data": 1}).limit(5))
    #     if not sample_docs:
    #         logger.warning("Нет данных для анализа длительности сессии")
    #         return False
    #
    #     flat_session = flatten_dict(sample_docs[0]["data"])
    #     all_fields = list(flat_session.keys())
    #     logger.debug(f"Все поля сессии: {all_fields}")
    #     datetime_fields, _ = find_datetime_fields(flat_session, all_fields)
    #
    #     if not datetime_fields:
    #         logger.warning(f"Временные метки не найдены в данных: {all_fields}")
    #         return False
    #
    #     timing = analyze_session_timing(datetime_fields)
    #     start_field = timing["start_field"]
    #     end_field = timing["end_field"]
    #
    #     if not start_field or not end_field:
    #         logger.warning(f"Не удалось определить start_field или end_field: {timing}")
    #         return False
    #
    #     logger.info(f"Используются временные поля: start={start_field}, end={end_field}")
    #     self.pipeline.append({
    #         "$addFields": {
    #             "duration_minutes": {
    #                 "$divide": [
    #                     {"$subtract": [
    #                         {"$dateFromString": {"dateString": f"$data.{end_field}"}},
    #                         {"$dateFromString": {"dateString": f"$data.{start_field}"}}
    #                     ]},
    #                     60000
    #                 ]
    #             }
    #         }
    #     })
    #
    #     return True

    # def prepare_for_duration_analysis(self):
    #     """Подготовка пайплайна для анализа длительности сессии"""
    #     sample_docs = list(sessions_collection.find({"data": {"$exists": True}}, {"data": 1}).limit(5))
    #     if not sample_docs:
    #         logger.warning("Нет данных для анализа длительности сессии")
    #         return False
    #
    #     flat_session = flatten_dict(sample_docs[0]["data"])
    #     all_fields = list(flat_session.keys())
    #     logger.debug(f"Все поля сессии: {all_fields}")
    #     datetime_fields, _ = find_datetime_fields(flat_session, all_fields)
    #
    #     if not datetime_fields:
    #         logger.warning(f"Временные метки не найдены в данных: {all_fields}")
    #         return False
    #
    #     timing = analyze_session_timing(datetime_fields)
    #     start_field = timing["start_field"]
    #     end_field = timing["end_field"]
    #
    #     if not start_field or not end_field:
    #         logger.warning(f"Не удалось определить start_field или end_field: {timing}")
    #         return False
    #
    #     # Проверяем, начинаются ли ключи с data.
    #     prefix = "data." if any(field.startswith("data.") for field in all_fields) else ""
    #     logger.info(f"Используются временные поля: start={start_field}, end={end_field}, prefix={prefix}")
    #     self.pipeline.append({
    #         "$addFields": {
    #             "duration_minutes": {
    #                 "$divide": [
    #                     {"$subtract": [
    #                         {"$dateFromString": {"dateString": f"${prefix}{end_field}"}},
    #                         {"$dateFromString": {"dateString": f"${prefix}{start_field}"}}
    #                     ]},
    #                     60000
    #                 ]
    #             }
    #         }
    #     })
    #
    #     return True

    def prepare_for_duration_analysis(self):
        """Подготовка пайплайна для анализа длительности сессии"""
        sample_docs = list(sessions_collection.find({"data": {"$exists": True}}, {"data": 1}).limit(5))
        if not sample_docs:
            logger.warning("Нет данных для анализа длительности сессии")
            return False

        flat_session = flatten_dict(sample_docs[0]["data"])
        all_fields = list(flat_session.keys())
        logger.debug(f"Все поля сессии: {all_fields}")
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

        # Определяем префикс на основе данных
        prefix = "data." if any(field.startswith("data.") for field in all_fields) else ""
        logger.info(f"Используются временные поля: start={start_field}, end={end_field}, prefix={prefix}")
        self.pipeline.append({
            "$addFields": {
                "duration_minutes": {
                    "$divide": [
                        {"$subtract": [
                            {"$dateFromString": {"dateString": f"${prefix}{end_field}"}},
                            {"$dateFromString": {"dateString": f"${prefix}{start_field}"}}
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
                        "cond": {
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


# def extract_field_info(game_name: str, version: str):
#     """Извлекает информацию о полях из существующих сессий игры включая возможность SessionDuration"""
#     pipeline = [
#         {"$match": {
#             "game_id": {"$in": games_collection.distinct("_id", {"game_name": game_name, "versions.version": version})},
#             "game_version": version
#         }},
#         {"$project": {"data": 1}},  # Извлекаем только поле data
#         {"$limit": 1000}
#     ]
#
#     sessions = list(sessions_collection.aggregate(pipeline))
#     if not sessions:
#         logger.warning(f"Сессии для игры {game_name} версии {version} не найдены")
#         return {"target_fields": [], "group_by_fields": [], "has_session_duration": False}
#
#     target_fields = []
#     group_by_fields = []
#     any_session_has_timing = False
#
#     for session in sessions:
#         if "data" not in session:
#             continue
#         flat_session = flatten_dict(session["data"])
#         for key_porridge, value in flat_session.items():
#             key_lower = key_porridge.lower()
#             # Для целевых полей: ищем ключи, содержащие "results"
#             if 'results' in key_lower and key_porridge not in target_fields:
#                 target_fields.append(key_porridge)
#             # Для полей группировки: ищем ключи, относящиеся к Player или Device
#             if ('player' in key_lower or 'device' in key_lower) and key_porridge not in group_by_fields:
#                 if not any(substring in key_lower for substring in ['userid', 'name']):
#                     group_by_fields.append(key_porridge)
#
#         # Проверяем наличие временных меток
#         datetime_fields, _ = find_datetime_fields(flat_session, list(flat_session.keys()))
#         if datetime_fields:
#             timing = analyze_session_timing(datetime_fields)
#             if timing["start_field"] and timing["end_field"]:
#                 any_session_has_timing = True
#                 logger.debug(f"Найдены временные метки: start={timing['start_field']}, end={timing['end_field']}")
#
#     if any_session_has_timing:
#         target_fields.append("SessionDuration")
#
#     return {
#         "target_fields": sorted(set(target_fields)),
#         "group_by_fields": sorted(group_by_fields),
#         "has_session_duration": any_session_has_timing
#     }

# def extract_field_info(game_name: str, version: str):
#     pipeline = [
#         {"$match": {
#             "game_id": {"$in": games_collection.distinct("_id", {"game_name": game_name, "versions.version": version})},
#             "game_version": version
#         }},
#         {"$project": {"data": 1}},
#         {"$limit": 1000}
#     ]
#
#     sessions = list(sessions_collection.aggregate(pipeline))
#     if not sessions:
#         logger.warning(f"Сессии для игры {game_name} версии {version} не найдены")
#         return {"target_fields": [], "group_by_fields": [], "has_session_duration": False}
#
#     target_fields = []
#     group_by_fields = []
#     any_session_has_timing = False
#
#     for session in sessions:
#         if "data" not in session:
#             continue
#         flat_session = flatten_dict(session["data"])
#         for key_porridge, value in flat_session.items():
#             key_lower = key_porridge.lower()
#             # Включаем поля с "results" или временные поля
#             if ('results' in key_lower or is_datetime_like(value)) and key_porridge not in target_fields:
#                 target_fields.append(key_porridge)
#             # Для полей группировки
#             if ('player' in key_lower or 'device' in key_lower) and key_porridge not in group_by_fields:
#                 if not any(substring in key_lower for substring in ['userid', 'name']):
#                     group_by_fields.append(key_porridge)
#
#         datetime_fields, _ = find_datetime_fields(flat_session, list(flat_session.keys()))
#         if datetime_fields:
#             timing = analyze_session_timing(datetime_fields)
#             if timing["start_field"] and timing["end_field"]:
#                 any_session_has_timing = True
#                 logger.debug(f"Найдены временные метки: start={timing['start_field']}, end={timing['end_field']}")
#
#     if any_session_has_timing:
#         target_fields.append("SessionDuration")
#
#     return {
#         "target_fields": sorted(set(target_fields)),
#         "group_by_fields": sorted(group_by_fields),
#         "has_session_duration": any_session_has_timing
#     }

# def extract_field_info(game_name: str, version: str):
#     pipeline = [
#         {"$match": {
#             "game_id": {"$in": games_collection.distinct("_id", {"game_name": game_name, "versions.version": version})},
#             "game_version": version
#         }},
#         {"$project": {"data": 1, "_id": 1}},
#         {"$limit": 1000}
#     ]
#
#     sessions = list(sessions_collection.aggregate(pipeline))
#     if not sessions:
#         logger.warning(f"Сессии для игры {game_name} версии {version} не найдены")
#         return {"target_fields": [], "group_by_fields": [], "has_session_duration": False}
#
#     target_fields = []
#     group_by_fields = []
#     any_session_has_timing = False
#
#     for session in sessions:
#         if "data" not in session:
#             logger.warning(f"Сессия {session['_id']}: поле data отсутствует")
#             continue
#         flat_session = flatten_dict(session["data"])
#         logger.debug(f"Поля сессии {session['_id']}: {list(flat_session.keys())}")
#
#         for key_porridge, value in flat_session.items():
#             key_lower = key_porridge.lower()
#             # Включаем поля, содержащие "results"
#             if 'results' in key_lower and key_porridge not in target_fields:
#                 target_fields.append(key_porridge)
#                 logger.debug(f"Добавлено поле в target_fields (results): {key_porridge}")
#             # Для полей группировки
#             if ('player' in key_lower or 'device' in key_lower) and key_porridge not in group_by_fields:
#                 if not any(substring in key_lower for substring in ['userid', 'name']):
#                     group_by_fields.append(key_porridge)
#
#         datetime_fields, _ = find_datetime_fields(flat_session, target_fields)
#         if datetime_fields:
#             timing = analyze_session_timing(datetime_fields)
#             if timing["start_field"] and timing["end_field"]:
#                 any_session_has_timing = True
#                 logger.debug(f"Найдены временные метки: start={timing['start_field']}, end={timing['end_field']}")
#
#     if any_session_has_timing:
#         target_fields.append("SessionDuration")
#         logger.debug("SessionDuration добавлен в target_fields")
#
#     logger.info(f"Результат extract_field_info: target_fields={target_fields}, has_session_duration={any_session_has_timing}")
#     return {
#         "target_fields": sorted(set(target_fields)),
#         "group_by_fields": sorted(group_by_fields),
#         "has_session_duration": any_session_has_timing
#     }

def extract_field_info(game_name: str, version: str):
    pipeline = [
        {"$match": {
            "game_id": {"$in": games_collection.distinct("_id", {"game_name": game_name, "versions.version": version})},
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
        logger.debug(f"Поля сессии {session['_id']}: {list(flat_session.keys())}")

        for key, value in flat_session.items():
            key_lower = key.lower()
            # Включаем поля из SessionResults
            if 'results' in key_lower and 'sessionresults' in key_lower and key not in target_fields:
                target_fields.append(key)
                logger.debug(f"Добавлено поле в target_fields (results): {key}")
            # Для полей группировки
            if ('player' in key_lower or 'device' in key_lower) and key not in group_by_fields:
                if not any(substring in key_lower for substring in ['userid', 'name']):
                    group_by_fields.append(key)

        datetime_fields, _ = find_datetime_fields(flat_session, target_fields)
        if datetime_fields:
            timing = analyze_session_timing(datetime_fields)
            if timing["start_field"] and timing["end_field"]:
                any_session_has_timing = True
                logger.debug(f"Найдены временные метки: start={timing['start_field']}, end={timing['end_field']}")

    if any_session_has_timing:
        target_fields.append("SessionDuration")
        logger.debug("SessionDuration добавлен в target_fields")

    logger.info(f"Результат extract_field_info: target_fields={target_fields}, has_session_duration={any_session_has_timing}")
    return {
        "target_fields": sorted(set(target_fields)),
        "group_by_fields": sorted(group_by_fields),
        "has_session_duration": any_session_has_timing
    }

def search_user_id_in_schema(schema: Dict[str, Any], parent_key: str = '', depth: int = 0) -> bool:
    """Рекурсивно ищет поле user_id в JSON Schema по всем возможным путям."""
    if not isinstance(schema, dict):
        return False

    indent = "  " * depth
    logger.debug(f"{indent}Обработка уровня: {parent_key or 'root'}")

    for key, value in schema.items():
        new_key = f"{parent_key}.{key}" if parent_key else key
        logger.debug(f"{indent}  Проверка ключа: {new_key}")

        # Проверяем, соответствует ли текущий путь одному из user_id_paths
        for path in user_id_paths:
            if new_key == path or new_key.endswith(f".{path.split('.')[-1]}"):
                logger.info(f"{indent}  Найден user_id по пути: {new_key}")
                return True

        # Рекурсивно проверяем вложенные словари
        if isinstance(value, dict):
            if search_user_id_in_schema(value, new_key, depth + 1):
                return True
        # Проверяем списки, если они содержат словари
        elif isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict):
                    if search_user_id_in_schema(item, f"{new_key}[{index}]", depth + 1):
                        return True

    return False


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


@app.post("/token-developer")
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    developer = authenticate_developer(form_data.username, form_data.password)
    if not developer:
        raise HTTPException(status_code=401, detail="Неверное имя пользователя или пароль")
    access_token = create_access_token(data={"sub": developer["username"]})
    return {"access_token": access_token, "token_type": "bearer"}


@app.post("/register-user/")
async def register_user(username: str = Body(...), password: str = Body(...)):
    if get_user(username):
        raise HTTPException(status_code=400, detail="Пользователь уже существует")
    hashed_password = pwd_context.hash(password)
    users_collection.insert_one({"username": username, "hashed_password": hashed_password})
    return {"message": "Пользователь зарегистрирован"}


@app.post("/token-user")
async def login_for_user_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
    user = authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(status_code=401, detail="Неверное имя пользователя или пароль")
    access_token = create_access_token(data={"sub": user["username"]})
    return {"access_token": access_token, "token_type": "bearer"}


@app.post("/register-game/")
async def register_game(data: dict = Body(...), developer: dict = Depends(get_current_developer)):
    game_name = data.get("game_name")
    version = data.get("version")
    template = data.get("validation_template")
    if not game_name or not version or not template:
        raise HTTPException(status_code=400, detail="Необходимо указать 'game_name', 'version' и 'validation_template'")

    logger.info(f"Регистрация игры: {game_name} v{version}")
    # Проверка наличия user_id в шаблоне JSON Schema
    if not search_user_id_in_schema(template):
        logger.error(f"Шаблон для {game_name} v{version} не содержит допустимое поле user_id")
        raise HTTPException(status_code=400, detail="Шаблон не содержит допустимое поле user_id")

    existing_game = games_collection.find_one({"game_name": game_name, "developer_id": developer["_id"]})
    if existing_game:
        if any(v["version"] == version for v in existing_game["versions"]):
            raise HTTPException(status_code=400, detail="Версия уже существует")
        games_collection.update_one(
            {"_id": existing_game["_id"]},
            {"$push": {"versions": {"version": version, "validation_template": template}}}
        )
    else:
        games_collection.insert_one({
            "game_name": game_name,
            "developer_id": developer["_id"],
            "versions": [{"version": version, "validation_template": template}]
        })
    logger.info(f"Игра {game_name} v{version} успешно зарегистрирована")
    return {"message": "Игра успешно зарегистрирована"}


@app.get("/games/")
async def list_games(developer: dict = Depends(get_current_developer)):
    games = list(games_collection.find(
        {"developer_id": developer["_id"]},
        {"_id": 0, "game_name": 1, "versions.version": 1}
    ))
    return {"games": [{"game_name": g["game_name"], "versions": [v["version"] for v in g["versions"]]} for g in games]}


@app.get("/game-versions/{game_name}")
async def get_game_versions(game_name: str, developer: dict = Depends(get_current_developer)):
    game = games_collection.find_one(
        {"game_name": game_name, "developer_id": developer["_id"]},
        {"versions.version": 1}
    )
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")
    versions = [v["version"] for v in game.get("versions", [])]
    return {"versions": versions}


@app.post("/submit-developer-session/")
async def submit_developer_session(data: dict = Body(...), developer: dict = Depends(get_current_developer)):
    return process_session_submission(data, role="developer", username=developer["username"],
                                      developer_id=developer["_id"])


@app.post("/submit-user-session/")
async def submit_user_session(data: dict = Body(...), user: dict = Depends(get_current_user)):
    return process_session_submission(data, role="user", username=user["username"])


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
    game = games_collection.find_one(
        {"game_name": game_name, "versions.version": version, "developer_id": developer["_id"]})
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")
    return extract_field_info(game_name, version)


@app.post("/run-user-analysis/")
async def run_user_analysis(
        request: UserAnalysisRequest = Body(...),
        developer: dict = Depends(get_current_developer)
):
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
    logger.debug(f"target_fields для анализа: {target_fields}")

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
        logger.debug(f"Поля сессии {session_id}: {list(flat_session.keys())}")

        datetime_fields, datetime_target_fields = find_datetime_fields(flat_session, target_fields)
        non_datetime_target_fields = [field for field in target_fields if field not in datetime_target_fields]
        target_values = {field: flat_session[field] for field in non_datetime_target_fields if field in flat_session}

        if not datetime_fields:
            logger.warning(f"Сессия {session_id}: временные метки не найдены")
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
                    # Обрабатываем некорректный формат
                    cleaned_start_time = re.sub(r'(\+\d{2}:\d{2})(\+\d{2}:\d{2})$', r'\1', start_time)
                    cleaned_end_time = re.sub(r'(\+\d{2}:\d{2})(\+\d{2}:\d{2})$', r'\1', end_time)
                    start_dt = datetime.fromisoformat(cleaned_start_time)
                    end_dt = datetime.fromisoformat(cleaned_end_time)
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
        logger.warning(f"Анализ пользователя {request.user_id}: временные метки не найдены")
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
    return {
        "game_name": request.game_name,
        "game_version": request.game_version,
        "user_id": request.user_id,
        "sessions": results,
        "time_analysis": session_time_analysis
    }


@app.post("/run-all-analyses/")
async def run_all_analyses(request: AllAnalysesRequest = Body(...), developer: dict = Depends(get_current_developer)):
    game = games_collection.find_one(
        {"game_name": request.game_name, "versions.version": request.game_version, "developer_id": developer["_id"]})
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


def process_session_submission(data: dict, role: str, username: str = None, developer_id: ObjectId = None):
    try:
        game_name = extract_field(data, game_name_paths)
        game_version = extract_field(data, game_version_paths)
        user_id = extract_field(data, user_id_paths)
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

    session_data = {
        "game_id": game["_id"],
        "game_version": game_version,
        "user_id": user_id,
        "data": data
    }
    sessions_collection.insert_one(session_data)
    return {"message": "Сессия успешно сохранена!"}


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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)