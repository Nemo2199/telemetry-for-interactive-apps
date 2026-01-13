from pymongo import MongoClient
from bson import ObjectId
import logging
import datetime
from typing import Dict, List, Any

# Настройка логирования
logging.basicConfig(
    filename=f'migration_{datetime.datetime.now().strftime("%Y%m%d_%H%M%S")}.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# Подключение к MongoDB
client = MongoClient("mongodb://localhost:27017/")
db = client['games_db']

# Коллекции
games_collection = db['games']
sessions_collection = db['sessions']
developers_collection = db['developers']
games_backup_collection = db['games_backup']
sessions_backup_collection = db['sessions_backup']

# Глобальные переменные для путей поиска
game_name_paths = ["Game.GameName", "game.gameName", "Game.gameName", "game.GameName",
                   "gameName", "game_name", "GameName", "Game_Name"]
game_version_paths = ["Game.GameVersion", "game.gameVersion", "Game.gameVersion", "game.GameVersion",
                      "gameVersion", "game_version", "GameVersion", "Game_Version"]
user_id_paths = ["Player.UserID", "player.userId", "Player.userId", "player.UserID",
                 "userId", "user_id", "UserID", "User_Id"]


def flatten_dict(d: Dict[str, Any], parent_key: str = '', sep: str = '.') -> Dict[str, Any]:
    """Преобразует вложенные словари в плоскую структуру."""
    items = []
    for k, v in d.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k
        if isinstance(v, dict):
            items.extend(flatten_dict(v, new_key, sep).items())
        elif isinstance(v, list):
            pass
        else:
            items.append((new_key, v))
    return dict(items)


def extract_field(data: Dict[str, Any], paths: List[str]) -> Any:
    """Извлекает поле из данных по списку путей."""
    flat_data = flatten_dict(data)
    for path in paths:
        if path in flat_data:
            return flat_data[path]
    return None


def backup_collections():
    """Создает резервные копии коллекций games и sessions."""
    try:
        # Удаляем старые резервные копии
        games_backup_collection.drop()
        sessions_backup_collection.drop()

        # Копируем games
        games = list(games_collection.find())
        if games:
            games_backup_collection.insert_many(games)
            logging.info(f"Создана резервная копия games: {len(games)} записей")

        # Копируем sessions
        sessions = list(sessions_collection.find())
        if sessions:
            sessions_backup_collection.insert_many(sessions)
            logging.info(f"Создана резервная копия sessions: {len(sessions)} записей")
    except Exception as e:
        logging.error(f"Ошибка при создании резервных копий: {str(e)}")
        raise


def migrate_games():
    """Мигрирует коллекцию games в новый формат."""
    migrated_count = 0
    failed_count = 0

    for game in games_collection.find():
        try:
            # Извлекаем данные из старой структуры
            game_id = game["_id"]
            game_name = game.get("game_name")
            version = game.get("version")
            validation_template = game.get("validation_template")
            developer_username = game.get("developer")

            if not all([game_name, version, validation_template, developer_username]):
                logging.warning(
                    f"Пропущена запись games {game_id}: отсутствуют необходимые поля (game_name={game_name}, version={version}, developer={developer_username})")
                failed_count += 1
                continue

            # Находим developer_id
            developer = developers_collection.find_one({"username": developer_username})
            if not developer:
                logging.warning(f"Пропущена запись games {game_id}: разработчик {developer_username} не найден")
                failed_count += 1
                continue

            developer_id = developer["_id"]

            # Проверяем, существует ли уже игра с таким game_name и developer_id
            existing_game = games_collection.find_one({
                "game_name": game_name,
                "developer_id": developer_id,
                "_id": {"$ne": game_id}
            })

            if existing_game:
                # Проверяем, нет ли уже этой версии
                if any(v["version"] == version for v in existing_game.get("versions", [])):
                    logging.info(f"Версия {version} уже существует для игры {game_name} (developer_id: {developer_id})")
                    games_collection.delete_one({"_id": game_id})
                    continue

                # Добавляем версию к существующей игре
                games_collection.update_one(
                    {"_id": existing_game["_id"]},
                    {
                        "$push": {
                            "versions": {
                                "version": version,
                                "validation_template": validation_template
                            }
                        },
                        "$unset": {
                            "version": "",
                            "validation_template": "",
                            "developer": ""
                        }
                    }
                )
                # Удаляем старую запись
                games_collection.delete_one({"_id": game_id})
                logging.info(
                    f"Добавлена версия {version} к существующей игре {game_name} (developer_id: {developer_id}, existing_id: {existing_game['_id']})")
            else:
                # Обновляем запись в новый формат
                new_game = {
                    "developer_id": developer_id,
                    "game_name": game_name,
                    "versions": [{
                        "version": version,
                        "validation_template": validation_template
                    }]
                }
                games_collection.update_one(
                    {"_id": game_id},
                    {
                        "$set": new_game,
                        "$unset": {
                            "version": "",
                            "validation_template": "",
                            "developer": ""
                        }
                    },
                    upsert=False
                )
                logging.info(f"Мигрирована игра {game_name} (id: {game_id})")

            migrated_count += 1
        except Exception as e:
            logging.error(f"Ошибка при миграции игры {game_id}: {str(e)}")
            failed_count += 1

    return migrated_count, failed_count


def migrate_sessions():
    """Мигрирует коллекцию sessions в новый формат."""
    migrated_count = 0
    failed_count = 0

    for session in sessions_collection.find():
        try:
            session_id = session["_id"]
            # Создаем копию исходного JSON без _id
            session_data = session.copy()
            session_data.pop("_id", None)  # Удаляем _id из data

            # Извлекаем поля
            game_name = extract_field(session, game_name_paths)
            game_version = extract_field(session, game_version_paths)
            user_id = extract_field(session, user_id_paths)

            if not all([game_name, game_version, user_id]):
                logging.warning(
                    f"Пропущена запись sessions {session_id}: отсутствуют необходимые поля (game_name={game_name}, game_version={game_version}, user_id={user_id})")
                failed_count += 1
                continue

            # Находим game_id
            game = games_collection.find_one({"game_name": game_name, "versions.version": game_version})
            if not game:
                logging.warning(
                    f"Пропущена запись sessions {session_id}: игра {game_name} (версия {game_version}) не найдена")
                failed_count += 1
                continue

            game_id = game["_id"]

            # Формируем новую структуру с нужным порядком полей
            new_session = {
                "_id": session_id,
                "game_id": game_id,
                "game_version": game_version,
                "user_id": user_id,
                "data": session_data
            }

            # Удаляем старый документ и вставляем новый
            sessions_collection.delete_one({"_id": session_id})
            sessions_collection.insert_one(new_session)
            logging.info(
                f"Мигрирована сессия {session_id} для игры {game_name} (версия {game_version}, user_id: {user_id})")
            migrated_count += 1
        except Exception as e:
            logging.error(f"Ошибка при миграции сессии {session_id}: {str(e)}")
            failed_count += 1

    return migrated_count, failed_count


def main():
    logging.info("Начало миграции")

    try:
        # Создаем резервные копии
        backup_collections()

        # Мигрируем games
        games_migrated, games_failed = migrate_games()
        logging.info(f"Миграция games завершена: {games_migrated} успешно, {games_failed} ошибок")

        # Мигрируем sessions
        sessions_migrated, sessions_failed = migrate_sessions()
        logging.info(f"Миграция sessions завершена: {sessions_migrated} успешно, {sessions_failed} ошибок")

        logging.info("Миграция завершена")
        print(f"Миграция завершена. Проверьте лог в migration_*.log")
        print(f"games: {games_migrated} успешно, {games_failed} ошибок")
        print(f"sessions: {sessions_migrated} успешно, {sessions_failed} ошибок")
    except Exception as e:
        logging.error(f"Критическая ошибка миграции: {str(e)}")
        print(f"Произошла ошибка: {str(e)}. Проверьте лог.")
        raise


if __name__ == "__main__":
    main()