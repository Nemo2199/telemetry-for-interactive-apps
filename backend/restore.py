from pymongo import MongoClient
import logging
import datetime

# Настройка логирования
logging.basicConfig(
    filename=f'restore_{datetime.datetime.now().strftime("%Y%m%d_%H%M%S")}.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# Подключение к MongoDB
client = MongoClient("mongodb://localhost:27017/")
db = client['games_db']

# Коллекции
games_collection = db['games']
sessions_collection = db['sessions']
games_backup_collection = db['games_backup']
sessions_backup_collection = db['sessions_backup']

def restore_collections():
    try:
        # Удаляем коллекцию games
        games_collection.drop()
        logging.info("Коллекция games удалена")

        # Копируем данные из games_backup
        games_backup = list(games_backup_collection.find())
        if games_backup:
            games_collection.insert_many(games_backup)
            logging.info(f"Восстановлено {len(games_backup)} записей в games")
        else:
            logging.warning("Коллекция games_backup пуста")

        # Удаляем коллекцию sessions
        sessions_collection.drop()
        logging.info("Коллекция sessions удалена")

        # Копируем данные из sessions_backup
        sessions_backup = list(sessions_backup_collection.find())
        if sessions_backup:
            sessions_collection.insert_many(sessions_backup)
            logging.info(f"Восстановлено {len(sessions_backup)} записей в sessions")
        else:
            logging.warning("Коллекция sessions_backup пуста")

    except Exception as e:
        logging.error(f"Ошибка при восстановлении: {str(e)}")
        raise

def main():
    logging.info("Начало восстановления")
    try:
        restore_collections()
        logging.info("Восстановление завершено")
        print("Восстановление завершено. Проверьте лог в restore_*.log")
    except Exception as e:
        logging.error(f"Критическая ошибка: {str(e)}")
        print(f"Произошла ошибка: {str(e)}. Проверьте лог.")

if __name__ == "__main__":
    main()