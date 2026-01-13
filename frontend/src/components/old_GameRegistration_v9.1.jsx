import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';

const GameRegistration = () => {
  const [token, setToken] = useState('');
  const [games, setGames] = useState([]);
  const [selectedGame, setSelectedGame] = useState('');
  const [gameName, setGameName] = useState('');
  const [version, setVersion] = useState('');
  const [validationTemplate, setValidationTemplate] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const navigate = useNavigate();

  const fetchGames = async (currentToken) => {
    try {
      const response = await fetch('http://localhost:8000/games/', {
        headers: { Authorization: `Bearer ${currentToken}` },
      });
      if (response.ok) {
        const data = await response.json();
        setGames(data.games.map(game => game.game_name));
      } else {
        setError('Не удалось загрузить список игр');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    }
  };

  const handleRegister = async () => {
    if (!version || !validationTemplate) {
      setError('Необходимо указать версию и шаблон валидации');
      return;
    }
    if (!selectedGame && !gameName) {
      setError('Выберите существующую игру или укажите название новой');
      return;
    }
    if (selectedGame && gameName) {
      setError('Выберите либо существующую игру, либо укажите новое название, но не оба');
      return;
    }

    setIsLoading(true);
    setError('');
    setSuccess('');
    try {
      let validationTemplateObj;
      try {
        validationTemplateObj = JSON.parse(validationTemplate);
      } catch (e) {
        setError('Шаблон валидации должен быть валидным JSON');
        setIsLoading(false);
        return;
      }

      const requestBody = {
        game_name: selectedGame || gameName,
        version,
        validation_template: validationTemplateObj,
      };

      const response = await fetch('http://localhost:8000/register-game/', {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(requestBody),
      });

      const data = await response.json();
      if (response.ok) {
        setSuccess(data.message);
        setSelectedGame('');
        setGameName('');
        setVersion('');
        setValidationTemplate('');
        fetchGames(token); // Refresh game list
      } else {
        setError(data.detail || 'Ошибка регистрации');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  };

  const handleBack = () => {
    navigate('/');
  };

  useEffect(() => {
    const storedToken = localStorage.getItem('token');
    if (storedToken) {
      setToken(storedToken);
      fetchGames(storedToken);
    } else {
      setError('Токен не найден. Пожалуйста, войдите снова.');
      navigate('/');
    }
  }, [navigate]);

  return (
    <div className="flex justify-center items-center min-h-screen p-4">
      <div className="bg-white p-8 rounded-lg shadow-md w-full max-w-2xl">
        <h1 className="text-2xl font-bold mb-6 text-center">Регистрация игры или версии</h1>

        <div className="mb-4">
          <label className="block text-gray-700 mb-2">Выберите существующую игру (для новой версии)</label>
          <select
            value={selectedGame}
            onChange={(e) => {
              setSelectedGame(e.target.value);
              setGameName('');
            }}
            className="w-full px-3 py-2 border rounded-md"
            disabled={gameName}
          >
            <option value="">-- Выберите игру --</option>
            {games.map((game, index) => (
              <option key={index} value={game}>
                {game}
              </option>
            ))}
          </select>
        </div>

        <div className="mb-4">
          <label className="block text-gray-700 mb-2">Название новой игры (если не выбрана существующая)</label>
          <input
            type="text"
            value={gameName}
            onChange={(e) => {
              setGameName(e.target.value);
              setSelectedGame('');
            }}
            className="w-full px-3 py-2 border rounded-md"
            placeholder="Введите название игры"
            disabled={selectedGame}
          />
        </div>

        <div className="mb-4">
          <label className="block text-gray-700 mb-2">Версия</label>
          <input
            type="text"
            value={version}
            onChange={(e) => setVersion(e.target.value)}
            className="w-full px-3 py-2 border rounded-md"
            placeholder="Введите версию (например, 1.0.0)"
          />
        </div>

        <div className="mb-4">
          <label className="block text-gray-700 mb-2">Шаблон валидации (JSON)</label>
          <textarea
            value={validationTemplate}
            onChange={(e) => setValidationTemplate(e.target.value)}
            className="w-full px-3 py-2 border rounded-md text-sm"
            rows="20"
            placeholder='{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "Player": {
      "type": "object",
      "properties": {
        "UserID": {"type": "integer"}
      },
      "required": ["UserID"]
    },
    "Device": {},
    "Game": {
      "type": "object",
      "properties": {
        "GameName": {"type": "string"},
        "GameVersion": {"type": "string"}
      },
      "required": ["GameName", "GameVersion"]
    },
    "Session": {
      "type": "object",
      "properties": {
        "SessionResults": {
          "type": "object",
          "properties": {
            "TimeStart": {"type": "string", "format": "date-time"},
            "TimeEnd": {"type": "string", "format": "date-time"},
            "FinalLevel": {"type": "integer"}
          },
          "required": ["TimeStart", "TimeEnd", "FinalLevel"]
        }
      },
      "required": ["SessionParams", "SessionResults"]
    },
    "Levels": {}
  },
  "required": ["Player", "Device", "Game", "Session", "Levels"]
}'
          />
        </div>

        {error && <div className="mb-4 text-error">{error}</div>}
        {success && <div className="mb-4 text-success">{success}</div>}

        <div className="flex space-x-4">
          <button
            onClick={handleRegister}
            disabled={isLoading}
            className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600 disabled:bg-gray-400"
          >
            {isLoading ? 'Регистрация...' : 'Зарегистрировать'}
          </button>
          <button
            onClick={handleBack}
            className="px-4 py-2 bg-gray-500 text-white rounded-md hover:bg-gray-600"
          >
            Назад
          </button>
        </div>
      </div>
    </div>
  );
};

export default GameRegistration;