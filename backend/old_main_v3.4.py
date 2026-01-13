# пытаемся менять анализ среднего, медианы, моды  #3.4, основа 3.3
# максимальное и минимальное правильно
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


class AnalysisRequest(BaseModel):
    game_name: str
    game_version: str
    analysis_id: str
    target_field: str
    group_by_field: str
    filter_conditions: Optional[Dict[str, Any]] = None


class DSLQuery:
    """Класс DSL для построения аналитических запросов"""

    def __init__(self, analysis_type: str, target_field: str, group_by: str):
        self.analysis_type = analysis_type
        self.target_field = target_field
        self.group_by = group_by
        self.filters = {}
        self.pipeline = []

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
        """Построить MongoDB агрегационный pipeline"""
        # Добавляем этап фильтрации, если есть фильтры
        if self.filters:
            self.pipeline.append({"$match": self.filters})

        # Добавляем основной этап анализа
        if self.analysis_type == "max_value":
            self.pipeline.append({
                "$group": {
                    "_id": f"${self.group_by}",
                    "result": {"$max": f"${self.target_field}"}
                }
            })
            # Сортировка для max_value - по убыванию
            self.pipeline.append({"$sort": {"result": -1}})

        elif self.analysis_type == "min_value":
            self.pipeline.append({
                "$group": {
                    "_id": f"${self.group_by}",
                    "result": {"$min": f"${self.target_field}"}
                }
            })
            # Сортировка для min_value - по возрастанию
            self.pipeline.append({"$sort": {"result": 1}})

        elif self.analysis_type == "average_value":
            # Исправляем расчет среднего значения
            self.pipeline.append({
                "$group": {
                    "_id": f"${self.group_by}",
                    "sum": {"$sum": f"${self.target_field}"},
                    "counts": {"$sum": 1}
                }
            })
            # Добавляем этап для правильного расчета среднего
            self.pipeline.append({
                "$project": {
                    "_id": 1,
                    "result": {"$divide": ["$sum", "$counts"]}
                }
            })
            # Сортировка для average_value - по убыванию среднего значения
            self.pipeline.append({"$sort": {"_id": 1}})

        elif self.analysis_type == "median_value":
            # Заменяем count_by_group на медиану
            # Для медианы нам нужно собрать все значения в массив
            self.pipeline.extend([
                # Собираем все значения для каждой группы
                {"$group": {
                    "_id": f"${self.group_by}",
                    "values": {"$push": f"${self.target_field}"}
                }},
                # Сортируем значения для нахождения медианы
                {"$project": {
                    "_id": 1,
                    "sortedValues": {"$sortArray": {"input": "$values", "sortBy": 1}},
                    "counts": {"$size": "$values"}
                }},
                # Вычисляем медиану
                {"$project": {
                    "_id": 1,
                    "result": {
                        "$cond": [
                            {"$eq": [{"$mod": ["$counts", 2]}, 0]},
                            # Если четное количество элементов - берем среднее двух средних
                            {"$avg": [
                                {"$arrayElemAt": ["$sortedValues", {"$subtract": [{"$divide": ["$counts", 2]}, 1]}]},
                                {"$arrayElemAt": ["$sortedValues", {"$divide": ["$counts", 2]}]}
                            ]},
                            # Если нечетное - берем средний элемент
                            {"$arrayElemAt": ["$sortedValues", {"$floor": {"$divide": ["$counts", 2]}}]}
                        ]
                    }
                }}
            ])
            # Сортировка по значению медианы по убыванию
            self.pipeline.append({"$sort": {"_id": 1}})

        elif self.analysis_type == "mode_value":
            # Заменяем distribution на моду
            self.pipeline.extend([
                # Группируем значения по целевому полю и подсчитываем их
                {"$group": {
                    "_id": {
                        "group": f"${self.group_by}",
                        "value": f"${self.target_field}"
                    },
                    "counts": {"$sum": 1}
                }},
                # Сортируем по количеству по убыванию для каждой группы
                {"$sort": {"_id.group": 1, "counts": -1}},
                # Находим наиболее частое значение (моду) для каждой группы
                {"$group": {
                    "_id": "$_id.group",
                    "modeValue": {"$first": "$_id.value"},
                    "modeCount": {"$first": "$counts"}
                }},
                # Переименовываем поле для обеспечения единообразия
                {"$project": {
                    "_id": 1,
                    "result": "$modeValue",
                    "counts": "$modeCount"
                }}
            ])
            # Сортировка результатов по id группы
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


# Получение полей из сессий
def extract_field_info(game_name: str, version: str):
    """Извлекает информацию о полях из существующих сессий игры согласно новой логике"""
    pipeline = [
        {"$match": {"Game.GameName": game_name, "Game.GameVersion": version}},
        {"$limit": 100}  # Проверяем только 100 последних сессий
    ]

    sessions = list(sessions_collection.aggregate(pipeline))
    if not sessions:
        return {"target_fields": [], "group_by_fields": []}

    # Анализируем структуру
    target_fields = []
    group_by_fields = []

    for session in sessions:
        flat_session = flatten_dict(session)
        for key, value in flat_session.items():
            key_lower = key.lower()

            # Для целевых полей: ищем ключи, содержащие "results"
            if 'results' in key_lower and key not in target_fields:
                target_fields.append(key)

            # Для полей группировки: ищем ключи, относящиеся к Player или Device
            if ('player' in key_lower or 'device' in key_lower) and key not in group_by_fields:
                group_by_fields.append(key)

    return {
        "target_fields": sorted(target_fields),  # Поля для целевого анализа (содержат "results")
        "group_by_fields": sorted(group_by_fields)  # Поля для группировки (содержат "player" или "device")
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


# Эндпоинт для выполнения анализа
@app.post("/run-analysis/")
async def run_analysis(
        request: AnalysisRequest = Body(...),
        developer: dict = Depends(get_current_developer)
):
    # Получаем информацию об анализе
    analysis = analysis_collection.find_one({"id": request.analysis_id})
    if not analysis:
        raise HTTPException(status_code=404, detail="Анализ не найден")

    # Ищем игру по game_name и game_version
    game = games_collection.find_one({"game_name": request.game_name, "version": request.game_version})
    if not game:
        raise HTTPException(status_code=404, detail="Игра не найдена")

    # Проверяем, что игра принадлежит этому разработчику
    if game["developer"] != developer["username"]:
        raise HTTPException(status_code=403, detail="У вас нет доступа к этой игре")

    # Создаем DSL запрос
    query = DSLQuery(
        analysis_type=analysis["id"],
        target_field=request.target_field,
        group_by=request.group_by_field
    )

    # Добавляем фильтры, если они есть
    if request.filter_conditions:
        for field, conditions in request.filter_conditions.items():
            for op, value in conditions.items():
                query.filter(field, op, value)

    # Добавляем фильтр для конкретной игры
    query.filter("Game.GameName", "eq", request.game_name)
    query.filter("Game.GameVersion", "eq", request.game_version)

    # Выполняем запрос
    pipeline = query.build()
    result = list(sessions_collection.aggregate(pipeline))

    return {
        "analysis_id": request.analysis_id,
        "game_name": request.game_name,
        "game_version": request.game_version,
        "target_field": request.target_field,
        "group_by": request.group_by_field,
        "result": result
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