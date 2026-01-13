import React, { useState, useEffect } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, LineChart, Line } from 'recharts';

const GameAnalyticsDashboard = () => {
  const [token, setToken] = useState('');
  const [games, setGames] = useState([]);
  const [selectedGame, setSelectedGame] = useState(null);
  const [targetFields, setTargetFields] = useState([]);
  const [groupByFields, setGroupByFields] = useState([]);
  const [selectedField, setSelectedField] = useState('');
  const [selectedGroupBy, setSelectedGroupBy] = useState('');
  const [analysisType, setAnalysisType] = useState('general');
  const [userId, setUserId] = useState('');
  const [analysisResults, setAnalysisResults] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isLoggedIn, setIsLoggedIn] = useState(false);

  const handleLogin = async () => {
    setIsLoading(true);
    setError('');
    try {
      const formData = new FormData();
      formData.append('username', username);
      formData.append('password', password);
      const response = await fetch('http://localhost:8000/token-developer', {
        method: 'POST',
        body: formData
      });
      const data = await response.json();
      if (response.ok) {
        setToken(data.access_token);
        setIsLoggedIn(true);
        localStorage.setItem('token', data.access_token);
        fetchGames(data.access_token);
      } else {
        setError(data.detail || 'Ошибка авторизации');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  };

  const fetchGames = async (currentToken) => {
    try {
      const response = await fetch('http://localhost:8000/games/', {
        headers: { 'Authorization': `Bearer ${currentToken}` }
      });
      if (response.ok) {
        const data = await response.json();
        setGames(data.games);
      }
    } catch (err) {
      console.error(err);
    }
  };

  const fetchGameFields = async (gameName, version) => {
    try {
      const response = await fetch(`http://localhost:8000/game-fields/${gameName}/${version}`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (response.ok) {
        const data = await response.json();
        // Фильтруем поля, исключая те, что содержат "time" или "date" в названии
        const filteredFields = data.target_fields.filter(field =>
          !field.toLowerCase().includes("time") && !field.toLowerCase().includes("date")
        );
        // Добавляем SessionDuration, только если его еще нет
        setTargetFields(
          filteredFields.includes("SessionDuration")
            ? filteredFields
            : [...filteredFields, "SessionDuration"]
        );
        setGroupByFields(data.group_by_fields);
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleGameSelect = (game) => {
    setSelectedGame(game);
    fetchGameFields(game.game_name, game.version);
    setSelectedField('');
    setSelectedGroupBy('');
    setUserId('');
    setAnalysisResults(null);
    setError('');
  };

  const handleAnalysisTypeChange = (type) => {
    setAnalysisType(type);
    setAnalysisResults(null); // Сбрасываем результаты анализа
    setSelectedField(''); // Сбрасываем выбранное поле
    setSelectedGroupBy(''); // Сбрасываем поле группировки
    setUserId(''); // Сбрасываем UserID
    setError(''); // Сбрасываем ошибки
  };

  const runAnalyses = async () => {
    if (!selectedGame) {
      setError('Пожалуйста, выберите игру');
      return;
    }
    if (analysisType === 'general' && (!selectedField || !selectedGroupBy)) {
      setError('Пожалуйста, выберите целевое поле и поле группировки для общего анализа');
      return;
    }
    if (analysisType === 'user' && (!userId || isNaN(parseInt(userId)))) {
      setError('Пожалуйста, введите корректный UserID');
      return;
    }

    setIsLoading(true);
    setError('');
    try {
      let url = analysisType === 'general'
        ? 'http://localhost:8000/run-all-analyses/'
        : 'http://localhost:8000/run-user-analysis/';

      const requestBody = analysisType === 'general'
        ? {
            game_name: selectedGame.game_name,
            game_version: selectedGame.version,
            target_field: selectedField,
            group_by_field: selectedGroupBy,
            filter_conditions: null
          }
        : {
            game_name: selectedGame.game_name,
            game_version: selectedGame.version,
            user_id: parseInt(userId)
          };

      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(requestBody)
      });

      if (response.ok) {
        const data = await response.json();
        setAnalysisResults(data);
      } else {
        const errorData = await response.json();
        setError(errorData.detail || 'Ошибка выполнения анализа');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    const storedToken = localStorage.getItem('token');
    if (storedToken) {
      setToken(storedToken);
      setIsLoggedIn(true);
      fetchGames(storedToken);
    }
  }, []);

const renderGeneralChart = (analysisId, data) => {
    if (!data || data.length === 0) {
      return <p className="text-gray-500">Нет данных для отображения</p>;
    }
    const chartData = data.map(item => ({
      name: item._id || 'Неизвестно',
      value: item.result !== null && item.result !== undefined ? item.result : 0
    }));
    return (
      <BarChart width={400} height={200} data={chartData}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="name" />
        <YAxis />
        <Tooltip />
        <Legend />
        <Bar dataKey="value" fill="#82ca9d" />
      </BarChart>
    );
  };

  const renderUserCharts = (sessions, timeAnalysis) => {
    // Если нет временных меток, отображаем только сообщение
    if (timeAnalysis.status === "no_timing") {
      return <p className="text-gray-500">{timeAnalysis.message}</p>;
    }

    // Проверяем наличие данных для отображения
    if (!sessions || Object.keys(sessions).length === 0) {
      return <p className="text-gray-500">Нет данных для отображения</p>;
    }

    // Фильтруем сессии с start_time
    const sessionData = Object.entries(sessions)
      .filter(([_, session]) => session.start_time)
      .map(([sessionId, session]) => ({
        sessionId,
        start_time: session.start_time,
        duration: session.duration_minutes || null,
        ...session.targets
      }));

    // Если после фильтрации нет данных, отображаем сообщение
    if (sessionData.length === 0) {
      return <p className="text-gray-500">Нет сессий с временными метками для отображения</p>;
    }

    return (
      <div>
        {/* Отображение сообщения, если оно есть */}
        {timeAnalysis.message && (
          <div className="mb-4 text-gray-700">
            <p>{timeAnalysis.message}</p>
          </div>
        )}

        {/* График длительности сессий (только для сессий с duration_minutes) */}
        {sessionData.some(data => data.duration != null) && (
          <div className="mb-6">
            <h3 className="text-md font-semibold mb-2">Длительность сессий (минуты)</h3>
            <LineChart
              width={600}
              height={300}
              data={sessionData.filter(data => data.duration != null)}
            >
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="start_time" />
              <YAxis />
              <Tooltip />
              <Legend />
              <Line type="monotone" dataKey="duration" stroke="#8884d8" />
            </LineChart>
          </div>
        )}

        {/* Графики для целевых полей */}
        {Object.keys(sessionData[0])
          .filter(key => key !== "sessionId" && key !== "start_time" && key !== "duration")
          .length > 0 ? (
          Object.keys(sessionData[0])
            .filter(key => key !== "sessionId" && key !== "start_time" && key !== "duration")
            .map(field => (
              <div key={field} className="mb-6">
                <h3 className="text-md font-semibold mb-2">{field}</h3>
                <LineChart width={600} height={300} data={sessionData}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="start_time" />
                  <YAxis />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey={field} stroke="#82ca9d" />
                </LineChart>
              </div>
            ))
          ) : (
            <p className="text-gray-500">Нет целевых полей для отображения</p>
          )}
      </div>
    );
  };

  if (!isLoggedIn) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100 p-4">
        <div className="bg-white p-8 rounded-lg shadow-md w-full max-w-md">
          <h1 className="text-2xl font-bold mb-6 text-center">Game Analytics Dashboard</h1>
          <div className="mb-4 trusts">
            <label className="block text-gray-700 mb-2">Имя пользователя</label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          <div className="mb-6">
            <label className="block text-gray-700 mb-2">Пароль</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          {error && <div className="mb-4 text-red-500">{error}</div>}
          <button
            onClick={handleLogin}
            disabled={isLoading}
            className="w-full bg-blue-500 text-white py-2 rounded-md hover:bg-blue-600"
          >
            {isLoading ? 'Вход...' : 'Войти'}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="bg-gray-100 min-h-screen p-4">
      <div className="max-w-7xl mx-auto">
        <h1 className="text-2xl font-bold mb-6">Game Analytics Dashboard</h1>

        <div className="bg-white p-4 rounded-lg shadow-md mb-4">
          <h2 className="text-lg font-semibold mb-3">1. Выберите игру</h2>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
            {games.map((game, index) => (
              <div
                key={index}
                onClick={() => handleGameSelect(game)}
                className={`p-3 border rounded-md cursor-pointer hover:bg-gray-50 ${
                  selectedGame && selectedGame.game_name === game.game_name ? 'bg-blue-100 border-blue-500' : ''
                }`}
              >
                <div className="font-medium">{game.game_name}</div>
                <div className="text-sm text-gray-500">Версия: {game.version}</div>
              </div>
            ))}
          </div>
        </div>

        {selectedGame && (
          <div className="bg-white p-4 rounded-lg shadow-md mb-4">
            <h2 className="text-lg font-semibold mb-3">2. Выберите тип анализа</h2>
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">Тип анализа</label>
              <select
                value={analysisType}
                onChange={(e) => handleAnalysisTypeChange(e.target.value)}
                className="w-full px-3 py-2 border rounded-md"
              >
                <option value="general">Общий анализ</option>
                <option value="user">Анализ конкретного пользователя</option>
              </select>
            </div>

            {analysisType === 'general' && (
              <>
                <div className="mb-4">
                  <label className="block text-gray-700 mb-2">Целевое поле (данные из Results)</label>
                  <select
                    value={selectedField}
                    onChange={(e) => setSelectedField(e.target.value)}
                    className="w-full px-3 py-2 border rounded-md"
                  >
                    <option value="">Выберите поле</option>
                    {targetFields.map((field, index) => (
                      <option key={index} value={field}>
                        {field}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="mb-4">
                  <label className="block text-gray-700 mb-2">Группировать по (данные из Player или Device)</label>
                  <select
                    value={selectedGroupBy}
                    onChange={(e) => setSelectedGroupBy(e.target.value)}
                    className="w-full px-3 py-2 border rounded-md"
                  >
                    <option value="">Выберите поле</option>
                    {groupByFields.map((field, index) => (
                      <option key={index} value={field}>
                        {field}
                      </option>
                    ))}
                  </select>
                </div>
              </>
            )}

            {analysisType === 'user' && (
              <div className="mb-4">
                <label className="block text-gray-700 mb-2">UserID</label>
                <input
                  type="number"
                  value={userId}
                  onChange={(e) => setUserId(e.target.value)}
                  className="w-full px-3 py-2 border rounded-md"
                  placeholder="Введите UserID"
                />
              </div>
            )}

            {error && <div className="mb-4 text-red-500">{error}</div>}
            <button
              onClick={runAnalyses}
              disabled={
                isLoading ||
                (analysisType === 'general' && (!selectedField || !selectedGroupBy)) ||
                (analysisType === 'user' && !userId)
              }
              className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600 disabled:bg-gray-400"
            >
              {isLoading ? 'Выполнение...' : 'Показать анализ'}
            </button>
          </div>
        )}

        {analysisResults && (
          <div className="max-w-5xl mx-auto">
            {analysisType === 'general' ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {Object.entries(analysisResults.analyses).map(([analysisId, analysis], index, array) => (
                  <div
                    key={analysisId}
                    className={`bg-white p-4 rounded-lg shadow-md ${
                      array.length % 2 === 1 && index === array.length - 1 ? 'md:col-span-2 md:max-w-2xl md:mx-auto' : ''
                    }`}
                  >
                    <h2 className="text-lg font-semibold mb-3">{analysis.name}</h2>
                    <div className="mb-4">{renderGeneralChart(analysisId, analysis.result)}</div>
                    <div className="overflow-x-auto">
                      <table className="min-w-full border-collapse">
                        <thead>
                          <tr>
                            <th className="border p-2 bg-gray-50 text-left">Группа</th>
                            <th className="border p-2 bg-gray-50 text-left">Значение</th>
                          </tr>
                        </thead>
                        <tbody>
                          {analysis.result.map((item, idx) => (
                            <tr key={idx}>
                              <td className="border p-2">{item._id || 'Неизвестно'}</td>
                              <td className="border p-2">{item.result || 'N/A'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="bg-white p-4 rounded-lg shadow-md">
                <h2 className="text-lg font-semibold mb-3">Анализ для пользователя {analysisResults.user_id}</h2>
                {renderUserCharts(analysisResults.sessions, analysisResults.time_analysis)}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default GameAnalyticsDashboard;