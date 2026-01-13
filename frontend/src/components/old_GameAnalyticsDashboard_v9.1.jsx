import React, { useState, useEffect } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, LineChart, Line } from 'recharts';
import { useNavigate } from 'react-router-dom';

const GameAnalyticsDashboard = () => {
  const [token, setToken] = useState('');
  const [games, setGames] = useState([]);
  const [selectedGame, setSelectedGame] = useState(null);
  const [versions, setVersions] = useState([]);
  const [selectedVersion, setSelectedVersion] = useState('');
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
  const [mode, setMode] = useState('analysis');
  const navigate = useNavigate();

  const formatNumber = (value) => {
    if (typeof value !== 'number' || isNaN(value)) return 'N/A';
    if (Number.isInteger(value)) return value.toString();
    const str = value.toString();
    const parts = str.split('.');
    if (parts.length < 2) return str;
    const decimalPart = parts[1];
    if (decimalPart.length <= 3) return str;
    return value.toFixed(3);
  };

  const handleLogin = async () => {
    setIsLoading(true);
    setError('');
    try {
      const formData = new FormData();
      formData.append('username', username);
      formData.append('password', password);
      const response = await fetch('http://localhost:8000/token-developer', {
        method: 'POST',
        body: formData,
      });
      const data = await response.json();
      if (response.ok) {
        setToken(data.access_token);
        setIsLoggedIn(true);
        localStorage.setItem('token', data.access_token);
        await fetchGames(data.access_token);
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
        headers: { Authorization: `Bearer ${currentToken}` },
      });
      if (response.ok) {
        const data = await response.json();
        setGames(data.games.map(game => ({ game_name: game.game_name })));
      } else {
        setError('Не удалось загрузить список игр');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    }
  };

  const fetchVersions = async (gameName) => {
    try {
      const response = await fetch(`http://localhost:8000/game-versions/${gameName}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (response.ok) {
        const data = await response.json();
        setVersions(data.versions);
      } else {
        const errorData = await response.json();
        setError(errorData.detail || `Ошибка загрузки версий для ${gameName}`);
        setVersions([]);
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
      setVersions([]);
    }
  };

  const fetchGameFields = async (gameName, version) => {
    if (!gameName || !version) return;
    try {
      const response = await fetch(`http://localhost:8000/game-fields/${gameName}/${version}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (response.ok) {
        const data = await response.json();
        const filteredFields = data.target_fields.filter(
          (field) => !field.toLowerCase().includes('time') && !field.toLowerCase().includes('date')
        );
        setTargetFields(
          data.has_session_duration && !filteredFields.includes('SessionDuration')
            ? [...filteredFields, 'SessionDuration']
            : filteredFields
        );
        setGroupByFields(data.group_by_fields);
      } else {
        const errorData = await response.json();
        setError(errorData.detail || `Ошибка загрузки полей для ${gameName} v${version}`);
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    }
  };

  const handleGameSelect = (game) => {
    setSelectedGame(game);
    setSelectedVersion('');
    setVersions([]);
    setTargetFields([]);
    setGroupByFields([]);
    setSelectedField('');
    setSelectedGroupBy('');
    setUserId('');
    setAnalysisResults(null);
    setError('');
    if (game) {
      fetchVersions(game.game_name);
    }
  };

  const handleVersionSelect = (version) => {
    setSelectedVersion(version);
    if (selectedGame && version) {
      fetchGameFields(selectedGame.game_name, version);
    }
    setSelectedField('');
    setSelectedGroupBy('');
    setUserId('');
    setAnalysisResults(null);
    setError('');
  };

  const handleAnalysisTypeChange = (type) => {
    setAnalysisType(type);
    setAnalysisResults(null);
    setSelectedField('');
    setSelectedGroupBy('');
    setUserId('');
    setError('');
  };

  const runAnalyses = async () => {
    if (!selectedGame || !selectedVersion) {
      setError('Пожалуйста, выберите игру и версию');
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
      let url =
        analysisType === 'general'
          ? 'http://localhost:8000/run-all-analyses/'
          : 'http://localhost:8000/run-user-analysis/';

      const requestBody =
        analysisType === 'general'
          ? {
              game_name: selectedGame.game_name,
              game_version: selectedVersion,
              target_field: selectedField,
              group_by_field: selectedGroupBy,
              filter_conditions: null,
            }
          : {
              game_name: selectedGame.game_name,
              game_version: selectedVersion,
              user_id: parseInt(userId),
            };

      const response = await fetch(url, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(requestBody),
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

  const handleModeChange = (newMode) => {
    setMode(newMode);
    if (newMode === 'registration') {
      navigate('/register-game');
    }
  };

  useEffect(() => {
    const storedToken = localStorage.getItem('token');
    if (storedToken) {
      setToken(storedToken);
      setIsLoggedIn(true);
      fetchGames(storedToken);
    } else {
      setIsLoggedIn(false);
    }
  }, []);

  const renderGeneralChart = (analysisId, data) => {
    if (!data || data.length === 0 || data.every((item) => item.result === 0)) {
      return <p className="text-gray-500">Нет данных для отображения</p>;
    }
    const chartData = data.map((item) => ({
      name: item._id || 'Неизвестно',
      value:
        typeof item.result === 'number' && !isNaN(item.result)
          ? Number.isInteger(item.result)
            ? item.result
            : item.result.toString().split('.')[1]?.length > 3
            ? Number(item.result.toFixed(3))
            : item.result
          : 0,
    }));
    return (
      <div>
        <BarChart width={400} height={200} data={chartData}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="name" />
          <YAxis />
          <Tooltip />
          <Legend />
          <Bar dataKey="value" fill="#82ca9d" />
        </BarChart>
        <div className="overflow-x-auto">
          <table className="min-w-full border-collapse">
            <thead>
              <tr>
                <th className="border p-2 bg-gray-50 text-center">Группа</th>
                <th className="border p-2 bg-gray-50 text-center">Значение</th>
              </tr>
            </thead>
            <tbody>
              {data.map((item, idx) => (
                <tr key={idx}>
                  <td className="border p-2">{item._id || 'Неизвестно'}</td>
                  <td className="border p-2">{formatNumber(item.result)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  };

  const renderUserCharts = (sessions, timeAnalysis) => {
    if (timeAnalysis.status === 'no_timing') {
      return <p className="text-gray-500">{timeAnalysis.message}</p>;
    }

    if (!sessions || Object.keys(sessions).length === 0) {
      return <p className="text-gray-500">Нет данных для отображения</p>;
    }

    const sessionData = Object.entries(sessions)
      .filter(([_, session]) => session.start_time)
      .map(([sessionId, session]) => ({
        sessionId,
        start_time: session.start_time,
        duration: session.duration_minutes || null,
        ...session.targets,
      }));

    if (sessionData.length === 0) {
      return <p className="text-gray-500">Нет сессий с временными метками для отображения</p>;
    }

    const targetFields = Object.keys(sessionData[0]).filter(
      (key) => key !== 'sessionId' && key !== 'start_time' && key !== 'duration'
    );

    return (
      <div>
        {timeAnalysis.message && (
          <div className="mb-4 text-gray-700">
            <p>{timeAnalysis.message}</p>
          </div>
        )}

        {sessionData.some((data) => data.duration != null) && (
          <div className="mb-6">
            <h3 className="text-md font-semibold mb-2">Длительность сессий (минуты)</h3>
            <LineChart
              width={600}
              height={300}
              data={sessionData.filter((data) => data.duration != null)}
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

        {targetFields.length > 0 ? (
          targetFields.map((field) => (
            <div key={field} className="mb-6">
              <h3 className="text-md font-semibold mb-2">{field}</h3>
              <LineChart width={600} height={300} data={sessionData}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="start_time" />
                <YAxis />
                <Tooltip />
                <Legend />
                {sessionData.some((data) => typeof data[field] === 'number') ? (
                  <Line type="monotone" dataKey={field} stroke="#82ca9d" />
                ) : (
                  <text x={50} y={50} fill="#888">
                    Данные для {field} не являются числовыми
                  </text>
                )}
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
      <div className="flex justify-center items-center min-h-screen p-4">
        <div className="bg-white p-8 rounded-lg shadow-md w-full max-w-md">
          <h1 className="text-2xl font-bold mb-6 text-center">Game Analytics Dashboard</h1>
          <div className="mb-4">
            <label className="block text-gray-700 mb-2" htmlFor="username">
              Имя пользователя
            </label>
            <input
              id="username"
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          <div className="mb-6">
            <label className="block text-gray-700 mb-2" htmlFor="password">
              Пароль
            </label>
            <input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          {error && <div className="mb-4 text-error">{error}</div>}
          <button
            onClick={handleLogin}
            disabled={isLoading}
            className="w-full bg-blue-500 text-white py-2 rounded-md hover:bg-blue-600 disabled:bg-gray-400"
          >
            {isLoading ? 'Вход...' : 'Войти'}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex justify-center items-center min-h-screen p-4">
      <div className="w-full max-w-7xl">
        <h1 className="text-2xl font-bold mb-6 text-center">Game Analytics Dashboard</h1>

        <div className="bg-white p-4 rounded-lg shadow-md mb-4">
          <h2 className="text-lg font-semibold mb-3">Выберите режим</h2>
          <div className="mb-4">
            <label className="block text-gray-700 mb-2" htmlFor="mode">
              Режим
            </label>
            <select
              id="mode"
              value={mode}
              onChange={(e) => handleModeChange(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            >
              <option value="analysis">Провести анализ</option>
              <option value="registration">Зарегистрировать игру или версию</option>
            </select>
          </div>
        </div>

        {mode === 'analysis' && (
          <>
            <div className="bg-white p-4 rounded-lg shadow-md mb-4">
              <h2 className="text-lg font-semibold mb-3">1. Выберите игру</h2>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                {games.map((game) => (
                  <div
                    key={game.game_name}
                    onClick={() => handleGameSelect(game)}
                    className={`p-3 border rounded-md cursor-pointer hover:bg-gray-50 ${
                      selectedGame && selectedGame.game_name === game.game_name
                        ? 'bg-blue-100 border-blue-500'
                        : ''
                    }`}
                  >
                    <div className="font-medium">{game.game_name}</div>
                  </div>
                ))}
              </div>
            </div>

            {selectedGame && (
              <div className="bg-white p-4 rounded-lg shadow-md mb-4">
                <h2 className="text-lg font-semibold mb-3">2. Выберите версию игры</h2>
                <div className="mb-4">
                  <label className="block text-gray-700 mb-2" htmlFor="version">
                    Версия
                  </label>
                  <select
                    id="version"
                    value={selectedVersion}
                    onChange={(e) => handleVersionSelect(e.target.value)}
                    className="w-full px-3 py-2 border rounded-md"
                  >
                    <option value="">Выберите версию</option>
                    {versions.map((version) => (
                      <option key={version} value={version}>
                        {version}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            )}

            {selectedGame && selectedVersion && (
              <div className="bg-white p-4 rounded-lg shadow-md mb-4">
                <h2 className="text-lg font-semibold mb-3">3. Выберите тип анализа</h2>
                <div className="mb-4">
                  <label className="block text-gray-700 mb-2" htmlFor="analysisType">
                    Тип анализа
                  </label>
                  <select
                    id="analysisType"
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
                      <label className="block text-gray-700 mb-2" htmlFor="targetField">
                        Целевое поле (данные из Results)
                      </label>
                      <select
                        id="targetField"
                        value={selectedField}
                        onChange={(e) => setSelectedField(e.target.value)}
                        className="w-full px-3 py-2 border rounded-md"
                      >
                        <option value="">Выберите поле</option>
                        {targetFields.map((field) => (
                          <option key={field} value={field}>
                            {field}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="mb-4">
                      <label className="block text-gray-700 mb-2" htmlFor="groupByField">
                        Группировать по (данные из Player или Device)
                      </label>
                      <select
                        id="groupByField"
                        value={selectedGroupBy}
                        onChange={(e) => setSelectedGroupBy(e.target.value)}
                        className="w-full px-3 py-2 border rounded-md"
                      >
                        <option value="">Выберите поле</option>
                        {groupByFields.map((field) => (
                          <option key={field} value={field}>
                            {field}
                          </option>
                        ))}
                      </select>
                    </div>
                  </>
                )}

                {analysisType === 'user' && (
                  <div className="mb-4">
                    <label className="block text-gray-700 mb-2" htmlFor="userId">
                      UserID
                    </label>
                    <input
                      id="userId"
                      type="number"
                      value={userId}
                      onChange={(e) => setUserId(e.target.value)}
                      className="w-full px-3 py-2 border rounded-md"
                      placeholder="Введите UserID"
                    />
                  </div>
                )}

                {error && <div className="mb-4 text-error">{error}</div>}
                <button
                  onClick={runAnalyses}
                  disabled={
                    isLoading ||
                    !selectedVersion ||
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
                    {Object.entries(analysisResults.analyses).map(
                      ([analysisId, analysis], index, array) => (
                        <div
                          key={analysisId}
                          className={`bg-white p-4 rounded-lg shadow-md ${
                            array.length % 2 === 1 && index === array.length - 1
                              ? 'md:col-span-2 md:max-w-2xl md:mx-auto'
                              : ''
                          }`}
                        >
                          <h2 className="text-lg font-semibold mb-3">{analysis.name}</h2>
                          <div className="mb-4">{renderGeneralChart(analysisId, analysis.result)}</div>
                        </div>
                      )
                    )}
                  </div>
                ) : (
                  <div className="bg-white p-4 rounded-lg shadow-md">
                    <h2 className="text-lg font-semibold mb-3">
                      Анализ для пользователя {analysisResults.user_id}
                    </h2>
                    {renderUserCharts(analysisResults.sessions, analysisResults.time_analysis)}
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};

export default GameAnalyticsDashboard;